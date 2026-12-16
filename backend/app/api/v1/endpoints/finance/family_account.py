"""Compte famille au guichet : solde de tous les enfants et encaissement unique réparti par facture."""
import html
import logging
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from slowapi import Limiter
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.endpoints.finance.payments import _METHOD_LABELS, _next_payment_reference
from app.api.v1.endpoints.operational.school_life import _pdf_attachment_disposition
from app.core.client_ip import get_client_ip
from app.core.cycle_scope import student_scope_and
from app.core.database import get_db
from app.core.idempotency import get_idempotent_response_or_lock, new_idempotency_record
from app.core.security import require_permission
from app.core.ssrf_protection import get_weasyprint_safe_url_fetcher
from app.core.tenant_resolution import resolve_current_tenant_id
from app.services.debt_reminders import OPEN_INVOICE_SQL, REMAINING_SQL
from app.services.family_account import family_account, search_families
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)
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


def _like_escape(value: str) -> str:
    """Escape ``%``/``_``/``\\`` so a free-text reference is matched literally in a LIKE."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _family_receipt_lines(db: Session, tenant_id: str, parent_id: uuid.UUID, receipt_number: str) -> list[dict]:
    """Tous les paiements de cette famille portant ce numéro de reçu (lignes ``REC-x`` et ``REC-x-N``),
    restreints aux enfants effectivement liés au parent dans CE tenant — jamais une recherche libre."""
    escaped = _like_escape(receipt_number)
    rows = db.execute(text("""
        SELECT p.id AS payment_id, p.amount, p.currency, p.payment_method, p.reference, p.payment_date,
               p.status, s.first_name, s.last_name, s.registration_number, i.invoice_number
        FROM payments p
        JOIN students s ON s.id = p.student_id AND s.tenant_id = :tid
        LEFT JOIN invoices i ON i.id = p.invoice_id AND i.tenant_id = :tid
        WHERE p.tenant_id = :tid
          AND (p.reference = :receipt OR p.reference LIKE :pattern ESCAPE '\\')
          AND EXISTS (SELECT 1 FROM parent_students link
                      WHERE link.tenant_id = :tid AND link.parent_id = :pid AND link.student_id = p.student_id)
        ORDER BY s.first_name, s.last_name, i.invoice_number
    """), {"tid": tenant_id, "pid": str(parent_id), "receipt": receipt_number, "pattern": f"{escaped}-%"}).mappings().all()
    return [dict(row) for row in rows]


def _family_receipt_html(*, tenant_name: str, tenant_address: str, tenant_phone: str, receipt_number: str,
                          family_name: str, payment_date: str, method_label: str, total_amount: Decimal,
                          currency: str, lines: list[dict]) -> str:
    """Reçu professionnel, imprimable en A4, pour un encaissement unique couvrant plusieurs enfants
    d'une même famille : même approche serveur (WeasyPrint) que les bulletins/attestations déjà émis
    par l'établissement (school_life.py), afin qu'un document financier officiel ne dépende jamais
    d'un simple « imprimer la page » côté navigateur."""
    esc = lambda value: html.escape(str(value) if value is not None else "—")
    money = lambda amount: f"{Decimal(amount):,.2f}".replace(",", " ").replace(".", ",")

    rows_html = []
    for line in lines:
        child_name = f"{line.get('first_name') or ''} {line.get('last_name') or ''}".strip()
        rows_html.append(
            "<tr>"
            f"<td>{esc(child_name)}</td>"
            f"<td>{esc(line.get('registration_number'))}</td>"
            f"<td>{esc(line.get('invoice_number'))}</td>"
            f"<td>{esc(line.get('reference'))}</td>"
            f'<td class="amount">{money(line.get("amount") or 0)} {esc(currency)}</td>'
            "</tr>"
        )
    if not rows_html:
        rows_html.append('<tr><td colspan="5" class="empty">Aucune ligne de paiement</td></tr>')

    generated_at = datetime.now().strftime("%d/%m/%Y %H:%M")

    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 16mm 14mm; @bottom-center {{ content: "Page " counter(page) " / " counter(pages); font-size: 8pt; color: #64748b; }} }}
body {{ font-family: Arial, sans-serif; color: #172033; font-size: 10.5pt; }}
header {{ border-bottom: 3px solid #1d4ed8; padding-bottom: 10px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: flex-end; }}
.school {{ font-size: 16pt; font-weight: bold; color: #1e3a8a; }}
.muted {{ color: #64748b; font-size: 9pt; }}
h1 {{ color: #1d4ed8; font-size: 18pt; margin: 10px 0 14px; text-align: center; }}
.identity, .totals {{ background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; padding: 10px; margin: 10px 0; }}
table {{ width: 100%; border-collapse: collapse; margin: 12px 0; }}
th {{ background: #1e3a8a; color: white; text-align: left; font-size: 9.5pt; }}
th, td {{ border: 1px solid #cbd5e1; padding: 6px; }}
td.amount {{ text-align: right; font-variant-numeric: tabular-nums; }}
.empty {{ text-align: center; color: #64748b; }}
.totals {{ text-align: right; font-size: 13pt; font-weight: bold; }}
.legal {{ margin-top: 24px; font-size: 8pt; color: #64748b; border-top: 1px solid #e2e8f0; padding-top: 8px; }}
.signature {{ margin-top: 30px; display: flex; justify-content: flex-end; }}
.signature div {{ width: 220px; text-align: center; border-top: 1px solid #94a3b8; padding-top: 4px; font-size: 9pt; }}
</style></head><body>
<header>
  <div><div class="school">{esc(tenant_name)}</div><div class="muted">{esc(tenant_address)} — {esc(tenant_phone)}</div></div>
  <div class="muted">Généré le {generated_at}</div>
</header>
<h1>Reçu de paiement — Compte famille</h1>
<div class="identity">
  <strong>Famille :</strong> {esc(family_name)}<br>
  <strong>N° de reçu :</strong> {esc(receipt_number)} &nbsp;·&nbsp;
  <strong>Date d'encaissement :</strong> {esc(payment_date)} &nbsp;·&nbsp;
  <strong>Mode de paiement :</strong> {esc(method_label)}
</div>
<table>
<thead><tr><th>Enfant</th><th>N° d'inscription</th><th>Facture</th><th>Référence paiement</th><th>Montant</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody>
</table>
<div class="totals">Total encaissé : {money(total_amount)} {esc(currency)}</div>
<div class="signature"><div>Signature / cachet de l'établissement</div></div>
<div class="legal">
  Ce reçu atteste d'un encaissement réellement perçu par l'établissement pour le compte des enfants listés
  ci-dessus ; il ne constitue pas une facture. Montant exprimé en {esc(currency)}, arrondi à deux décimales.
  Document généré électroniquement par la plateforme de gestion scolaire ; valable sans signature manuscrite,
  sous réserve de vérification du numéro de reçu auprès de l'établissement. À conserver par la famille.
</div>
</body></html>"""


@router.get("/{parent_id}/receipt/{receipt_number}/pdf/")
def get_family_receipt_pdf(
    request: Request,
    parent_id: uuid.UUID,
    receipt_number: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Reçu PDF unique pour un encaissement au guichet couvrant plusieurs enfants d'une même
    famille (voir register_family_payment ci-dessus). Un seul numéro de reçu peut correspondre
    à plusieurs lignes `payments` (une par facture réglée, référence suffixée `-1`, `-2`, ...) ;
    ce document les regroupe en un seul PDF, comme l'exigent les bulletins/attestations déjà émis
    côté scolarité (WeasyPrint, même garde-fou SSRF)."""
    tenant_id = _tenant(request, current_user, db)

    tenant_row = db.execute(text(
        "SELECT name, address, phone FROM tenants WHERE id = :tid"
    ), {"tid": tenant_id}).mappings().first()
    if not tenant_row:
        raise HTTPException(status_code=404, detail="Établissement introuvable")

    parent_row = db.execute(text(
        "SELECT first_name, last_name FROM users WHERE id = :pid AND tenant_id = :tid"
    ), {"pid": str(parent_id), "tid": tenant_id}).mappings().first()
    if not parent_row:
        raise HTTPException(status_code=404, detail="Famille introuvable")

    lines = _family_receipt_lines(db, tenant_id, parent_id, receipt_number)
    if not lines:
        raise HTTPException(status_code=404, detail="Reçu introuvable pour cette famille")

    currencies = {line["currency"] for line in lines}
    if len(currencies) > 1:
        # Ne devrait jamais arriver (register_family_payment refuse les devises mixtes),
        # mais un reçu financier ne doit jamais totaliser des devises différentes.
        raise HTTPException(status_code=409, detail="Les lignes de ce reçu ont des devises différentes")

    total_amount = sum((Decimal(str(line["amount"] or 0)) for line in lines), Decimal("0"))
    payment_date = lines[0]["payment_date"].isoformat() if lines[0]["payment_date"] else ""
    method_label = _METHOD_LABELS.get(lines[0]["payment_method"], lines[0]["payment_method"] or "")
    family_name = f"{parent_row['first_name'] or ''} {parent_row['last_name'] or ''}".strip()

    html_content = _family_receipt_html(
        tenant_name=tenant_row["name"] or "", tenant_address=tenant_row["address"] or "",
        tenant_phone=tenant_row["phone"] or "", receipt_number=receipt_number, family_name=family_name,
        payment_date=payment_date, method_label=method_label, total_amount=total_amount,
        currency=next(iter(currencies)), lines=lines,
    )

    try:
        from weasyprint import HTML
        # Même garde-fou SSRF que les bulletins/attestations : le logo de l'établissement est
        # un <img src=...> contrôlé par l'admin du tenant, WeasyPrint le récupère côté serveur.
        pdf_bytes = HTML(string=html_content, url_fetcher=get_weasyprint_safe_url_fetcher()).write_pdf()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("family receipt PDF error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Erreur lors de la génération du PDF")

    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="DOWNLOAD_FAMILY_RECEIPT_PDF",
              resource_type="PAYMENT", resource_id=str(lines[0]["payment_id"]),
              details={"parent_id": str(parent_id), "receipt_number": receipt_number, "lines": len(lines)})
    db.commit()

    return Response(
        content=pdf_bytes, media_type="application/pdf",
        headers={"Content-Disposition": _pdf_attachment_disposition("Recu_famille", family_name, "recu")},
    )
