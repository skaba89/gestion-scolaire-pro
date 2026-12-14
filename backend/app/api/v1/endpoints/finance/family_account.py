"""Compte famille au guichet : solde de tous les enfants et encaissement unique réparti par facture."""
import uuid
from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator
from slowapi import Limiter
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.endpoints.finance.payments import _next_payment_reference
from app.core.client_ip import get_client_ip
from app.core.cycle_scope import student_scope_and
from app.core.database import get_db
from app.core.idempotency import get_idempotent_response_or_lock, new_idempotency_record
from app.core.security import require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.services.debt_reminders import OPEN_INVOICE_SQL, REMAINING_SQL
from app.services.family_account import family_account, search_families
from app.utils.audit import log_audit

limiter = Limiter(key_func=get_client_ip)
router = APIRouter()


class FamilyAllocation(BaseModel):
    invoice_id: uuid.UUID
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)


class FamilyPaymentRequest(BaseModel):
    # Somme remise au guichet : doit être égale à la répartition, rien n'est ajusté en silence.
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    allocations: List[FamilyAllocation] = Field(..., min_length=1, max_length=100)
    # Valeurs de l'énumération PostgreSQL ``paymentmethod`` proposées au guichet.
    method: Literal["CASH", "BANK_TRANSFER", "MOBILE_MONEY", "CHECK"]
    reference: Optional[str] = Field(None, max_length=80)
    notes: Optional[str] = Field(None, max_length=500)
    payment_date: Optional[date] = None

    @field_validator("payment_date")
    @classmethod
    def _not_in_the_future(cls, value: Optional[date]) -> Optional[date]:
        if value is not None and value > date.today():
            raise ValueError("La date de paiement ne peut pas être dans le futur")
        return value

    @model_validator(mode="after")
    def _consistent(self):
        if len({line.invoice_id for line in self.allocations}) != len(self.allocations):
            raise ValueError("Une facture ne peut apparaître qu'une fois dans la répartition")
        if sum(line.amount for line in self.allocations) != self.amount:
            raise ValueError("La répartition doit être égale au montant reçu")
        return self


def _tenant(request: Request, current_user: dict, db: Session) -> str:
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    return str(tenant_id)


# ``payments:write`` partout : ``payments:read`` est aussi le droit des parents (voir /parents/family-account/).

@router.get("/")
def find_families(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    tenant_id = _tenant(request, current_user, db)
    if len(q.strip()) < 2:
        return {"items": []}
    scope_sql, binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="fams")
    return {"items": search_families(db, tenant_id, q, scope_sql=scope_sql, scope_binds=binds)}


@router.get("/{parent_id}/")
def read_family_account(
    request: Request,
    parent_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    tenant_id = _tenant(request, current_user, db)
    scope_sql, binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="fama")
    account = family_account(db, tenant_id, parent_id, scope_sql=scope_sql, scope_binds=binds)
    if account is None:
        raise HTTPException(status_code=404, detail="Famille introuvable")
    return account


@router.post("/{parent_id}/register/", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def register_family_payment(
    request: Request,
    parent_id: uuid.UUID,
    body: FamilyPaymentRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Un encaissement, un paiement par facture, un numéro de reçu commun. Tout ou rien."""
    tenant_id, user_id = _tenant(request, current_user, db), current_user.get("id")
    key = request.headers.get("x-idempotency-key")
    if not key:
        raise HTTPException(status_code=400, detail="X-Idempotency-Key est obligatoire pour un encaissement")
    endpoint = "/payments/families/register/"
    # Le parent fait partie de l'empreinte : la même clé pour une autre famille est un conflit (409).
    request_body = {"parent_id": str(parent_id), **body.model_dump(mode="json")}

    def replay():
        cached = get_idempotent_response_or_lock(
            db, tenant_id=tenant_id, user_id=user_id, key=key, method="POST",
            endpoint=endpoint, request_body=request_body)
        return cached[0] if cached else None

    if (done := replay()) is not None:
        return done

    # Verrou dans l'ordre des identifiants : deux encaissements simultanés s'attendent sans s'interbloquer.
    # La même requête vérifie établissement, lien avec CE parent et périmètre par cycle.
    scope_sql, binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="famr")
    wanted = {str(line.invoice_id): line.amount for line in body.allocations}
    invoices = {str(row["id"]): row for row in db.execute(text(f"""
        SELECT i.id, i.student_id, i.invoice_number, COALESCE(i.currency, 'GNF') AS currency,
               {REMAINING_SQL} AS remaining, {OPEN_INVOICE_SQL} AS is_open
        FROM invoices i
        WHERE i.tenant_id = :tid AND i.id = ANY(CAST(:ids AS uuid[]))
          AND EXISTS (SELECT 1 FROM parent_students link
                      WHERE link.tenant_id = :tid AND link.parent_id = :pid AND link.student_id = i.student_id){scope_sql}
        ORDER BY i.id FOR UPDATE OF i
    """).bindparams(*binds), {"tid": tenant_id, "ids": list(wanted), "pid": str(parent_id)}).mappings()}

    def refuse(code: int, detail: str):
        db.rollback()
        # Rejeu simultané : le premier envoi vient peut-être de solder ces factures.
        if (done := replay()) is not None:
            return done
        raise HTTPException(status_code=code, detail=detail)

    if len(invoices) != len(wanted):
        return refuse(404, "Facture introuvable pour cette famille")
    if len({row["currency"] for row in invoices.values()}) > 1:
        return refuse(400, "Les factures choisies n'ont pas la même devise")
    for invoice_id, row in invoices.items():
        if not row["is_open"] or wanted[invoice_id] > Decimal(str(row["remaining"])):
            return refuse(409, f"Le solde de la facture {row['invoice_number']} a changé. "
                               "Rechargez le compte avant d'encaisser.")

    receipt = (body.reference or "").strip() or _next_payment_reference(db, tenant_id)
    lines = []
    try:
        # Ordre de la répartition affichée au guichet : celui des lignes du reçu.
        for number, (invoice_id, amount) in enumerate(wanted.items(), 1):
            row = invoices[invoice_id]
            new_status = db.execute(text("""
                UPDATE invoices
                   SET paid_amount = COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC), updated_at = NOW(),
                       status = CASE WHEN COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC) >= total_amount THEN 'PAID'
                                     ELSE 'PARTIAL' END::invoicestatus
                 WHERE id = :id AND tenant_id = :tid
             RETURNING status
            """), {"amount": amount, "id": invoice_id, "tid": tenant_id}).scalar()
            payment_id = str(uuid.uuid4())
            # ``payments.reference`` est unique : numéro commun, suffixé par ligne s'il y en a plusieurs.
            reference = receipt if len(wanted) == 1 else f"{receipt}-{number}"
            db.execute(text("""
                INSERT INTO payments (id, tenant_id, student_id, invoice_id, amount, currency, payment_method,
                                      reference, notes, status, payment_date, created_at, updated_at)
                VALUES (:id, :tid, :sid, :iid, :amount, :currency, :method,
                        :reference, :notes, 'COMPLETED', COALESCE(:day, CURRENT_DATE), NOW(), NOW())
            """), {
                "id": payment_id, "tid": tenant_id, "sid": str(row["student_id"]), "iid": invoice_id,
                "amount": float(amount), "currency": row["currency"], "method": body.method, "reference": reference,
                "notes": " — ".join(filter(None, (f"Reçu famille {receipt}", body.notes))), "day": body.payment_date,
            })
            lines.append({"payment_id": payment_id, "reference": reference, "invoice_id": invoice_id,
                          "invoice_number": row["invoice_number"], "amount": float(amount), "status": str(new_status)})
    except IntegrityError:
        return refuse(409, "Un paiement portant cette référence est déjà enregistré.")

    response = {"receipt_number": receipt, "amount": float(body.amount),
                "currency": next(iter(invoices.values()))["currency"], "lines": lines}
    log_audit(db, user_id=user_id, tenant_id=tenant_id, action="REGISTER_FAMILY_PAYMENT", resource_type="PAYMENT",
              resource_id=lines[0]["payment_id"],
              details={"parent_id": str(parent_id), "receipt_number": receipt, "amount": float(body.amount),
                       "method": body.method, "lines": lines})
    # Dans la transaction : un rejeu simultané échoue sur la clé unique et son encaissement est annulé.
    db.add(new_idempotency_record(
        tenant_id=tenant_id, user_id=user_id, key=key, method="POST", endpoint=endpoint,
        request_body=request_body, response_body=response, status_code=201))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if (done := replay()) is not None:
            return done
        raise
    return response
