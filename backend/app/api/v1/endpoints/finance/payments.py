"""Payment, Invoice and Fees endpoints"""
import base64
import csv
import io
import json
import logging
from typing import Optional, List, Any
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from uuid import UUID
import uuid as _uuid
import math, secrets
from datetime import date, datetime
from slowapi import Limiter
from app.core.client_ip import get_client_ip

from app.core.database import get_db
from app.core.config import settings
from app.core.cycle_scope import (
    is_cycle_restricted, require_invoice_in_scope, require_invoices_in_scope, require_payment_in_scope,
    require_student_in_scope, scoped_class_ids, student_scope_and, student_scope_clause,
)
from app.core.parent_scope import parent_student_filter
from app.core.security import get_current_user, require_permission
from app.core.tenant_refs import ensure_refs_in_tenant
from app.core.tenant_resolution import resolve_current_tenant_id
from app.services.debt_reminders import (
    OVERDUE_AMOUNT_SQL, SCHEDULE_JOIN_SQL, build_reminder_plan,
)
from app.services.payment_gateways import get_gateway
from app.utils.audit import log_audit
from app.utils.money import Money, to_cents
from app.core.idempotency import get_idempotent_response_or_lock, new_idempotency_record
from app.services.mobile_money_initiation import (
    idempotency_key_from, initiate_mobile_money, release_initiation, verification_cutoff,
)
from app.services import mobile_money_verification as verification
from app.models.payment_initiation import PaymentInitiation

limiter = Limiter(key_func=get_client_ip)
from app.crud import payment as crud_payment
from app.schemas.payment import (
    Payment, PaymentCreate, PaymentUpdate, PaymentList,
    Invoice, InvoiceCreate, InvoiceUpdate, InvoiceList
)
from app.models.payment import PaymentMethod, PaymentStatus, InvoiceStatus

logger = logging.getLogger(__name__)
router = APIRouter()

# SECURITY: Whitelist ORDER BY columns to prevent SQL injection in dynamic queries
ALLOWED_ORDER_COLUMNS = {"p.created_at", "p.amount", "p.status", "p.payment_date", "s.first_name", "s.last_name", "i.created_at", "i.invoice_number"}
ALLOWED_SORT_DIRECTIONS = {"asc", "desc"}


def _get_tenant_id(request: Request, current_user: dict, db: Session):
    """Return the resolved tenant_id (falls back to the X-Tenant-ID header
    for a SUPER_ADMIN), or raise 400/403/404 — see resolve_current_tenant_id."""
    return str(resolve_current_tenant_id(request, current_user, db))


def _next_payment_reference(db: Session, tenant_id: str, *, prefix: str = "REC") -> str:
    """Sequential, per-tenant, per-calendar-year receipt reference:
    REC-{year}-{seq:05d}-{tenant_short}. Replaces the previous random-hex
    default (PAY-{hex}) which some administrations flagged as insufficient
    for legal accounting (docs/PAYMENTS_READINESS.md). Atomic via a single
    INSERT ... ON CONFLICT DO UPDATE — safe under concurrent requests
    without an explicit row lock. Existing payments keep their old
    reference untouched; a caller-supplied `reference` still overrides
    this entirely (see register_payment below).

    The trailing {tenant_short} (6 hex chars of the tenant's own id) is
    NOT part of the "sequential" promise — the counter itself is a clean
    1, 2, 3... per tenant per year. It exists solely because
    `payments.reference` is unique PLATFORM-WIDE, not per tenant (found
    by this feature's own test: two different schools' first payment of
    the year both produced "REC-2026-00001" and the second insert failed
    on a UniqueViolation). Changing that column's constraint to a
    composite (tenant_id, reference) unique index would be the cleaner
    long-term fix but touches an existing, working index — out of scope
    for this pass."""
    year = datetime.now().year
    seq = db.execute(text("""
        INSERT INTO payment_reference_counters (id, tenant_id, year, last_value, updated_at)
        VALUES (gen_random_uuid(), :tid, :year, 1, NOW())
        ON CONFLICT (tenant_id, year)
        DO UPDATE SET last_value = payment_reference_counters.last_value + 1, updated_at = NOW()
        RETURNING last_value
    """), {"tid": tenant_id, "year": year}).scalar()
    tenant_short = str(tenant_id).replace("-", "")[:6]
    return f"{prefix}-{year}-{seq:05d}-{tenant_short}"


# ─── Schemas inline ───────────────────────────────────────────────────────────

_METHOD_LABELS = {"CASH": "Espèces", "BANK_TRANSFER": "Virement", "MOBILE_MONEY": "Mobile Money",
                  "CARD": "Carte", "CHECK": "Chèque"}


def _method_value(method: Optional[str]) -> str:
    return (method or "CASH").upper().replace(" ", "_")


class RegisterPaymentRequest(BaseModel):
    invoice_id: str
    amount: Money = Field(..., gt=0, le=10_000_000)
    method: str
    reference: Optional[str] = None
    notes: Optional[str] = None
    # Date réelle de l'encaissement (ex. transfert Mobile Money reçu la
    # veille). Absente : aujourd'hui. Avant, la date saisie dans l'écran
    # n'était jamais transmise : tout paiement était daté du jour de saisie.
    payment_date: Optional[date] = None

    @field_validator("method")
    @classmethod
    def _known_method(cls, value: str) -> str:
        """Une valeur inconnue de l'énumération PostgreSQL faisait une erreur 500. La saisie est rendue
        telle quelle : elle entre dans l'empreinte d'idempotence, qui doit rester comparable."""
        if _method_value(value) not in PaymentMethod.__members__:
            raise ValueError("Mode de paiement inconnu")
        return value

    @field_validator("payment_date")
    @classmethod
    def _not_in_the_future(cls, value: Optional[date]) -> Optional[date]:
        if value is not None and value > date.today():
            raise ValueError("La date de paiement ne peut pas être dans le futur")
        return value

class ReversePaymentRequest(BaseModel):
    notes: Optional[str] = None

class FeeCreate(BaseModel):
    name: str
    description: Optional[str] = None
    amount: Money = Field(..., gt=0, le=10_000_000)

class FeeUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[Money] = Field(None, gt=0, le=10_000_000)

class InvoiceReminderRequest(BaseModel):
    # None = toutes les sommes en retard. Au-delà de 500 : refus explicite, jamais de coupe silencieuse.
    invoice_ids: Optional[List[str]] = Field(None, max_length=500)


# ─── Payment endpoints ────────────────────────────────────────────────────────

def _period_filter(column: str, date_from: Optional[date], date_to: Optional[date], params: dict) -> str:
    """Fragment SQL de période (bornes incluses). `column` est une constante
    du code appelant, jamais une valeur reçue ; les dates sont liées."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="La date de début est postérieure à la date de fin")
    fragment = ""
    if date_from:
        fragment += f" AND {column} >= :date_from"
        params["date_from"] = date_from
    if date_to:
        fragment += f" AND {column} <= :date_to"
        params["date_to"] = date_to
    return fragment


@router.get("/overview/")
def finance_overview(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """Full tenant-scoped financial totals, independent of list pagination.

    Parents retain the same child-level restrictions as invoice/payment lists.
    Only COMPLETED payments count as revenue: reversed or pending transfers
    must never be reported as cash received.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    invoice_filter, invoice_scope = parent_student_filter(
        db, tenant_id=tenant_id, user=current_user,
        column="i.student_id", requested_student_id=None,
    )
    payment_filter, payment_scope = parent_student_filter(
        db, tenant_id=tenant_id, user=current_user,
        column="p.student_id", requested_student_id=None,
    )
    # Périmètre par cycle (B2d) : totaux calculés sur les seuls élèves du périmètre.
    inv_scope_sql, inv_scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="fovi")
    pay_scope_sql, pay_scope_binds = student_scope_and(db, tenant_id, current_user, "p.student_id", tag="fovp")
    invoices = db.execute(text(f"""
        SELECT COUNT(*) AS total_invoices,
               COUNT(*) FILTER (WHERE i.status = 'PAID') AS paid_invoices,
               COUNT(*) FILTER (WHERE {OVERDUE_AMOUNT_SQL} > 0) AS overdue_invoices,
               COALESCE(SUM(
                   CASE WHEN i.status NOT IN ('PAID', 'CANCELLED')
                        THEN GREATEST(i.total_amount - COALESCE(i.paid_amount, 0), 0)
                        ELSE 0 END
               ), 0) AS outstanding_amount
        FROM invoices i{SCHEDULE_JOIN_SQL}
        WHERE i.tenant_id = :tenant_id {invoice_filter}{inv_scope_sql}
    """).bindparams(*inv_scope_binds), {"tenant_id": tenant_id, **invoice_scope}).mappings().one()
    payments = db.execute(text(f"""
        SELECT COUNT(*) FILTER (WHERE p.status = 'COMPLETED') AS completed_payments,
               COALESCE(SUM(CASE WHEN p.status = 'COMPLETED'
                   THEN p.amount ELSE 0 END), 0) AS received_amount
        FROM payments p
        WHERE p.tenant_id = :tenant_id {payment_filter}{pay_scope_sql}
    """).bindparams(*pay_scope_binds), {"tenant_id": tenant_id, **payment_scope}).mappings().one()
    return {
        "total_invoices": int(invoices["total_invoices"]),
        "paid_invoices": int(invoices["paid_invoices"]),
        "overdue_invoices": int(invoices["overdue_invoices"]),
        "outstanding_amount": float(invoices["outstanding_amount"]),
        "completed_payments": int(payments["completed_payments"]),
        "received_amount": float(payments["received_amount"]),
    }


@router.get("/payments/")
def list_payments(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    student_id: Optional[str] = None,
    pay_status: Optional[str] = Query(None, alias="status"),
    date_from: Optional[date] = Query(None, description="payment_date >= (AAAA-MM-JJ)"),
    date_to: Optional[date] = Query(None, description="payment_date <= (AAAA-MM-JJ)"),
):
    """List payments with pagination — includes student info.

    `date_from` / `date_to` / `status` : facultatifs (exports comptables par
    période). Sans eux, comportement inchangé."""
    tenant_id = _get_tenant_id(request, current_user, db)
    offset = (page - 1) * page_size
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": offset}

    # Un PARENT ne voit que les paiements de SES enfants.
    extra, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                column="p.student_id", requested_student_id=student_id)
    params.update(scope_params)
    if student_id:
        extra += " AND p.student_id = :student_id"
        params["student_id"] = student_id
    extra += _period_filter("p.payment_date", date_from, date_to, params)
    if pay_status:
        extra += " AND p.status = :pay_status"
        params["pay_status"] = pay_status
    # Périmètre par cycle (B2d) : filtré avant LIMIT et avant le comptage.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "p.student_id", tag="fpay")
    extra += scope_sql

    sql = text(f"""
        SELECT p.id, p.amount, p.payment_date, p.payment_method, p.reference, p.notes, p.status,
               p.invoice_id, p.student_id,
               s.first_name, s.last_name, s.registration_number,
               i.invoice_number
        FROM payments p
        LEFT JOIN students s ON p.student_id = s.id
        LEFT JOIN invoices i ON p.invoice_id = i.id
        WHERE p.tenant_id = :tenant_id {extra}
        -- id départage les égalités : sans lui, l'ordre d'une page à l'autre
        -- n'est pas garanti (lignes servies deux fois ou jamais, V2-017).
        ORDER BY p.payment_date DESC, p.id DESC
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds)
    rows = db.execute(sql, params).fetchall()

    count_sql = text(f"SELECT COUNT(*) FROM payments p WHERE p.tenant_id = :tenant_id {extra}").bindparams(*scope_binds)
    total = db.execute(count_sql, {k: v for k, v in params.items() if k not in ("limit", "offset")}).scalar() or 0

    items = []
    for r in rows:
        items.append({
            "id": str(r.id), "amount": float(r.amount or 0),
            "payment_date": r.payment_date.isoformat() if r.payment_date else None,
            "payment_method": r.payment_method, "reference": r.reference,
            "notes": r.notes, "status": r.status, "invoice_id": str(r.invoice_id) if r.invoice_id else None,
            "invoices": {"invoice_number": r.invoice_number} if r.invoice_number else None,
            "students": {
                "first_name": r.first_name, "last_name": r.last_name,
                "registration_number": r.registration_number
            } if r.first_name else None
        })

    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size,
            "pages": math.ceil(float(total or 0) / page_size) if total and total > 0 else 1}


@router.get("/export/")
def export_payments_csv(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    student_id: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
):
    """Export CSV des paiements — Phase 1 (commercialisation), pièce
    explicitement demandée par l'audit et absente jusqu'ici (seuls les
    agrégats /analytics/ étaient exportables, jamais la liste brute des
    paiements). Même filtre tenant_id que list_payments/register_payment ;
    aucune limite de page ici par construction (c'est un export), mais
    borné à 5000 lignes pour éviter un export incontrôlé sur un tenant à
    très fort volume — au-delà, recommander un export par période.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    params: dict = {"tenant_id": tenant_id}
    # Un PARENT n'exporte que les paiements de SES enfants.
    extra, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                column="p.student_id", requested_student_id=student_id)
    params.update(scope_params)
    if student_id:
        extra += " AND p.student_id = :student_id"
        params["student_id"] = student_id
    if status_filter:
        extra += " AND p.status = :status_filter"
        params["status_filter"] = status_filter
    # Périmètre par cycle (B2d) : aucune ligne d'un élève hors périmètre dans le fichier.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "p.student_id", tag="fexp")
    extra += scope_sql

    rows = db.execute(text(f"""
        SELECT p.reference, p.payment_date, p.amount, p.currency, p.payment_method, p.status,
               s.first_name, s.last_name, s.registration_number, i.invoice_number
        FROM payments p
        LEFT JOIN students s ON p.student_id = s.id
        LEFT JOIN invoices i ON p.invoice_id = i.id
        WHERE p.tenant_id = :tenant_id {extra}
        ORDER BY p.payment_date DESC
        LIMIT 5000
    """).bindparams(*scope_binds), params).fetchall()

    from app.utils.csv_safety import csv_safe

    # Textes neutralisés ; le montant reste un nombre.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["reference", "date", "eleve", "matricule", "facture", "montant", "devise", "mode", "statut"])
    # Ligne dépaquetée une seule fois (ordre du SELECT) : l'accès par attribut coûtait, sur des
    # milliers de lignes, autant de CPU que la neutralisation elle-même.
    writer.writerows(
        (
            csv_safe(reference), payment_date.isoformat() if payment_date else "",
            csv_safe(f"{first_name or ''} {last_name or ''}".strip()), csv_safe(registration_number),
            csv_safe(invoice_number), amount, csv_safe(currency or "GNF"), payment_method, pay_status,
        )
        for (reference, payment_date, amount, currency, payment_method, pay_status,
             first_name, last_name, registration_number, invoice_number) in rows
    )
    buffer.seek(0)
    content = buffer.getvalue()

    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="EXPORT_PAYMENTS", resource_type="PAYMENT",
        details={"count": len(rows), "student_id": student_id, "status": status_filter},
    )
    db.commit()

    date_str = datetime.now().strftime("%Y%m%d")
    return StreamingResponse(
        iter([content.encode("utf-8-sig")]),  # ajoute le BOM attendu par Excel
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="paiements_{date_str}.csv"'},
    )


def _receipt_html(*, tenant_name: str, receipt_number: str, student_name: str,
                   registration_number: str, amount: float, currency: str,
                   payment_date: str, method: str, status_label: str, reversed_notes: str = "") -> str:
    """Minimal, print-friendly HTML receipt — same base64-encoded-HTML
    pattern already used for bulletins (school_life.py:generate-report-
    card/v2/), so the frontend can reuse the exact same "open + browser
    print-to-PDF" flow instead of introducing a new PDF rendering path."""
    esc = lambda s: (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    reversed_block = (
        f'<p style="color:#b91c1c;font-weight:bold;">Paiement annulé — {esc(reversed_notes)}</p>'
        if status_label == "REVERSED" else ""
    )
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>Reçu {esc(receipt_number)}</title>
<style>
body {{ font-family: Arial, sans-serif; max-width: 600px; margin: 40px auto; color: #1f2937; }}
h1 {{ font-size: 20px; border-bottom: 2px solid #1f2937; padding-bottom: 8px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 16px; }}
td {{ padding: 6px 0; }}
td:first-child {{ color: #6b7280; width: 40%; }}
.amount {{ font-size: 24px; font-weight: bold; margin-top: 16px; }}
</style></head><body>
<h1>{esc(tenant_name)}</h1>
<p>Reçu de paiement N° <strong>{esc(receipt_number)}</strong></p>
{reversed_block}
<table>
<tr><td>Élève / Étudiant</td><td>{esc(student_name)}</td></tr>
<tr><td>N° d'inscription</td><td>{esc(registration_number)}</td></tr>
<tr><td>Date</td><td>{esc(payment_date)}</td></tr>
<tr><td>Mode de paiement</td><td>{esc(method)}</td></tr>
<tr><td>Statut</td><td>{esc(status_label)}</td></tr>
</table>
<p class="amount">{amount:,.0f} {esc(currency)}</p>
</body></html>"""


@router.get("/{payment_id}/receipt/")
def get_payment_receipt(
    request: Request,
    payment_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """Reçu de paiement numéroté (numéro = la référence unique déjà générée
    à l'enregistrement du paiement — voir reference dans register_payment).
    Retourne du HTML encodé en base64, même format que les bulletins, pour
    que le frontend imprime en PDF via la même mécanique déjà en place."""
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : 404 identique (inexistant / autre établissement / hors périmètre).
    require_payment_in_scope(db, tenant_id, current_user, payment_id)

    row = db.execute(text("""
        SELECT p.student_id, p.reference, p.amount, p.currency, p.payment_date, p.payment_method, p.status, p.notes,
               s.first_name, s.last_name, s.registration_number,
               t.name AS tenant_name
        FROM payments p
        LEFT JOIN students s ON p.student_id = s.id
        LEFT JOIN tenants t ON p.tenant_id = t.id
        WHERE p.id = :pid AND p.tenant_id = :tid
    """), {"pid": payment_id, "tid": tenant_id}).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Paiement introuvable")

    # SECURITY FIX (institutional-readiness audit, 2026-09): fetched by id +
    # tenant_id only — a PARENT (payments:read) could pull another family's
    # receipt (amount, method, reference) by guessing/enumerating a payment
    # id. The sibling invoices-list endpoint already applies this exact
    # "un PARENT ne voit que les factures de SES enfants" rule; this
    # single-record route never got it.
    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "ACCOUNTANT",
                          "SECRETARY", "STAFF"}
    if "PARENT" in roles and not privileged:
        is_own_child = db.execute(text(
            "SELECT 1 FROM parent_students WHERE tenant_id = :tid AND parent_id = :uid AND student_id = :sid"
        ), {"tid": tenant_id, "uid": current_user.get("id"), "sid": str(row["student_id"])}).first()
        if not is_own_child:
            raise HTTPException(status_code=404, detail="Paiement introuvable")

    html_content = _receipt_html(
        tenant_name=row["tenant_name"] or "",
        receipt_number=row["reference"] or payment_id,
        student_name=f"{row['first_name'] or ''} {row['last_name'] or ''}".strip(),
        registration_number=row["registration_number"] or "",
        amount=float(row["amount"] or 0),
        currency=row["currency"] or "GNF",
        payment_date=row["payment_date"].isoformat() if row["payment_date"] else "",
        method=_METHOD_LABELS.get(row["payment_method"], row["payment_method"] or ""),
        status_label=row["status"] or "",
        reversed_notes=row["notes"] or "",
    )
    encoded = base64.b64encode(html_content.encode("utf-8")).decode("ascii")
    return {"html": encoded, "format": "html", "receipt_number": row["reference"] or payment_id}


@router.post("/register/", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def register_payment(
    request: Request,
    body: RegisterPaymentRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """
    Atomic: register a payment and update the linked invoice status.
    Replaces the Supabase RPC `register_payment`.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    user_id = current_user.get("id")

    # Périmètre par cycle (B2d) : la facture (donc son élève) doit être dans le périmètre,
    # vérifié AVANT l'encaissement ; la même condition est reprise dans l'UPDATE atomique ci-dessous
    # pour qu'aucun changement d'élève concurrent ne l'affaiblisse.
    require_invoice_in_scope(db, tenant_id, current_user, body.invoice_id)
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="freg")

    # Idempotence (P0 intégrité financière, audit 2026-11-02) : un client qui
    # renvoie la même requête — réponse perdue sur réseau mobile, double clic,
    # rejeu automatique sur 502/504 — avec le même X-Idempotency-Key reçoit le
    # résultat du premier envoi au lieu d'un second encaissement.
    idem_key = request.headers.get("x-idempotency-key")
    request_body = body.model_dump(mode="json")
    replay = _idempotent_replay(db, tenant_id, user_id, idem_key, request_body)
    if replay is not None:
        return replay

    # Mise à jour CONDITIONNELLE et ATOMIQUE de la facture, avant tout
    # encaissement. Auparavant : lecture de paid_amount, calcul en Python,
    # réécriture — deux encaissements simultanés lisaient le même solde,
    # passaient tous deux le contrôle de trop-perçu et la facture ne comptait
    # qu'un des deux paiements (mise à jour perdue). Ici, la ligne est
    # verrouillée par l'UPDATE ; une requête concurrente attend puis réévalue
    # la condition sur la valeur à jour (PostgreSQL, READ COMMITTED).
    updated = db.execute(text("""
        UPDATE invoices
           SET paid_amount = COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC),
               updated_at = NOW()
         WHERE id = :invoice_id AND tenant_id = :tenant_id
           AND status NOT IN ('PAID', 'CANCELLED')
           AND COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC) <= total_amount""" + scope_sql + """
     RETURNING student_id, paid_amount, total_amount
    """).bindparams(*scope_binds), {"amount": body.amount, "invoice_id": body.invoice_id, "tenant_id": tenant_id}).mappings().first()

    if not updated:
        inv = db.execute(text("""
            SELECT total_amount, paid_amount, status FROM invoices
            WHERE id = :invoice_id AND tenant_id = :tenant_id
        """), {"invoice_id": body.invoice_id, "tenant_id": tenant_id}).mappings().first()
        db.rollback()
        # Rejeu concurrent d'une opération qui vient de solder la facture :
        # c'est le résultat de cette opération qu'il faut renvoyer.
        replay = _idempotent_replay(db, tenant_id, user_id, idem_key, request_body)
        if replay is not None:
            return replay
        # Facture sortie du périmètre entre le contrôle et l'encaissement : 404, pas un message de solde.
        require_invoice_in_scope(db, tenant_id, current_user, body.invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Facture introuvable")
        if inv["status"] == "PAID":
            raise HTTPException(status_code=400, detail="Cette facture est déjà soldée")
        if inv["status"] == "CANCELLED":
            raise HTTPException(status_code=400, detail="Cette facture est annulée")
        remaining = float(inv["total_amount"]) - float(inv["paid_amount"] or 0)
        raise HTTPException(
            status_code=400,
            detail=f"Le montant dépasse le solde restant dû ({remaining:.2f})",
        )

    new_paid = float(updated["paid_amount"])
    new_status = "PAID" if new_paid >= float(updated["total_amount"]) else "PARTIAL"
    # La ligne est verrouillée par l'UPDATE ci-dessus jusqu'au commit : le
    # statut est dérivé du montant qui vient d'être écrit.
    db.execute(text("""
        UPDATE invoices SET status = :status WHERE id = :invoice_id AND tenant_id = :tenant_id
    """), {"status": new_status, "invoice_id": body.invoice_id, "tenant_id": tenant_id})
    reference = body.reference or _next_payment_reference(db, tenant_id)

    # Insert payment — colonnes alignées sur le modèle Payment
    # (pas de received_by dans le schéma ; l'auteur est tracé via l'audit log).
    try:
        payment_id = db.execute(text("""
            INSERT INTO payments (id, tenant_id, student_id, invoice_id, amount, payment_method,
                                  reference, notes, status, payment_date, created_at, updated_at)
            VALUES (:id, :tenant_id, :student_id, :invoice_id, :amount, :method,
                    :reference, :notes, 'COMPLETED', COALESCE(:payment_date, CURRENT_DATE), NOW(), NOW())
            RETURNING id
        """), {
            "id": str(_uuid.uuid4()),
            "tenant_id": tenant_id, "student_id": str(updated["student_id"]),
            "invoice_id": body.invoice_id,
            "amount": body.amount, "method": _method_value(body.method),
            "reference": reference, "notes": body.notes, "payment_date": body.payment_date,
        }).scalar()
    except IntegrityError:
        # payments.reference est unique : la même référence Mobile Money /
        # bancaire saisie deux fois est un doublon d'encaissement, pas une
        # erreur serveur. Rien n'est conservé (la facture est restaurée).
        # Cas particulier : rejeu concurrent de la MÊME opération (même clé)
        # — le premier envoi vient d'être validé, on renvoie son résultat.
        db.rollback()
        replay = _idempotent_replay(db, tenant_id, user_id, idem_key, request_body)
        if replay is not None:
            return replay
        raise HTTPException(
            status_code=409,
            detail="Un paiement portant cette référence est déjà enregistré.",
        )

    log_audit(
        db,
        user_id=user_id,
        tenant_id=tenant_id,
        action="REGISTER_PAYMENT",
        resource_type="PAYMENT",
        resource_id=str(payment_id),
        details={"invoice_id": body.invoice_id, "amount": body.amount, "method": body.method, "reference": reference}
    )

    response = {"id": str(payment_id), "reference": reference, "status": new_status, "paid_amount": new_paid}

    # La clé d'idempotence est écrite DANS la transaction du paiement : un
    # rejeu concurrent portant la même clé échoue sur la contrainte unique au
    # commit, son encaissement est annulé, et il reçoit la réponse du premier.
    if idem_key:
        db.add(new_idempotency_record(
            tenant_id=tenant_id, user_id=user_id, key=idem_key, method="POST",
            endpoint="/payments/register/", request_body=request_body,
            response_body=response, status_code=201,
        ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        replay = _idempotent_replay(db, tenant_id, user_id, idem_key, request_body)
        if replay is not None:
            return replay
        raise
    return response


def _idempotent_replay(db: Session, tenant_id: str, user_id: str, idem_key: Optional[str], request_body: dict):
    """Réponse déjà enregistrée pour cette clé, ou None."""
    if not idem_key:
        return None
    cached = get_idempotent_response_or_lock(
        db, tenant_id=tenant_id, user_id=user_id, key=idem_key,
        method="POST", endpoint="/payments/register/", request_body=request_body,
    )
    return cached[0] if cached is not None else None


@router.post("/{payment_id}/reverse/")
@limiter.limit("5/minute")
def reverse_payment(
    request: Request,
    payment_id: str,
    body: ReversePaymentRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """
    Reverse (cancel) a payment and revert invoice status.
    Replaces the Supabase RPC `reverse_payment`.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : le paiement ET sa facture (qu'on décrémente) doivent être dans le
    # périmètre ; 404 identique à un paiement inexistant, avant toute écriture.
    require_payment_in_scope(db, tenant_id, current_user, payment_id, with_invoice=True)

    # Bascule ATOMIQUE vers REVERSED : deux annulations simultanées du même
    # paiement passaient toutes deux le contrôle de statut (lu puis écrit en
    # deux temps) et décrémentaient la facture deux fois.
    # Seul un paiement ENCAISSÉ s'annule (FIN-02, audit 2026-11-03) : annuler
    # un paiement PENDING/FAILED (passerelle) retirait de la facture un montant
    # jamais reçu ; un REFUNDED a déjà été rendu.
    pay = db.execute(text("""
        UPDATE payments SET status = 'REVERSED', notes = :notes, updated_at = NOW()
         WHERE id = :payment_id AND tenant_id = :tenant_id AND status = 'COMPLETED'
     RETURNING id, amount, invoice_id
    """), {"payment_id": payment_id, "notes": body.notes, "tenant_id": tenant_id}).mappings().first()

    if not pay:
        exists = db.execute(text("""
            SELECT status FROM payments WHERE id = :payment_id AND tenant_id = :tenant_id
        """), {"payment_id": payment_id, "tenant_id": tenant_id}).first()
        db.rollback()
        if not exists:
            raise HTTPException(status_code=404, detail="Paiement introuvable")
        current = getattr(exists[0], "value", exists[0])
        if current == "REVERSED":
            raise HTTPException(status_code=400, detail="Ce paiement est déjà annulé")
        raise HTTPException(
            status_code=400,
            detail=f"Seul un paiement encaissé peut être annulé (statut actuel : {current})",
        )

    # Décrément atomique de la facture (jamais sous zéro), statut recalculé
    # sur la même valeur.
    if pay["invoice_id"]:
        inv = db.execute(text("""
            UPDATE invoices
               SET paid_amount = CASE WHEN COALESCE(paid_amount, 0) - CAST(:amount AS NUMERIC) < 0 THEN 0
                                      ELSE COALESCE(paid_amount, 0) - CAST(:amount AS NUMERIC) END,
                   updated_at = NOW()
             WHERE id = :inv_id AND tenant_id = :tenant_id
         RETURNING paid_amount, total_amount
        """), {"amount": pay["amount"], "inv_id": str(pay["invoice_id"]), "tenant_id": tenant_id}).mappings().first()
        if inv:
            new_paid = float(inv["paid_amount"] or 0)
            new_status = "PAID" if new_paid >= float(inv["total_amount"] or 0) else ("PARTIAL" if new_paid > 0 else "PENDING")
            db.execute(text("""
                UPDATE invoices SET status = :status WHERE id = :inv_id AND tenant_id = :tenant_id
            """), {"status": new_status, "inv_id": str(pay["invoice_id"]), "tenant_id": tenant_id})

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="REVERSE_PAYMENT",
        resource_type="PAYMENT",
        resource_id=payment_id,
        details={"amount": float(pay["amount"]), "notes": body.notes}
    )

    db.commit()
    return {"message": "Paiement annulé avec succès"}


@router.get("/sequence/")
def get_next_sequence(
    prefix: str = Query("PAY-"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """Generate a unique reference/sequence number. Replaces `get_next_sequence_number` RPC."""
    year = datetime.now().year
    seq = secrets.token_hex(4).upper()
    return f"{prefix}{year}-{seq}"


# ─── Invoice endpoints ────────────────────────────────────────────────────────

@router.get("/invoices/")
def list_invoices(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    student_id: Optional[str] = None,
    inv_status: Optional[str] = Query(None, alias="status"),
    date_from: Optional[date] = Query(None, description="issue_date >= (AAAA-MM-JJ)"),
    date_to: Optional[date] = Query(None, description="issue_date <= (AAAA-MM-JJ)"),
):
    """List invoices with full student info — replaces Supabase join query."""
    tenant_id = _get_tenant_id(request, current_user, db)
    offset = (page - 1) * page_size
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": offset}

    # ── Règle métier : un PARENT ne voit que les factures de SES enfants ──
    filters, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                  column="i.student_id", requested_student_id=student_id)
    params.update(scope_params)

    if student_id:
        filters += " AND i.student_id = :student_id"
        params["student_id"] = student_id
    if inv_status:
        filters += " AND i.status = :inv_status"
        params["inv_status"] = inv_status
    filters += _period_filter("i.issue_date", date_from, date_to, params)
    # Périmètre par cycle (B2d) : filtré avant LIMIT et avant le comptage.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="finv")
    filters += scope_sql

    sql = text(f"""
        SELECT i.id, i.invoice_number, i.total_amount, i.paid_amount, i.status,
               i.due_date, i.issue_date, i.notes, i.items, i.student_id,
               i.has_payment_plan, i.installments_count, i.created_at,
               s.first_name, s.last_name, s.registration_number, s.phone
        FROM invoices i
        LEFT JOIN students s ON s.id = i.student_id
        WHERE i.tenant_id = :tenant_id {filters}
        -- id départage les égalités (même raison que la liste des paiements).
        ORDER BY i.created_at DESC, i.id DESC
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds)
    rows = db.execute(sql, params).fetchall()

    count_sql = text(f"SELECT COUNT(*) FROM invoices i WHERE i.tenant_id = :tenant_id {filters}").bindparams(*scope_binds)
    total = db.execute(count_sql, {k: v for k, v in params.items() if k not in ("limit", "offset")}).scalar() or 0

    items = []
    for r in rows:
        items.append({
            "id": str(r.id), "invoice_number": r.invoice_number,
            "total_amount": float(r.total_amount or 0), "paid_amount": float(r.paid_amount or 0),
            "status": r.status, "due_date": r.due_date.isoformat() if r.due_date else None,
            "issue_date": r.issue_date.isoformat() if r.issue_date else None,
            "notes": r.notes, "items": r.items,
            "has_payment_plan": r.has_payment_plan, "installments_count": r.installments_count,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "student_id": str(r.student_id) if r.student_id else None,
            "students": {
                "first_name": r.first_name, "last_name": r.last_name,
                "registration_number": r.registration_number, "phone": r.phone
            } if r.first_name else None
        })

    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size,
            "pages": math.ceil(float(total or 0) / page_size) if total and total > 0 else 1}


@router.get("/invoices/export/")
def export_invoices_csv(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    student_id: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
):
    """Export CSV des factures (F03 — industrialisation des exports).

    Jusqu'ici, seule la liste des PAIEMENTS était exportable (`/export/`
    ci-dessus) : aucun moyen d'obtenir d'un coup la liste des FACTURES, en
    particulier des impayés (`status=OVERDUE`) — un besoin métier à fort
    enjeu (relance, comptabilité) resté sans export alors que
    `list_invoices` existait déjà avec le même filtre `status`. Même
    périmètre tenant/parent/cycle, même neutralisation de formules, même
    plafond de lignes que `export_payments_csv` : changement ciblé, aucune
    nouvelle logique de portée introduite.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    params: dict = {"tenant_id": tenant_id}
    # Un PARENT n'exporte que les factures de SES enfants.
    extra, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                column="i.student_id", requested_student_id=student_id)
    params.update(scope_params)
    if student_id:
        extra += " AND i.student_id = :student_id"
        params["student_id"] = student_id
    if status_filter:
        extra += " AND i.status = :status_filter"
        params["status_filter"] = status_filter
    # Périmètre par cycle (B2d) : aucune ligne d'un élève hors périmètre dans le fichier.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="fiexp")
    extra += scope_sql

    rows = db.execute(text(f"""
        SELECT i.invoice_number, i.issue_date, i.due_date, i.total_amount, i.paid_amount,
               i.currency, i.status,
               s.first_name, s.last_name, s.registration_number
        FROM invoices i
        LEFT JOIN students s ON s.id = i.student_id
        WHERE i.tenant_id = :tenant_id {extra}
        ORDER BY i.due_date ASC
        LIMIT 5000
    """).bindparams(*scope_binds), params).fetchall()

    from app.utils.csv_safety import csv_safe

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "facture", "date_emission", "echeance", "eleve", "matricule",
        "montant_total", "montant_paye", "solde_du", "devise", "statut",
    ])
    writer.writerows(
        (
            csv_safe(invoice_number), issue_date.isoformat() if issue_date else "",
            due_date.isoformat() if due_date else "",
            csv_safe(f"{first_name or ''} {last_name or ''}".strip()), csv_safe(registration_number),
            total_amount, paid_amount, (total_amount or 0) - (paid_amount or 0),
            csv_safe(currency or "GNF"), inv_status,
        )
        for (invoice_number, issue_date, due_date, total_amount, paid_amount, currency, inv_status,
             first_name, last_name, registration_number) in rows
    )
    buffer.seek(0)
    content = buffer.getvalue()

    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="EXPORT_INVOICES", resource_type="INVOICE",
        details={"count": len(rows), "student_id": student_id, "status": status_filter},
    )
    db.commit()

    date_str = datetime.now().strftime("%Y%m%d")
    return StreamingResponse(
        iter([content.encode("utf-8-sig")]),  # BOM attendu par Excel
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="factures_{date_str}.csv"'},
    )


class InvoiceCreateBody(BaseModel):
    student_id: str
    invoice_number: Optional[str] = None
    total_amount: Money = Field(..., gt=0, le=10_000_000)
    items: Optional[Any] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None
    has_payment_plan: bool = False
    installments_count: int = Field(1, ge=1, le=60)

@router.post("/invoices/", status_code=status.HTTP_201_CREATED)
def create_invoice_atomic(
    request: Request,
    body: InvoiceCreateBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """
    Atomic invoice creation with optional payment plan.
    Replaces the Supabase RPC `create_invoice_v3`.
    """
    import json
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : l'élève facturé doit être dans le périmètre, avant l'insertion.
    require_student_in_scope(db, tenant_id, current_user, body.student_id)
    # FIN-IDOR-01 : l'élève facturé doit appartenir à l'établissement, pour tout compte (la clé
    # étrangère accepte un élève d'un autre établissement : la RLS ne s'applique pas à son contrôle).
    # Après le contrôle de périmètre : un compte restreint reçoit le même 404, sans oracle.
    ensure_refs_in_tenant(db, tenant_id, ("students", body.student_id))
    year = datetime.now().year
    invoice_number = body.invoice_number or f"INV-{year}-{secrets.token_hex(4).upper()}"

    invoice_id = db.execute(text("""
        INSERT INTO invoices (id, tenant_id, student_id, invoice_number, total_amount, paid_amount,
                              subtotal, tax_amount, discount_amount,
                              items, due_date, issue_date, notes, has_payment_plan, installments_count,
                              status, created_at, updated_at)
        -- due_date est NOT NULL en base mais facultative dans l'API : sans
        -- échéance, la création échouait en 500 ; on retient la date d'émission.
        VALUES (:id, :tenant_id, :student_id, :invoice_number, :total_amount, 0,
                :total_amount, 0, 0,
                :items, COALESCE(:due_date, CURRENT_DATE), COALESCE(:due_date, CURRENT_DATE), :notes, :has_payment_plan, :installments_count,
                'PENDING', NOW(), NOW())
        RETURNING id
    """), {
        "id": str(_uuid.uuid4()),
        "tenant_id": tenant_id, "student_id": body.student_id,
        "invoice_number": invoice_number, "total_amount": body.total_amount,
        "items": json.dumps(body.items) if body.items else None,
        "due_date": body.due_date or None,
        "notes": body.notes,
        "has_payment_plan": body.has_payment_plan,
        "installments_count": body.installments_count
    }).scalar()

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="CREATE",
        resource_type="INVOICE",
        resource_id=str(invoice_id),
        details={"invoice_number": invoice_number, "total_amount": body.total_amount, "student_id": body.student_id}
    )

    db.commit()
    return {"invoice_id": str(invoice_id), "invoice_number": invoice_number}


@router.put("/invoices/{invoice_id}/")
def update_invoice_endpoint(
    request: Request,
    invoice_id: str,
    body: InvoiceCreateBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Update an invoice."""
    import json
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : élève actuel de la facture ET élève de destination dans le
    # périmètre, avant toute écriture (une facture ne peut pas être « sortie » du périmètre).
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id)
    require_student_in_scope(db, tenant_id, current_user, body.student_id)

    # BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): editing
    # total_amount (e.g. applying a discount, or correcting an amount)
    # never recalculated status against the invoice's existing paid_amount
    # — a PARTIAL invoice whose total was reduced below paid_amount stayed
    # PARTIAL forever instead of becoming PAID, and vice versa. Same
    # PENDING/PARTIAL/PAID logic as register_payment().
    existing = db.execute(text("""
        SELECT paid_amount FROM invoices WHERE id = :invoice_id AND tenant_id = :tenant_id
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Facture introuvable")
    # DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09): unlike
    # create, this update never re-checked student_id against the
    # caller's tenant — an existing, possibly-paid invoice could be
    # re-pointed to an arbitrary/cross-tenant student, breaking that
    # student's (or another tenant's) financial records.
    student = db.execute(text(
        "SELECT id FROM students WHERE id = :sid AND tenant_id = :tenant_id"
    ), {"sid": body.student_id, "tenant_id": tenant_id}).first()
    if not student:
        raise HTTPException(status_code=404, detail="Élève introuvable dans cet établissement")
    paid_amount = float(existing["paid_amount"] or 0)
    new_status = "PAID" if paid_amount >= float(body.total_amount) else ("PARTIAL" if paid_amount > 0 else "PENDING")

    result = db.execute(text("""
        UPDATE invoices SET
            student_id = :student_id,
            -- FIN-PUT-01 : numéro et échéance facultatifs dans le corps, NOT NULL en base ;
            -- omis = valeur existante conservée (écrire NULL répondait 500).
            invoice_number = COALESCE(:invoice_number, invoice_number),
            total_amount = :total_amount,
            items = :items,
            due_date = COALESCE(:due_date, due_date),
            notes = :notes,
            has_payment_plan = :has_payment_plan,
            installments_count = :installments_count,
            status = :status,
            updated_at = NOW()
        WHERE id = :invoice_id AND tenant_id = :tenant_id
    """), {
        "tenant_id": tenant_id, "invoice_id": invoice_id,
        "student_id": body.student_id, "invoice_number": body.invoice_number or None,
        "total_amount": body.total_amount,
        "items": json.dumps(body.items) if body.items else None,
        "due_date": body.due_date if body.due_date else None,
        "notes": body.notes,
        "has_payment_plan": body.has_payment_plan,
        "installments_count": body.installments_count,
        "status": new_status,
    })
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Facture introuvable")

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE",
        resource_type="INVOICE",
        resource_id=invoice_id,
        details={"invoice_number": body.invoice_number, "total_amount": body.total_amount}
    )

    db.commit()
    return {"message": "Facture mise à jour"}


@router.delete("/invoices/{invoice_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice_endpoint(
    request: Request,
    invoice_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Delete an invoice by ID.

    SECURITY/DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09):
    this endpoint used to run an unconditional DELETE regardless of the
    invoice's status or payment history — docs/PAYMENTS_READINESS.md even
    flagged it as "(brouillon uniquement — à vérifier)" without the check
    ever having been added. Any holder of payments:write (TENANT_ADMIN,
    DIRECTOR, ACCOUNTANT) could delete a fully PAID invoice: Payment.
    invoice_id is ON DELETE SET NULL (see app/models/payment.py), so the
    invoice's line items/amounts/dates would be gone forever and every
    payment ever registered against it would be silently orphaned
    (invoice_id → NULL) — directly contradicting this same doc's headline
    claim that the payments module never physically deletes financial
    history. Now blocked whenever ANY payment (including a reversed one)
    references this invoice, so the audit trail can't be severed this way.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    from app.models.payment import Invoice as InvoiceModel, Payment as PaymentModel
    try:
        UUID(str(invoice_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Facture introuvable")
    # FOR UPDATE conflicts with the KEY SHARE taken by FK inserts. A payment
    # committed while this query waits is visible to the following check at
    # READ COMMITTED; no insert can slip between that check and deletion.
    # Périmètre par cycle (B2d) : la condition est dans la MÊME requête verrouillante (élève
    # de la facture dans le périmètre), sans fenêtre entre contrôle et verrou ; hors périmètre = 404.
    invoice_query = select(InvoiceModel.id).where(
        InvoiceModel.id == invoice_id, InvoiceModel.tenant_id == tenant_id,
    )
    if is_cycle_restricted(current_user):
        invoice_query = invoice_query.where(student_scope_clause(
            InvoiceModel.student_id, scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id,
        ))
    invoice_row = db.execute(invoice_query.with_for_update()).first()
    if not invoice_row:
        raise HTTPException(status_code=404, detail="Facture introuvable")

    has_payments = db.execute(select(PaymentModel.id).where(
        PaymentModel.invoice_id == invoice_id,
    ).limit(1)).first()
    if has_payments:
        raise HTTPException(
            status_code=400,
            detail=(
                "Impossible de supprimer une facture ayant des paiements "
                "enregistrés, même annulés — l'historique financier ne peut "
                "jamais être effacé. Utilisez le statut de la facture pour "
                "la marquer autrement si besoin."
            ),
        )

    result = db.execute(delete(InvoiceModel).where(
        InvoiceModel.id == invoice_id, InvoiceModel.tenant_id == tenant_id,
    ).execution_options(synchronize_session=False))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Facture introuvable")

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="DELETE",
        resource_type="INVOICE",
        resource_id=invoice_id,
    )

    db.commit()
    return None


def _deliver_reminders_background(svc, deliveries: list) -> None:
    """Send push/email (and WhatsApp as a fallback — see below) reminders
    outside the request path.

    Several external calls per family can take minutes; the HTTP worker
    must not be held for that (REMINDER_BATCH_SIZE families per job).

    WhatsApp is normally sent separately via the tracked Arq pipeline
    (send_payment_reminders() enqueues send_whatsapp_notification per
    family, logged in notification_events with retry/webhook-status
    tracking) — each delivery dict here carries a "_skip_whatsapp" flag
    set to True when that enqueue succeeded, so this path doesn't send
    WhatsApp a second time. If the enqueue failed (e.g. Redis down),
    "_skip_whatsapp" is False and WhatsApp goes out through this
    untracked path instead, same as before this pipeline existed —
    push/email are unaffected either way.
    """
    results = {"whatsapp": 0, "push": 0, "sms": 0, "email": 0, "errors": 0}
    original_whatsapp = getattr(svc, "whatsapp", None)
    for delivery in deliveries:
        skip_whatsapp = delivery.pop("_skip_whatsapp", False)
        svc.whatsapp = None if skip_whatsapp else original_whatsapp
        try:
            result = svc.send_payment_reminder(**delivery)
            if result.whatsapp:
                results["whatsapp"] += 1
            if result.push:
                results["push"] += 1
            if result.sms:
                results["sms"] += 1
            if result.email:
                results["email"] += 1
            if not result.any_sent:
                results["errors"] += 1
        except Exception as e:
            logger.error(
                "Reminder send failed for invoice %s: %s",
                delivery.get("invoice_number"), e,
            )
            results["errors"] += 1
    svc.whatsapp = original_whatsapp
    logger.info("Reminder delivery finished: %s", results)


# Familles par tâche d'envoi : chaque tâche doit finir avant job_timeout (300 s) du worker.
REMINDER_BATCH_SIZE = 25
REMINDER_PREVIEW_FAMILIES = 100


@router.get("/reminders/preview/")
def preview_payment_reminders(
    request: Request,
    db: Session = Depends(get_db),
    # Même droit que l'envoi : ``payments:read`` est aussi celui des parents.
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Ce que « relancer toutes les sommes en retard » enverrait maintenant. Aucun envoi, aucune écriture."""
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : seuls les élèves du périmètre sont comptés.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="frem")
    plan = build_reminder_plan(db, tenant_id, scope_sql=scope_sql, scope_binds=scope_binds)
    pending = plan.to_send
    return {
        "families": len(pending),
        "already_sent": len(plan.families) - len(pending),
        "invoices": len(plan.invoices),
        "amounts": [{"currency": currency, "amount": amount} for currency, amount in plan.totals.items()],
        "students_without_parent": plan.students_without_parent,
        "opted_out": sum(family.opted_out for family in pending),
        "items": [
            {
                "parent_id": family.parent_id, "parent_name": family.parent_name,
                "students": list(family.students.values()), "invoices": len(family.invoices),
                "amount_label": family.amount_label, "oldest_due_date": family.invoices[0].due_date,
            }
            for family in pending[:REMINDER_PREVIEW_FAMILIES]
        ],
    }


def _insert_reminder_notifications(db: Session, rows: list) -> bool:
    try:
        with db.begin_nested():
            db.execute(text("""
                INSERT INTO notifications (id, tenant_id, user_id, type, title, message, is_read, created_at)
                VALUES (:nid, :tid, :uid, 'PAYMENT_REMINDER', 'Rappel de paiement', :msg, false, NOW())
            """), rows)
        return True
    except Exception as exc:
        logger.warning("Payment reminder notification batch of %d failed: %s", len(rows), type(exc).__name__)
        return False


def _record_reminders(db: Session, tenant_id, user_id, invoice_ids: Optional[List[str]], scope_sql: str, scope_binds):
    """Partie base de données de l'envoi : plan, notifications dans l'application, audit, validation."""
    # Deux clics simultanés liraient tous deux « rien d'envoyé » : un seul envoi à la fois par établissement.
    if not db.execute(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"),
                      {"key": f"payment_reminders:{tenant_id}"}).scalar():
        raise HTTPException(status_code=409, detail="Un envoi de relances est déjà en cours. Réessayez dans un instant.")
    from app.services.notifications import build_service_from_db

    plan = build_reminder_plan(db, tenant_id, scope_sql=scope_sql, scope_binds=scope_binds, invoice_ids=invoice_ids)
    svc = build_service_from_db(db, tenant_id)
    results = {"in_app": 0, "in_app_failed": 0}
    rows = [{"nid": str(_uuid.uuid4()), "tid": tenant_id, "uid": family.parent_id, "msg": family.message}
            for family in plan.to_send]
    for start in range(0, len(rows), 200):
        batch = rows[start:start + 200]
        if _insert_reminder_notifications(db, batch):
            results["in_app"] += len(batch)
            continue
        # FIN-REMIND-01 : un échec n'annule ni la transaction ni les autres relances ; le lot est
        # repris une par une, l'échec est journalisé et compté.
        for row in batch:
            done = _insert_reminder_notifications(db, [row])
            results["in_app" if done else "in_app_failed"] += 1
            if not done:
                logger.error("Payment reminder in-app notification failed (tenant=%s parent=%s)", tenant_id, row["uid"])
    log_audit(
        db, user_id=user_id, tenant_id=tenant_id, action="SEND_REMINDERS", resource_type="INVOICE",
        details={
            "family_count": len(plan.to_send), "invoice_count": len(plan.invoices),
            "already_sent": len(plan.families) - len(plan.to_send),
            "students_without_parent": plan.students_without_parent,
            **results, "specific_ids": invoice_ids,
        },
    )
    # Validé AVANT les envois externes : la trace du jour empêche un second message identique.
    db.commit()
    return plan, svc, results


@router.post("/send-reminders/")
@limiter.limit("3/minute")
async def send_payment_reminders(
    request: Request,
    body: InvoiceReminderRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Relance les familles : un seul message par parent, quel que soit le nombre de factures.

    Une relance identique n'est pas renvoyée le même jour. La notification dans l'application est
    toujours créée ; WhatsApp, push, SMS et e-mail respectent la préférence « paiements » du parent.
    """
    from app.core.jobs import enqueue_job

    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d). Liste explicite : TOUTES les factures doivent être dans le périmètre
    # (une seule hors périmètre, inexistante ou mal formée = 404, rien n'est envoyé). Sans liste : seuls
    # les élèves du périmètre sont relancés.
    require_invoices_in_scope(db, tenant_id, current_user, body.invoice_ids or [])
    try:
        invoice_ids = [str(UUID(value)) for value in body.invoice_ids or []]
    except ValueError:
        raise HTTPException(status_code=404, detail="Facture introuvable")
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="frem")
    # Hors de la boucle asynchrone : des centaines d'écritures ne doivent pas bloquer les autres requêtes.
    plan, svc, results = await run_in_threadpool(
        _record_reminders, db, tenant_id, current_user.get("id"), invoice_ids, scope_sql, scope_binds)

    school_name = svc.school_name if svc else "Academy Guinéenne"
    deliveries: list = []
    queue_available = True
    for family in plan.to_send:
        if family.opted_out:
            continue
        # WhatsApp : envoi suivi (notification_events, nouvel essai, statut du webhook).
        whatsapp_queued = False
        if family.phone and queue_available:
            job_id = await enqueue_job(
                "send_whatsapp_notification",
                tenant_id=str(tenant_id),
                event_type="payment_reminder",
                to_phone=family.phone,
                template_key="payment_reminder",
                body_vars=[family.parent_name, family.invoice_label, family.amount_label, family.due_label, school_name],
                fallback_text=f"Rappel de paiement : {family.message}",
                student_id=family.invoices[0].student_id,
                parent_id=family.parent_id,
                _job_id=family.job_id(date.today()),
            )
            whatsapp_queued = job_id is not None
            # File injoignable : ne pas attendre le délai de connexion pour chaque famille suivante.
            queue_available = whatsapp_queued
        # Push, SMS et e-mail (et WhatsApp si la mise en file ci-dessus a échoué).
        if svc and (family.phone or family.email):
            deliveries.append({
                "to_phone": family.phone,
                "to_email": family.email,
                "onesignal_user_id": family.parent_id,
                "parent_name": family.parent_name,
                "student_name": family.student_label,
                "invoice_number": family.invoice_label,
                "amount": family.amount_label,
                "due_date": family.due_label,
                "details": family.details if len(family.invoices) > 1 else None,
                "_skip_whatsapp": whatsapp_queued,
            })

    # File persistante Arq/Redis : un redémarrage ne perd pas un lot en cours. Repli en mémoire
    # seulement si la mise en file échoue.
    for start in range(0, len(deliveries), REMINDER_BATCH_SIZE):
        batch = deliveries[start:start + REMINDER_BATCH_SIZE]
        if await enqueue_job("deliver_payment_reminders", tenant_id=str(tenant_id), deliveries=batch) is None:
            background_tasks.add_task(_deliver_reminders_background, svc, deliveries[start:])
            break

    sent, already_sent = len(plan.to_send), len(plan.families) - len(plan.to_send)
    return {
        "sent": sent,
        "queued": len(deliveries),
        "invoices": len(plan.invoices),
        "already_sent": already_sent,
        "students_without_parent": plan.students_without_parent,
        "channels": results,
        "message": f"{sent} famille(s) relancée(s), {already_sent} déjà relancée(s) aujourd'hui, "
                   f"{plan.students_without_parent} élève(s) sans parent lié",
    }


# ─── Fees endpoints ───────────────────────────────────────────────────────────

@router.get("/fees/")
def list_fees(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """List all fee types for the tenant."""
    tenant_id = _get_tenant_id(request, current_user, db)
    try:
        rows = db.execute(text("""
            SELECT id, name, description, amount, created_at FROM fees
            WHERE tenant_id = :tenant_id ORDER BY name
        """), {"tenant_id": tenant_id}).fetchall()
        items = [{"id": str(r.id), "name": r.name, "description": r.description,
                  "amount": float(r.amount or 0),
                  "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]
        return {"items": items, "total": len(items)}
    except Exception as e:
        logger.error("list_fees failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Operation failed. Please try again.")


def _ensure_unique_fee_name(db: Session, tenant_id: str, name: str, exclude_id: Optional[str] = None) -> None:
    """Deux frais du même nom (casse ignorée) rendaient le choix ambigu dans
    les factures (« Frais d'inscription » proposé deux fois)."""
    row = db.execute(text("""
        SELECT 1 FROM fees
        WHERE tenant_id = :tenant_id AND lower(trim(name)) = lower(trim(:name))
          AND (CAST(:exclude_id AS TEXT) IS NULL OR CAST(id AS TEXT) <> CAST(:exclude_id AS TEXT))
        LIMIT 1
    """), {"tenant_id": tenant_id, "name": name, "exclude_id": exclude_id}).first()
    if row:
        raise HTTPException(status_code=409, detail=f"Un frais nommé « {name.strip()} » existe déjà")


@router.post("/fees/", status_code=status.HTTP_201_CREATED)
def create_fee(
    request: Request,
    body: FeeCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Create a new fee type."""
    tenant_id = _get_tenant_id(request, current_user, db)
    _ensure_unique_fee_name(db, tenant_id, body.name)
    try:
        fee_id = db.execute(text("""
            INSERT INTO fees (id, tenant_id, name, description, amount, created_at)
            VALUES (:id, :tenant_id, :name, :description, :amount, NOW())
            RETURNING id
        """), {"id": str(_uuid.uuid4()), "tenant_id": tenant_id, "name": body.name, "description": body.description, "amount": body.amount}).scalar()

        # Audit log BEFORE commit
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="CREATE",
            resource_type="FEE",
            resource_id=str(fee_id),
            details={"name": body.name, "amount": body.amount}
        )

        db.commit()
        return {"id": str(fee_id), "name": body.name, "amount": body.amount}
    except Exception as e:
        db.rollback()
        logger.error("create_fee failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create resource. Please check your input and try again.")


@router.put("/fees/{fee_id}/")
def update_fee(
    request: Request,
    fee_id: str,
    body: FeeUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Update an existing fee."""
    tenant_id = _get_tenant_id(request, current_user, db)
    # SECURITY: Whitelist allowed column names to prevent SQL injection
    ALLOWED_FEE_FIELDS = {"name", "description", "amount"}
    try:
        updates = body.model_dump(exclude_unset=True)
        # Filter to only allowed fields (defense in depth)
        updates = {k: v for k, v in updates.items() if k in ALLOWED_FEE_FIELDS}
        if not updates:
            raise HTTPException(status_code=400, detail="No fields to update")
        if "name" in updates:
            _ensure_unique_fee_name(db, tenant_id, updates["name"], exclude_id=fee_id)
        set_clause = ", ".join([f"{k} = :{k}" for k in updates])
        updates["fee_id"] = fee_id
        updates["tenant_id"] = tenant_id
        result = db.execute(text(f"UPDATE fees SET {set_clause} WHERE id = :fee_id AND tenant_id = :tenant_id"), updates)
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Frais introuvable")

        # Audit log BEFORE commit
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="UPDATE",
            resource_type="FEE",
            resource_id=fee_id,
            details=updates
        )

        db.commit()
        return {"message": "Frais mis à jour"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("update_fee failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update resource. Please check your input and try again.")


@router.delete("/fees/{fee_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_fee(
    request: Request,
    fee_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Delete a fee."""
    tenant_id = _get_tenant_id(request, current_user, db)
    try:
        result = db.execute(text("DELETE FROM fees WHERE id = :fee_id AND tenant_id = :tenant_id"),
                            {"fee_id": fee_id, "tenant_id": tenant_id})
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Frais introuvable")

        # Audit log BEFORE commit
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="DELETE",
            resource_type="FEE",
            resource_id=fee_id,
        )

        db.commit()
        return None
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("delete_fee failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to delete resource. Please try again.")


# ─── Send Invoice by Email ───────────────────────────────────────────────────

@router.post("/send-invoice-email/", status_code=200)
def send_invoice_email(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """POST /payments/send-invoice-email/ — envoi de facture par courriel : **non disponible**.

    FIN-EMAIL-01 (2026-11-23) : la route ne faisait qu'écrire une trace d'audit et répondait
    « Facture envoyée à … » sans jamais rien envoyer, avec ``payments:read`` (parent et directeur
    compris) et un destinataire libre. Aucun envoi de courriel de facture n'est branché : la route
    répond désormais 501 (rien n'est écrit) au lieu d'annoncer un faux succès. Elle exige
    ``payments:write`` et vérifie la facture (établissement, périmètre par cycle) avant de répondre,
    pour qu'un futur envoi réel reprenne ces contrôles. Alternatives : PDF, WhatsApp, relances."""
    tenant_id = _get_tenant_id(request, current_user, db)
    invoice_id = body.get("invoiceId") or body.get("invoice_id")

    if not invoice_id:
        raise HTTPException(status_code=400, detail="invoiceId is required")
    # Périmètre par cycle (B2d) : 404 identique à une facture inexistante.
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id, detail="Invoice not found")

    invoice = db.execute(text("""
        SELECT i.id FROM invoices i
        WHERE i.id = :invoice_id AND i.tenant_id = :tenant_id
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).mappings().first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")

    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=("L'envoi de facture par e-mail n'est pas disponible. "
                "Téléchargez le PDF ou envoyez la facture par WhatsApp."),
    )


# ─── Payment Intent (Mobile Money) ───────────────────────────────────────────

@router.post("/intent/")
def create_payment_intent(
    request: Request,
    amount: Money = Query(..., gt=0, le=10_000_000),
    method: str = Query(..., description="MOBILE_MONEY, CINETPAY, PAYTECH, WAVE, ORANGE_MONEY"),
    invoice_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Create a real online payment intent, confirmed later by a signed webhook.

    The invoice is deliberately not marked as paid here.  A PENDING payment is
    persisted first so the operator's webhook can reconcile it safely.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    if not invoice_id:
        raise HTTPException(status_code=400, detail="Une facture est requise")
    # Périmètre par cycle (B2d) : avant tout appel à la passerelle ou écriture d'un paiement PENDING.
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id)

    method_upper = method.upper()
    if method_upper not in {"MOBILE_MONEY", "CINETPAY", "PAYTECH", "WAVE", "ORANGE_MONEY"}:
        raise HTTPException(
            status_code=400,
            detail="Cette méthode ne peut pas être initiée en ligne",
        )

    invoice = db.execute(text("""
        SELECT i.id, i.invoice_number, i.student_id, i.total_amount,
               i.paid_amount, i.status, COALESCE(i.currency, 'GNF') AS currency,
               s.first_name, s.last_name,
               t.name AS tenant_name, t.slug AS tenant_slug, t.settings AS tenant_settings
        FROM invoices i
        JOIN students s ON s.id = i.student_id AND s.tenant_id = i.tenant_id
        JOIN tenants t ON t.id = i.tenant_id
        WHERE i.id = :invoice_id AND i.tenant_id = :tenant_id
    """), {"invoice_id": str(invoice_id), "tenant_id": tenant_id}).mappings().first()

    if not invoice:
        raise HTTPException(status_code=404, detail="Facture introuvable")
    if str(invoice["status"]).upper().endswith("PAID"):
        raise HTTPException(status_code=400, detail="Cette facture est déjà soldée")
    if str(invoice["status"]).upper().endswith("CANCELLED"):
        raise HTTPException(status_code=400, detail="Cette facture est annulée")

    outstanding = float(to_cents(invoice["total_amount"]) - to_cents(invoice["paid_amount"]))
    if amount > outstanding:
        raise HTTPException(
            status_code=400,
            detail="Le montant dépasse le reste à payer",
        )

    raw_settings = invoice["tenant_settings"] or {}
    try:
        tenant_settings = raw_settings if isinstance(raw_settings, dict) else json.loads(raw_settings)
    except (TypeError, json.JSONDecodeError):
        logger.warning("Invalid payment settings for tenant %s", tenant_id)
        tenant_settings = {}

    gateway = get_gateway(method_upper, tenant_settings)
    if not gateway:
        raise HTTPException(
            status_code=400,
            detail="Aucune passerelle Mobile Money n'est configurée pour cet établissement",
        )

    gateway_name = gateway.provider
    backend_url = settings.BACKEND_URL or str(request.base_url).rstrip("/")
    return_url = (
        f"{settings.FRONTEND_URL}/{invoice['tenant_slug']}/admin/finances"
        f"?payment=processing&invoice_id={invoice_id}"
    )
    notify_url = f"{backend_url}/api/v1/parents/payments/webhook/{gateway.webhook_path}/"

    # Réservation durable avant l'appel opérateur, une seule initiation active
    # par facture, issue incertaine conservée (P0 Mobile Money).
    outcome = initiate_mobile_money(
        db, gateway=gateway, provider=gateway_name, tenant_id=str(tenant_id),
        user_id=current_user.get("id"), invoice_id=str(invoice_id),
        student_id=str(invoice["student_id"]), amount=amount,
        currency=str(invoice["currency"] or "GNF"),
        idempotency_key=idempotency_key_from(request),
        gateway_kwargs={
            "invoice_number": str(invoice["invoice_number"] or invoice_id),
            "student_name": f"{invoice['first_name'] or ''} {invoice['last_name'] or ''}".strip(),
            "tenant_name": str(invoice["tenant_name"] or ""),
            "return_url": return_url,
            "notify_url": notify_url,
        },
    )
    initiation = outcome.initiation
    if not outcome.replayed:
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="INITIATE_PAYMENT",
            resource_type="PAYMENT",
            resource_id=str(initiation.payment_id),
            details={
                "invoice_id": str(invoice_id),
                "method": "MOBILE_MONEY",
                "gateway": gateway_name,
                "reference": initiation.transaction_id,
                "amount": amount,
            },
        )
        db.commit()

    return {
        "status": "pending",
        "method": "MOBILE_MONEY",
        "gateway": gateway_name.upper(),
        "amount": amount,
        "transaction_reference": initiation.transaction_id,
        "payment_url": initiation.payment_url,
        "replayed": outcome.replayed,
        "message": "Paiement initié. La facture sera mise à jour après confirmation de l'opérateur.",
    }


# ─── Paiements en ligne à vérifier (#676) ────────────────────────────────────

class ReleaseInitiationRequest(BaseModel):
    reason: str = Field(..., max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_required(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Un motif d'au moins 5 caractères est requis")
        return value


@router.get("/initiations/")
def list_initiations_to_verify(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Paiements en ligne restés sans confirmation : leur facture est bloquée
    en ligne jusqu'à un règlement confirmé ou une décision de l'établissement."""
    tenant_id = _get_tenant_id(request, current_user, db)
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="fini")
    rows = db.execute(text(f"""
        SELECT pi.id, pi.invoice_id, pi.provider, pi.transaction_id, pi.amount, pi.currency, pi.created_at,
               i.invoice_number, s.first_name, s.last_name, COUNT(*) OVER () AS total,
               {verification.FLAGGED_SQL} AS collected
          FROM payment_initiations pi
          JOIN invoices i ON i.id = pi.invoice_id AND i.tenant_id = pi.tenant_id
          JOIN students s ON s.id = i.student_id AND s.tenant_id = i.tenant_id
          LEFT JOIN payments p ON p.id = pi.payment_id AND p.tenant_id = pi.tenant_id
         WHERE pi.tenant_id = :tenant_id AND pi.status IN ('RESERVED', 'INITIATED', 'UNCERTAIN')
           AND pi.created_at < :cutoff AND (p.id IS NULL OR p.status = 'PENDING'){scope_sql}
         ORDER BY pi.created_at, pi.id LIMIT 200
    """).bindparams(*scope_binds), {"tenant_id": tenant_id, "cutoff": verification_cutoff()}).mappings().all()
    return {
        "total": rows[0]["total"] if rows else 0,
        "items": [{
            "id": str(r["id"]), "invoice_id": str(r["invoice_id"]), "invoice_number": r["invoice_number"],
            "student_name": f"{r['first_name'] or ''} {r['last_name'] or ''}".strip(),
            "provider": r["provider"], "reference": r["transaction_id"], "amount": float(r["amount"]),
            "currency": r["currency"],
            # L'opérateur a encaissé, mais la facture n'a pas pu être créditée.
            "collected": bool(r["collected"]),
            # Colonne sans fuseau, en UTC.
            "created_at": f"{r['created_at'].isoformat()}Z" if hasattr(r["created_at"], "isoformat") else r["created_at"],
        } for r in rows],
    }


@router.post("/initiations/{initiation_id}/release/")
@limiter.limit("20/minute")
def release_payment_initiation(
    request: Request,
    initiation_id: UUID,
    body: ReleaseInitiationRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Débloque une facture après vérification auprès de l'opérateur (aucun débit).
    Ne crédite rien et n'annule aucun paiement."""
    tenant_id = _get_tenant_id(request, current_user, db)
    not_found = "Paiement en ligne introuvable"
    invoice_id = db.query(PaymentInitiation.invoice_id).filter(
        PaymentInitiation.id == str(initiation_id), PaymentInitiation.tenant_id == tenant_id).scalar()
    if invoice_id is None:
        raise HTTPException(status_code=404, detail=not_found)
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id, detail=not_found)

    # Dernière question à l'opérateur : on ne débloque pas une facture payée.
    already_flagged = db.execute(text(
        f"SELECT {verification.FLAGGED_SQL} FROM payment_initiations pi WHERE pi.id = :id"
    ), {"id": str(initiation_id)}).scalar()
    outcome = verification.verify_initiation(db, tenant_id=tenant_id, initiation_id=str(initiation_id))
    if outcome == verification.CONFIRMED:
        return {"id": str(initiation_id), "status": "CONFIRMED", "released": False}
    if outcome == verification.REVIEW and not already_flagged:
        # Une seule fois : ensuite l'établissement, averti, garde la décision.
        raise HTTPException(status_code=409, headers={"X-Payment-Initiation-Status": "COLLECTED"}, detail=(
            "L'opérateur a encaissé ce paiement, mais la facture n'a pas pu être créditée. "
            "Régularisez-le avant de débloquer la facture."))

    row, released = release_initiation(db, tenant_id=tenant_id, initiation_id=str(initiation_id))
    result = {"id": str(row.id), "status": row.status, "released": released}
    if released:
        log_audit(
            db, user_id=current_user.get("id"), tenant_id=tenant_id, action="RELEASE_PAYMENT_INITIATION",
            resource_type="PAYMENT", resource_id=str(row.payment_id or row.id),
            details={"invoice_id": str(row.invoice_id), "gateway": row.provider, "reference": row.transaction_id,
                     "amount": float(row.amount), "reason": body.reason},
            severity="WARNING",
        )
    db.commit()
    return result
