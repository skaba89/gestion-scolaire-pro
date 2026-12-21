"""Payment Schedules CRUD endpoints"""
import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import text
import math

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.cycle_scope import (
    require_invoice_in_scope, require_invoices_in_scope, require_schedule_in_scope, student_scope_and,
)
from app.core.parent_scope import parent_student_filter
from app.core.tenant_resolution import resolve_current_tenant_id
from app.utils.audit import log_audit
from app.utils.money import Money

logger = logging.getLogger(__name__)
router = APIRouter()


def _get_tenant_id(request: Request, current_user: dict, db: Session):
    """Return the resolved tenant_id (falls back to the X-Tenant-ID header
    for a SUPER_ADMIN), or raise 400/403/404 — see resolve_current_tenant_id."""
    return str(resolve_current_tenant_id(request, current_user, db))


# ─── Schemas ──────────────────────────────────────────────────────────────────

class PaymentScheduleCreate(BaseModel):
    # SECURITY: tenant_id removed — always derived from current_user to prevent cross-tenant injection
    invoice_id: str
    installment_number: int
    amount: Money = Field(0.0, ge=0, le=10_000_000)
    due_date: str
    status: str = "PENDING"
    notes: Optional[str] = None
    paid_date: Optional[str] = None


class PaymentScheduleUpdate(BaseModel):
    installment_number: Optional[int] = None
    amount: Optional[Money] = Field(None, ge=0, le=10_000_000)
    due_date: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    paid_date: Optional[str] = None

    @classmethod
    def validate_amounts(cls, values):
        """Ensure amount is non-negative if provided."""
        if values.get('amount') is not None and values['amount'] < 0:
            raise ValueError('amount must be non-negative')
        return values


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _row_to_dict(r) -> dict:
    """Convert a DB row to a JSON-friendly dict."""
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id) if r.tenant_id else None,
        "invoice_id": str(r.invoice_id) if r.invoice_id else None,
        "installment_number": r.installment_number,
        "amount": float(r.amount or 0),
        "due_date": r.due_date.isoformat() if r.due_date else None,
        "paid_date": r.paid_date.isoformat() if r.paid_date else None,
        "status": r.status,
        "notes": r.notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/")
def list_payment_schedules(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    student_id: Optional[str] = None,
    invoice_id: Optional[str] = None,
    ps_status: Optional[str] = Query(None, alias="status"),
    ordering: Optional[str] = Query("installment_number"),
):
    """List payment schedules with optional filters and pagination."""
    tenant_id = _get_tenant_id(request, current_user, db)
    offset = (page - 1) * page_size
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": offset}

    # Un PARENT ne voit que les échéanciers des factures de SES enfants —
    # la liste renvoyait ceux de toutes les familles (2026-10-13).
    extra_where, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                      column="i.student_id", requested_student_id=student_id)
    params.update(scope_params)
    if invoice_id:
        extra_where += " AND ps.invoice_id = :invoice_id"
        params["invoice_id"] = invoice_id
    if ps_status:
        extra_where += " AND ps.status = :ps_status"
        params["ps_status"] = ps_status
    if student_id:
        extra_where += " AND i.student_id = :student_id"
        params["student_id"] = student_id

    # Build ORDER BY safely
    allowed_order = {
        "installment_number": "ps.installment_number ASC",
        "-installment_number": "ps.installment_number DESC",
        "due_date": "ps.due_date ASC",
        "-due_date": "ps.due_date DESC",
        "amount": "ps.amount ASC",
        "-amount": "ps.amount DESC",
        "status": "ps.status ASC",
        "-status": "ps.status DESC",
        "created_at": "ps.created_at ASC",
        "-created_at": "ps.created_at DESC",
    }
    order_clause = allowed_order.get(ordering, "ps.installment_number ASC")

    # Périmètre par cycle (B2d) : l'échéancier suit l'élève de sa facture (il n'est rattaché ni à
    # une classe ni à un niveau) ; filtré avant LIMIT et avant le comptage. Une échéance dont la
    # facture est introuvable n'appartient à aucun cycle.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="fsch")
    extra_where += scope_sql

    sql = text(f"""
        SELECT ps.id, ps.tenant_id, ps.invoice_id, ps.installment_number,
               ps.amount, ps.due_date, ps.paid_date, ps.status, ps.notes,
               ps.created_at, ps.updated_at
        FROM payment_schedules ps
        LEFT JOIN invoices i ON ps.invoice_id = i.id
        WHERE ps.tenant_id = :tenant_id {extra_where}
        ORDER BY {order_clause}, ps.id
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds)
    rows = db.execute(sql, params).fetchall()

    count_sql = text(f"""
        SELECT COUNT(*) FROM payment_schedules ps
        LEFT JOIN invoices i ON ps.invoice_id = i.id
        WHERE ps.tenant_id = :tenant_id {extra_where}
    """).bindparams(*scope_binds)
    total = db.execute(count_sql, {k: v for k, v in params.items() if k not in ("limit", "offset")}).scalar() or 0

    items = [_row_to_dict(r) for r in rows]

    return {
        "items": items,
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(float(total or 0) / page_size) if total and total > 0 else 1,
    }


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_payment_schedules(
    request: Request,
    body: List[PaymentScheduleCreate],
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Create one or more payment schedules (bulk insert).

    SECURITY FIX (institutional-readiness audit, 2026-09): invoice_id was
    inserted verbatim with no check it belongs to the caller's tenant. A
    holder of payments:write in tenant A could point a schedule at another
    tenant's invoice_id — the row would still carry tenant_id=A, but any
    balance/reconciliation logic that joins schedules to their invoice
    (e.g. this router's own list_payment_schedules, which LEFT JOINs
    invoices with no tenant check on the join) would then mix tenant B's
    invoice data into tenant A's ledger.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    user_id = current_user.get("id")
    created_ids = []

    try:
        invoice_ids = {schedule.invoice_id for schedule in body}
        # Périmètre par cycle (B2d) : tout ou rien, AVANT la première insertion ; même message
        # qu'une facture inexistante.
        if invoice_ids:
            require_invoices_in_scope(
                db, tenant_id, current_user, invoice_ids,
                detail=f"Facture(s) introuvable(s) dans cet établissement : {', '.join(sorted(invoice_ids))}",
            )
        if invoice_ids:
            found = db.execute(text("""
                SELECT id FROM invoices WHERE id = ANY(:ids) AND tenant_id = :tenant_id
            """), {"ids": list(invoice_ids), "tenant_id": tenant_id}).scalars().all()
            missing = invoice_ids - {str(i) for i in found}
            if missing:
                raise HTTPException(status_code=404, detail=f"Facture(s) introuvable(s) dans cet établissement : {', '.join(missing)}")

        for schedule in body:
            # BUG FIX (institutional-readiness audit, 2026-09):
            # `:due_date::date`/`:paid_date::timestamptz` (no space before
            # the cast) are never recognized as bind parameters by
            # SQLAlchemy's text() — its regex treats a `:` immediately
            # followed by `:` as Postgres's own cast operator, not a param
            # reference. Every call to this endpoint has therefore always
            # raised a syntax error — same class of bug already found in
            # operational/parents.py and aliases.py's
            # update_homework_submission.
            # SECURITY: Always use tenant_id from current_user, never from request body
            sid = db.execute(text("""
                INSERT INTO payment_schedules
                    (tenant_id, invoice_id, installment_number, amount, due_date,
                     paid_date, status, notes, created_at, updated_at)
                VALUES
                    (:tenant_id, :invoice_id, :installment_number, :amount, :due_date ::date,
                     :paid_date ::timestamptz, :status, :notes, NOW(), NOW())
                RETURNING id
            """), {
                "tenant_id": tenant_id,
                "invoice_id": schedule.invoice_id,
                "installment_number": schedule.installment_number,
                "amount": schedule.amount,
                "due_date": schedule.due_date,
                "paid_date": schedule.paid_date,
                "status": schedule.status,
                "notes": schedule.notes,
            }).scalar()
            created_ids.append(str(sid))

        # Audit log BEFORE commit
        log_audit(
            db,
            user_id=user_id,
            tenant_id=tenant_id,
            action="CREATE",
            resource_type="PAYMENT_SCHEDULE",
            resource_id=created_ids[0] if created_ids else None,
            details={"count": len(created_ids), "ids": created_ids}
        )

        db.commit()
        return {"ids": created_ids, "count": len(created_ids)}
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error("create_payment_schedules failed: %s", e)
        raise HTTPException(status_code=500, detail="Failed to create payment schedules.")


@router.get("/{schedule_id}")
def get_payment_schedule(
    request: Request,
    schedule_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """Get a single payment schedule by ID."""
    tenant_id = _get_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2d) : 404 identique (inexistant / autre établissement / hors périmètre).
    require_schedule_in_scope(db, tenant_id, current_user, schedule_id)
    row = db.execute(text("""
        SELECT ps.id, ps.tenant_id, ps.invoice_id, ps.installment_number,
               ps.amount, ps.due_date, ps.paid_date, ps.status, ps.notes,
               ps.created_at, ps.updated_at, i.student_id
        FROM payment_schedules ps
        JOIN invoices i ON i.id = ps.invoice_id
        WHERE ps.id = :schedule_id AND ps.tenant_id = :tenant_id
    """), {"schedule_id": schedule_id, "tenant_id": tenant_id}).first()

    if not row:
        raise HTTPException(status_code=404, detail="Échéancier introuvable")

    # SECURITY FIX (institutional-readiness audit, 2026-09): fetched by id +
    # tenant_id only — a PARENT (payments:read) could pull another family's
    # installment amounts/due dates/status by guessing/enumerating a
    # schedule id. Same "un PARENT ne voit que SES enfants" rule already
    # applied on the invoices-list endpoint.
    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "ACCOUNTANT",
                          "SECRETARY", "STAFF"}
    if "PARENT" in roles and not privileged:
        is_own_child = db.execute(text(
            "SELECT 1 FROM parent_students WHERE tenant_id = :tid AND parent_id = :uid AND student_id = :sid"
        ), {"tid": tenant_id, "uid": current_user.get("id"), "sid": str(row.student_id)}).first()
        if not is_own_child:
            raise HTTPException(status_code=404, detail="Échéancier introuvable")

    return _row_to_dict(row)


@router.put("/{schedule_id}")
def update_payment_schedule(
    request: Request,
    schedule_id: str,
    body: PaymentScheduleUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Update a payment schedule by ID."""
    tenant_id = _get_tenant_id(request, current_user, db)
    user_id = current_user.get("id")
    # Périmètre par cycle (B2d) : élève de la facture de l'échéancier dans le périmètre, avant écriture.
    # (La facture d'un échéancier n'est pas modifiable ici : l'élève final est donc l'élève actuel.)
    require_schedule_in_scope(db, tenant_id, current_user, schedule_id)

    # Check existence
    existing = db.execute(text("""
        SELECT id FROM payment_schedules
        WHERE id = :schedule_id AND tenant_id = :tenant_id
    """), {"schedule_id": schedule_id, "tenant_id": tenant_id}).first()
    if not existing:
        raise HTTPException(status_code=404, detail="Échéancier introuvable")

    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Aucun champ à mettre à jour")

    set_parts = []
    params = {"schedule_id": schedule_id, "tenant_id": tenant_id}

    if "installment_number" in updates:
        set_parts.append("installment_number = :installment_number")
        params["installment_number"] = updates["installment_number"]
    if "amount" in updates:
        set_parts.append("amount = :amount")
        params["amount"] = updates["amount"]
    if "due_date" in updates:
        # BUG FIX (institutional-readiness audit, 2026-09): same
        # no-space-before-cast bind-param bug as create_payment_schedules
        # above — this UPDATE has never worked when due_date was supplied.
        set_parts.append("due_date = :due_date ::date")
        params["due_date"] = updates["due_date"]
    if "status" in updates:
        set_parts.append("status = :status")
        params["status"] = updates["status"]
    if "notes" in updates:
        set_parts.append("notes = :notes")
        params["notes"] = updates["notes"]
    if "paid_date" in updates:
        set_parts.append("paid_date = :paid_date ::timestamptz")
        params["paid_date"] = updates["paid_date"]

    set_parts.append("updated_at = NOW()")
    set_clause = ", ".join(set_parts)

    db.execute(text(f"""
        UPDATE payment_schedules SET {set_clause}
        WHERE id = :schedule_id AND tenant_id = :tenant_id
    """), params)

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=user_id,
        tenant_id=tenant_id,
        action="UPDATE",
        resource_type="PAYMENT_SCHEDULE",
        resource_id=schedule_id,
        details=updates,
    )

    db.commit()
    return {"message": "Échéancier mis à jour", "id": schedule_id}


@router.delete("/")
def delete_payment_schedules_by_filter(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
    invoice_id: Optional[str] = Query(None),
):
    """
    Delete payment schedules by filter (e.g. invoice_id).
    Used by the frontend to clear all schedules for an invoice before recreating them.
    """
    tenant_id = _get_tenant_id(request, current_user, db)
    user_id = current_user.get("id")

    if not invoice_id:
        raise HTTPException(status_code=400, detail="Le paramètre invoice_id est requis pour la suppression en masse")
    # Périmètre par cycle (B2d) : la facture visée (donc tous ses échéanciers, supprimés en bloc)
    # doit être dans le périmètre, sinon 404 sans suppression.
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id)

    params = {"tenant_id": tenant_id, "invoice_id": invoice_id}

    # Count what will be deleted
    count = db.execute(text("""
        SELECT COUNT(*) FROM payment_schedules
        WHERE tenant_id = :tenant_id AND invoice_id = :invoice_id
    """), params).scalar() or 0

    if count == 0:
        return {"deleted": 0, "message": "Aucun échéancier à supprimer"}

    db.execute(text("""
        DELETE FROM payment_schedules
        WHERE tenant_id = :tenant_id AND invoice_id = :invoice_id
    """), params)

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=user_id,
        tenant_id=tenant_id,
        action="DELETE",
        resource_type="PAYMENT_SCHEDULE",
        resource_id=invoice_id,
        details={"invoice_id": invoice_id, "count": count},
    )

    db.commit()
    return {"deleted": count, "message": f"{count} échéancier(s) supprimé(s)"}


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment_schedule(
    request: Request,
    schedule_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Delete a single payment schedule by ID."""
    tenant_id = _get_tenant_id(request, current_user, db)
    user_id = current_user.get("id")
    # Périmètre par cycle (B2d) : 404 identique à un échéancier inexistant, avant suppression.
    require_schedule_in_scope(db, tenant_id, current_user, schedule_id)

    result = db.execute(text("""
        DELETE FROM payment_schedules
        WHERE id = :schedule_id AND tenant_id = :tenant_id
    """), {"schedule_id": schedule_id, "tenant_id": tenant_id})

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Échéancier introuvable")

    # Audit log BEFORE commit
    log_audit(
        db,
        user_id=user_id,
        tenant_id=tenant_id,
        action="DELETE",
        resource_type="PAYMENT_SCHEDULE",
        resource_id=schedule_id,
    )

    db.commit()
    return None
