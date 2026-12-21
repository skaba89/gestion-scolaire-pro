"""
Alias / thin-wrapper routers for frontend routes that don't match
the existing backend prefix structure.

Each router below maps a frontend-called URL to existing backend logic
(CRUD functions, SQLAlchemy queries, etc.) so we avoid code duplication
while fixing 404s.
"""
import logging
import uuid
from typing import List, Optional, Any, Dict
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import text, bindparam
from sqlalchemy.exc import SQLAlchemyError
from uuid import UUID
from datetime import date, datetime, timedelta, timezone

logger = logging.getLogger(__name__)

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.parent_scope import parent_student_filter
from app.core.cycle_scope import (
    class_scope_and, class_scope_sql, is_cycle_restricted, is_student_scope_restricted, require_class_in_scope, require_classes_in_scope,
    require_enrollment_in_scope, require_student_in_scope, require_students_in_scope,
    require_invoice_in_scope, require_submission_in_scope, scoped_class_ids, student_account_scope_and, student_scope_and,
    student_scope_clause, student_scope_sql,
)
from app.core.teacher_scope import require_teacher_submission_class
from app.core.tenant_resolution import resolve_current_tenant_id
from app.core.tenant_refs import ensure_refs_in_tenant


# ─── 3. Enrollments at root (/enrollments/) ───────────────────────────────────

enrollments_alias_router = APIRouter()


@enrollments_alias_router.get("/")
def list_enrollments_alias(
    request: Request,
    class_id: Optional[UUID] = Query(None),
    academic_year_id: Optional[UUID] = Query(None),
    status: Optional[str] = Query(None),
    class_ids: Optional[str] = Query(None, description="Comma-separated class UUIDs (max 100)"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("enrollments:read")),
):
    """GET /enrollments/ — apply classroom and academic-year filters server-side."""
    from app.crud import academic as crud
    from app.schemas.academic import Enrollment as EnrollmentSchema
    parsed_class_ids = None
    if class_ids is not None:
        tokens = [part.strip() for part in class_ids.split(",")]
        if not tokens or len(tokens) > 100 or any(not token for token in tokens):
            raise HTTPException(status_code=422, detail="class_ids doit contenir entre 1 et 100 UUID")
        try:
            parsed_class_ids = [UUID(token) for token in tokens]
        except ValueError:
            raise HTTPException(status_code=422, detail="class_ids contient un UUID invalide")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = crud.get_enrollments(
        db,
        tenant_id=tenant_id,
        class_id=class_id,
        academic_year_id=academic_year_id,
        status=status,
        class_ids=parsed_class_ids,
        scope_class_ids=scoped_class_ids(db, tenant_id, current_user),  # périmètre par cycle (B2b)
    )
    return [EnrollmentSchema.model_validate(r).model_dump(mode="json") for r in rows]


class EnrollmentCreateAlias(BaseModel):
    student_id: UUID
    class_id: UUID
    level_id: Optional[UUID] = None
    academic_year_id: Optional[UUID] = None
    status: str = "active"
    enrolled_date: Optional[str] = None


@enrollments_alias_router.post("/", status_code=status.HTTP_201_CREATED)
def create_enrollment_alias(
    request: Request,
    obj_in: EnrollmentCreateAlias,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("enrollments:write")),
):
    """POST /enrollments/ — mirrors POST /infrastructure/enrollments/"""
    from app.crud import academic as crud
    from app.schemas.academic import EnrollmentCreate
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2b) : classe cible ET élève dans le périmètre, avant toute écriture.
    require_class_in_scope(db, tenant_id, current_user, obj_in.class_id)
    require_student_in_scope(db, tenant_id, current_user, obj_in.student_id)
    try:
        return crud.create_enrollment(
            db,
            obj_in=EnrollmentCreate(**obj_in.model_dump()),
            tenant_id=tenant_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))



@enrollments_alias_router.delete("/{enrollment_id}/", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_enrollment_alias(
    enrollment_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("enrollments:write")),
):
    """Withdraw an active enrollment without deleting school history.

    A tenant-scoped conditional UPDATE makes concurrent withdrawal attempts safe.
    Nonexistent or cross-tenant IDs are indistinguishable (404).
    """
    from sqlalchemy import update
    from app.models.enrollment import Enrollment

    tenant_id = resolve_current_tenant_id(request, current_user, db)
    require_enrollment_in_scope(db, tenant_id, current_user, enrollment_id)  # périmètre par cycle (B2b)
    result = db.execute(
        update(Enrollment)
        .where(
            Enrollment.id == enrollment_id,
            Enrollment.tenant_id == tenant_id,
            Enrollment.status == "ACTIVE",
        )
        .values(status="WITHDRAWN")
    )
    if result.rowcount != 1:
        db.rollback()
        exists = db.query(Enrollment.id).filter(
            Enrollment.id == enrollment_id,
            Enrollment.tenant_id == tenant_id,
        ).first()
        if exists:
            raise HTTPException(status_code=409, detail="Inscription déjà inactive")
        raise HTTPException(status_code=404, detail="Inscription introuvable")
    db.commit()
    return None


class EnrollmentTransferRequest(BaseModel):
    class_id: UUID


@enrollments_alias_router.post("/{enrollment_id}/transfer/")
def transfer_enrollment_alias(
    enrollment_id: UUID,
    body: EnrollmentTransferRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("enrollments:write")),
):
    """Change un élève de classe dans la même année, en une seule opération.

    L'ancienne inscription est conservée (statut TRANSFERRED) pour l'historique ;
    en cas d'erreur l'élève reste dans sa classe. Inscription ou classe d'un
    autre établissement : 404, indiscernable d'un identifiant inexistant.
    """
    from app.crud import academic as crud
    from app.utils.audit import log_audit

    tenant_id = resolve_current_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2b) : inscription d'origine ET classe cible dans le périmètre.
    require_enrollment_in_scope(db, tenant_id, current_user, enrollment_id)
    require_class_in_scope(db, tenant_id, current_user, body.class_id)
    try:
        previous, new = crud.transfer_enrollment(
            db, enrollment_id=enrollment_id, class_id=body.class_id, tenant_id=tenant_id,
        )
    except crud.EnrollmentNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=str(tenant_id),
        action="TRANSFER_ENROLLMENT", resource_type="ENROLLMENT", resource_id=str(new.id),
        details={"previous_enrollment_id": str(previous.id), "from_class_id": str(previous.class_id),
                 "to_class_id": str(new.class_id), "student_id": str(new.student_id)},
    )
    db.commit()
    return {
        "id": str(new.id), "student_id": str(new.student_id), "class_id": str(new.class_id),
        "academic_year_id": str(new.academic_year_id), "status": new.status,
        "previous_enrollment_id": str(previous.id), "previous_status": previous.status,
    }


@enrollments_alias_router.get("/counts/")
def enrollment_counts_alias(
    request: Request,
    class_ids: List[UUID] = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /enrollments/counts/ — mirrors GET /infrastructure/enrollments/counts/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2b) : on ne compte que les classes du périmètre.
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
    if scope_class_ids is not None:
        in_scope = {str(c) for c in scope_class_ids}
        class_ids = [c for c in class_ids if str(c) in in_scope]
    if not class_ids:
        return {}
    rows = db.execute(text("""
        SELECT class_id, COUNT(*) as count
        FROM enrollments
        WHERE tenant_id = :tenant_id AND class_id = ANY(:class_ids) AND LOWER(status) = 'active'
        GROUP BY class_id
    """), {"tenant_id": tenant_id, "class_ids": class_ids}).fetchall()
    return {str(r.class_id): r.count for r in rows}


# ─── 4. Invoices at root (/invoices/) ─────────────────────────────────────────

invoices_alias_router = APIRouter()


@invoices_alias_router.get("/")
def list_invoices_alias(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    student_id: Optional[str] = None,
    status: Optional[str] = Query(None),
):
    """GET /invoices/ — mirrors GET /payments/invoices/"""
    import math
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    offset = (page - 1) * page_size
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": offset}

    # Un PARENT (payments:read) ne voit que les factures de SES enfants —
    # cet alias renvoyait celles de toutes les familles (2026-10-13).
    filters, scope_params = parent_student_filter(db, tenant_id=tenant_id, user=current_user,
                                                  column="i.student_id", requested_student_id=student_id)
    params.update(scope_params)
    if student_id:
        filters += " AND i.student_id = :student_id"
        params["student_id"] = student_id
    if status:
        filters += " AND i.status = :inv_status"
        params["inv_status"] = status
    # Périmètre par cycle (B2d) : même filtre que GET /payments/invoices/, avant LIMIT et comptage.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="ainv")
    filters += scope_sql

    sql = text(f"""
        SELECT i.id, i.invoice_number, i.total_amount, i.paid_amount, i.status,
               i.due_date, i.issue_date, i.notes, i.items, i.student_id,
               i.has_payment_plan, i.installments_count, i.created_at,
               s.first_name, s.last_name, s.registration_number, s.phone
        FROM invoices i
        LEFT JOIN students s ON s.id = i.student_id
        WHERE i.tenant_id = :tenant_id {filters}
        -- id départage les égalités : pages déterministes (V2-017).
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
            "status": r.status,
            "due_date": r.due_date.isoformat() if r.due_date else None,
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


class InvoiceCreateAlias(BaseModel):
    student_id: str
    invoice_number: Optional[str] = None
    total_amount: float
    items: Optional[Any] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None
    has_payment_plan: bool = False
    installments_count: int = 1


@invoices_alias_router.post("/", status_code=status.HTTP_201_CREATED)
def create_invoice_alias(
    request: Request,
    body: InvoiceCreateAlias,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """POST /invoices/ — mirrors POST /payments/invoices/"""
    import json, secrets
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    # Périmètre par cycle (B2d) : l'élève facturé doit être dans le périmètre, avant l'insertion.
    require_student_in_scope(db, tenant_id, current_user, body.student_id)
    # FIN-IDOR-01 : l'élève facturé doit appartenir à l'établissement, pour tout compte (la clé
    # étrangère accepte un élève d'un autre établissement : la RLS ne s'applique pas à son contrôle).
    # Après le contrôle de périmètre : un compte restreint reçoit le même 404, sans oracle.
    ensure_refs_in_tenant(db, tenant_id, ("students", body.student_id))
    year = datetime.now().year
    invoice_number = body.invoice_number or f"INV-{year}-{secrets.token_hex(4).upper()}"
    new_id = str(uuid.uuid4())
    # due_date, subtotal and id are NOT NULL on invoices with no server-side
    # default — this raw INSERT previously omitted all three (subtotal and
    # id entirely; due_date only conditionally), so every single call to
    # this endpoint failed with a 500 IntegrityError. subtotal has no
    # separate taxes/discounts field in this alias schema, so it mirrors
    # total_amount, same as the equivalent ORM-backed invoice creation path.
    due_date = body.due_date or datetime.now().strftime("%Y-%m-%d")

    invoice_id = db.execute(text("""
        INSERT INTO invoices (id, tenant_id, student_id, invoice_number, subtotal, total_amount, paid_amount,
                              items, due_date, notes, has_payment_plan, installments_count,
                              status, issue_date, created_at, updated_at)
        VALUES (:id, :tenant_id, :student_id, :invoice_number, :subtotal, :total_amount, 0,
                :items, :due_date, :notes, :has_payment_plan, :installments_count,
                'PENDING', NOW(), NOW(), NOW())
        RETURNING id
    """), {
        "id": new_id, "tenant_id": tenant_id, "student_id": body.student_id,
        "invoice_number": invoice_number, "subtotal": body.total_amount, "total_amount": body.total_amount,
        "items": json.dumps(body.items) if body.items else None,
        "due_date": due_date,
        "notes": body.notes,
        "has_payment_plan": body.has_payment_plan,
        "installments_count": body.installments_count
    }).scalar()

    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="CREATE", resource_type="INVOICE",
              resource_id=str(invoice_id),
              details={"invoice_number": invoice_number, "total_amount": body.total_amount})
    db.commit()
    return {"invoice_id": str(invoice_id), "invoice_number": invoice_number}


@invoices_alias_router.put("/{invoice_id}/")
def update_invoice_alias(
    request: Request,
    invoice_id: str,
    body: InvoiceCreateAlias,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """PUT /invoices/{id}/ — mirrors PUT /payments/invoices/{id}/

    BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): this alias
    duplicated the canonical endpoint's pre-fix logic — editing
    total_amount never recalculated status against paid_amount, so a
    PARTIAL invoice whose total was reduced below paid_amount stayed
    PARTIAL forever (or the reverse). Now mirrors
    finance/payments.py's update_invoice_endpoint() exactly.
    """
    import json
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    # Périmètre par cycle (B2d) : élève actuel ET élève de destination dans le périmètre, avant écriture.
    require_invoice_in_scope(db, tenant_id, current_user, invoice_id, detail="Invoice not found")
    require_student_in_scope(db, tenant_id, current_user, body.student_id)
    existing = db.execute(text("""
        SELECT paid_amount FROM invoices WHERE id = :invoice_id AND tenant_id = :tenant_id
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Invoice not found")
    # DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09): same
    # missing student_id tenant check as the canonical
    # finance/payments.py::update_invoice_endpoint — an existing invoice
    # could be re-pointed to an arbitrary/cross-tenant student.
    student = db.execute(text(
        "SELECT id FROM students WHERE id = :sid AND tenant_id = :tenant_id"
    ), {"sid": body.student_id, "tenant_id": tenant_id}).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in this tenant")
    paid_amount = float(existing["paid_amount"] or 0)
    new_status = "PAID" if paid_amount >= float(body.total_amount) else ("PARTIAL" if paid_amount > 0 else "PENDING")

    result = db.execute(text("""
        UPDATE invoices SET
            -- FIN-PUT-01 : numéro et échéance omis = valeurs existantes (NOT NULL en base).
            student_id = :student_id, invoice_number = COALESCE(:invoice_number, invoice_number),
            total_amount = :total_amount, items = :items,
            due_date = COALESCE(:due_date, due_date),
            notes = :notes, has_payment_plan = :has_payment_plan,
            installments_count = :installments_count, status = :status, updated_at = NOW()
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
        raise HTTPException(status_code=404, detail="Invoice not found")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="UPDATE", resource_type="INVOICE", resource_id=invoice_id)
    db.commit()
    return {"message": "Invoice updated"}


@invoices_alias_router.delete("/{invoice_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice_alias(
    request: Request,
    invoice_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Use the canonical lock and history guard for both invoice URLs."""
    from app.api.v1.endpoints.finance.payments import delete_invoice_endpoint
    return delete_invoice_endpoint(
        request=request, invoice_id=invoice_id, db=db, current_user=current_user,
    )


# ─── 5. Class Sessions (/class-sessions/) ─────────────────────────────────────

class_sessions_router = APIRouter()


def _class_sessions_scope(db: Session, tenant_id: str, current_user: dict):
    """Périmètre par cycle (B2c-1) : fragment SQL « séance d'une classe du compte » et ses
    paramètres liés ; vide pour un compte non restreint."""
    if not is_student_scope_restricted(current_user):
        return "", []
    sql, binds = class_scope_sql("cs.classroom_id", scoped_class_ids(db, tenant_id, current_user), tag="cs")
    return f" AND {sql}", binds


def _read_class_sessions(db, tenant_id, scope, *, class_id, subject_id, session_date, status, active_only):
    scope_sql, binds = scope
    where = " WHERE cs.tenant_id = :tenant_id" + scope_sql
    params = {"tenant_id": tenant_id}
    for column, key, value in (
        ("cs.classroom_id", "class_id", class_id), ("cs.subject_id", "subject_id", subject_id),
        ("cs.session_date", "session_date", session_date), ("UPPER(cs.status)", "status", status),
    ):
        if value is not None:
            where += f" AND {column} = :{key}"
            params[key] = str(value) if isinstance(value, UUID) else value

    if active_only:
        # Une séance démarrée depuis le portail reste ouverte sans heure de fin.
        where += " AND (cs.end_time IS NULL OR cs.session_date + cs.end_time >= LOCALTIMESTAMP)"
        order = " ORDER BY cs.session_date ASC, cs.start_time ASC NULLS LAST, cs.id"
    else:
        order = " ORDER BY cs.session_date DESC, cs.start_time DESC NULLS LAST, cs.id"

    rows = db.execute(text("""
        SELECT cs.id, cs.tenant_id, cs.classroom_id AS class_id, cs.subject_id, cs.teacher_id,
               cs.session_date, cs.start_time, cs.end_time, cs.status, cs.created_at, cs.updated_at,
               sub.name AS subject_name, c.name AS class_name,
               u.first_name AS teacher_first_name, u.last_name AS teacher_last_name
        FROM check_in_sessions cs
        LEFT JOIN subjects sub ON sub.id = cs.subject_id AND sub.tenant_id = cs.tenant_id
        LEFT JOIN classes c ON c.id = cs.classroom_id AND c.tenant_id = cs.tenant_id
        LEFT JOIN users u ON u.id = cs.teacher_id AND u.tenant_id = cs.tenant_id
    """ + where + order).bindparams(*binds), params).mappings()
    return [
        {
            **row,
            "subject": {"name": row.subject_name} if row.subject_name else None,
            "classroom": {"name": row.class_name} if row.class_name else None,
            "teacher": {"first_name": row.teacher_first_name, "last_name": row.teacher_last_name}
            if row.teacher_first_name or row.teacher_last_name else None,
            # Les séances de pointage n'ont pas d'affectation de salle.
            "room": None, "room_id": None, "room_name": None,
        }
        for row in rows
    ]


@class_sessions_router.get("/")
def list_class_sessions(
    request: Request,
    class_id: Optional[UUID] = None,
    subject_id: Optional[UUID] = None,
    session_date: Optional[date] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """Séances dans le périmètre de vie scolaire du compte."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return _read_class_sessions(
        db, tenant_id, _class_sessions_scope(db, tenant_id, current_user),
        class_id=class_id, subject_id=subject_id, session_date=session_date,
        status=status.upper() if status is not None else None, active_only=False,
    )


@class_sessions_router.get("/active/")
def list_active_class_sessions(
    request: Request,
    class_id: Optional[UUID] = None,
    subject_id: Optional[UUID] = None,
    session_date: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """Séances ouvertes, y compris celles dont l'heure de fin reste à saisir."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return _read_class_sessions(
        db, tenant_id, _class_sessions_scope(db, tenant_id, current_user),
        class_id=class_id, subject_id=subject_id, session_date=session_date,
        status="ACTIVE", active_only=True,
    )


# ─── 6. School Events standalone (/school-events/) ────────────────────────────

school_events_router = APIRouter()


@school_events_router.get("/")
def list_school_events(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    start_after: Optional[datetime] = Query(None),
):
    """GET /school-events/ — mirrors GET /school-life/events/"""
    from app.crud import school_life as crud_sl
    try:
        return crud_sl.get_events(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)), start_after=start_after)
    except Exception:
        db.rollback()
        return []


# ─── 7. Student-Parents link (/student-parents/) ──────────────────────────────

student_parents_router = APIRouter()


@student_parents_router.get("/")
def list_student_parent_links(
    request: Request,
    parent_id: Optional[UUID] = Query(None),
    student_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:read")),
):
    """List explicitly filtered family links in the current tenant.

    Parents are always forced onto their own account, even if they supply a
    different ``parent_id``. Staff callers with ``students:read`` may filter
    by either side of the relationship. An unfiltered tenant-wide directory
    is deliberately not exposed by this alias.
    """
    from app.models.parent_student import ParentStudent
    from app.schemas.parents import ParentStudent as ParentStudentSchema

    if parent_id is None and student_id is None:
        raise HTTPException(status_code=422, detail="Provide parent_id or student_id")

    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        roles = set(current_user.get("roles") or [])
        privileged = roles & {
            "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
            "DEPARTMENT_HEAD", "SECRETARY", "STAFF", "ACCOUNTANT",
        }
        effective_parent_id = parent_id
        if "PARENT" in roles and not privileged:
            caller_id = str(current_user.get("id") or "")
            if parent_id is not None and str(parent_id) != caller_id:
                raise HTTPException(status_code=403, detail="Access denied")
            effective_parent_id = UUID(caller_id)

        query = db.query(ParentStudent).options(
            joinedload(ParentStudent.student),
            joinedload(ParentStudent.parent),
        ).filter(ParentStudent.tenant_id == tenant_id)
        if effective_parent_id is not None:
            query = query.filter(ParentStudent.parent_id == effective_parent_id)
        if student_id is not None:
            query = query.filter(ParentStudent.student_id == student_id)
        # Périmètre par cycle (B2b) : seulement les liens d'élèves du périmètre.
        scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
        if scope_class_ids is not None:
            if student_id is not None:
                require_student_in_scope(db, tenant_id, current_user, student_id)
            query = query.filter(student_scope_clause(ParentStudent.student_id, scope_class_ids, tenant_id=tenant_id))
        rows = query.order_by(ParentStudent.created_at, ParentStudent.id).all()
        return [ParentStudentSchema.model_validate(row).model_dump(mode="json") for row in rows]
    except SQLAlchemyError as exc:
        logger.error("Student-parent link lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Family links temporarily unavailable")


class StudentParentLinkRequest(BaseModel):
    parent_id: UUID
    student_id: UUID
    is_primary: bool = False
    relation_type: Optional[str] = None


@student_parents_router.post("/", status_code=status.HTTP_201_CREATED)
def create_student_parent_link(
    request: Request,
    link: StudentParentLinkRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("parents:link")),
):
    """POST /student-parents/ — mirrors POST /parents/link/"""
    from app.schemas.parents import ParentStudentCreate
    from app.crud import parents as crud_parents
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_student_in_scope(db, tenant_id, current_user, link.student_id)  # périmètre par cycle (B2b)
    try:
        obj_in = ParentStudentCreate(
            parent_id=link.parent_id,
            student_id=link.student_id,
            is_primary=link.is_primary,
            relation_type=link.relation_type,
        )
        result = crud_parents.create_parent_student_link(db, obj_in=obj_in, tenant_id=tenant_id)
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_PARENT_STUDENT_LINK", resource_type="PARENT_STUDENT",
                  resource_id=str(result.id))
        db.commit()
        db.refresh(result)
        return result
    except Exception as e:
        db.rollback()
        logger.error("Failed to create parent-student link: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@student_parents_router.delete("/")
def delete_student_parent_link(
    request: Request,
    parent_id: Optional[UUID] = Query(None),
    student_id: Optional[UUID] = Query(None),
    link_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """DELETE /student-parents/ — mirrors DELETE /parents/link/{id}/"""
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    if is_cycle_restricted(current_user):
        # Périmètre par cycle (B2b) : l'élève visé (directement ou par le lien) doit être
        # dans le périmètre ; vérifié avant toute suppression.
        if student_id is not None:
            require_student_in_scope(db, tenant_id, current_user, student_id)
        if link_id:
            from app.models.parent_student import ParentStudent
            linked = db.query(ParentStudent.student_id).filter(
                ParentStudent.id == link_id, ParentStudent.tenant_id == tenant_id,
            ).first()
            try:
                if linked is None:
                    raise HTTPException(status_code=404, detail="Link not found")
                require_student_in_scope(db, tenant_id, current_user, linked[0])
            except HTTPException:
                # Même réponse pour un lien inexistant et un lien hors périmètre (pas d'oracle).
                raise HTTPException(status_code=404, detail="Link not found")
    try:
        if link_id:
            result = db.execute(text("""
                DELETE FROM parent_students WHERE id = :lid AND tenant_id = :tid
            """), {"lid": str(link_id), "tid": tenant_id})
        elif parent_id and student_id:
            result = db.execute(text("""
                DELETE FROM parent_students
                WHERE parent_id = :pid AND student_id = :sid AND tenant_id = :tid
            """), {"pid": str(parent_id), "sid": str(student_id), "tid": tenant_id})
        elif student_id:
            result = db.execute(text("""
                DELETE FROM parent_students
                WHERE student_id = :sid AND tenant_id = :tid
            """), {"sid": str(student_id), "tid": tenant_id})
        else:
            raise HTTPException(
                status_code=400,
                detail="Provide link_id, student_id, or both parent_id and student_id",
            )

        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Link not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="DELETE_PARENT_STUDENT_LINK", resource_type="PARENT_STUDENT",
                  resource_id=(
                      str(link_id)
                      if link_id
                      else f"{parent_id}-{student_id}" if parent_id else str(student_id)
                  ))
        db.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to delete parent-student link: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to delete resource. Please try again.")


# ─── 8. Student Subjects (/student-subjects/) — individual course registration
#
# Institutional-readiness audit (2026-09), university/LMD "base structure":
# this router previously had only POST, and it inserted into a
# `student_subjects` table that never actually existed anywhere (no model,
# no migration — see 20260917_0001_add_student_subjects_table.py). Every
# call ever made to this endpoint against real PostgreSQL has always
# failed. Fixed alongside completing the CRUD (list + unassign) and two
# gaps found while doing so:
#   - No permission ever existed for this action — settings:write is a
#     platform-configuration permission, not an academic one. Switched to
#     subjects:write (TENANT_ADMIN/DIRECTOR/DEPARTMENT_HEAD), the closest
#     existing permission for curriculum/course-assignment actions. No
#     prior behavior to preserve here: the endpoint has never worked.
#   - student_id/subject_id were trusted as-is with no check that either
#     belongs to the caller's own tenant — a cross-tenant student_id or
#     subject_id would have silently inserted a cross-tenant row once the
#     table existed. Both now verified before insert.

student_subjects_router = APIRouter()


class StudentSubjectAssign(BaseModel):
    student_id: UUID
    subject_ids: List[UUID]
    class_id: Optional[UUID] = None


def _validate_student_and_subjects_in_tenant(
    db: Session, *, tenant_id: str, student_id: UUID, subject_ids: list[UUID],
) -> None:
    student_row = db.execute(text(
        "SELECT 1 FROM students WHERE id = :sid AND tenant_id = :tid"
    ), {"sid": str(student_id), "tid": tenant_id}).first()
    if not student_row:
        raise HTTPException(status_code=404, detail="Élève introuvable")

    if subject_ids:
        stmt = text(
            "SELECT id FROM subjects WHERE tenant_id = :tid AND id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))
        found = db.execute(stmt, {"tid": tenant_id, "ids": [str(s) for s in subject_ids]}).fetchall()
        found_ids = {str(r.id) for r in found}
        missing = [str(s) for s in subject_ids if str(s) not in found_ids]
        if missing:
            raise HTTPException(status_code=404, detail=f"Cours introuvable(s): {', '.join(missing)}")


# Prerequisite enforcement (module université, 2026-09): blocking, not just
# a warning — an unmet prerequisite raises 422 rather than letting the
# registration through. "Validated" mirrors the exact threshold already
# used by transcripts.py (PASS_THRESHOLD = 10/20, average of a student's
# own grades in that subject across all terms) so a course counted as
# "acquired" on the transcript is the same course that satisfies a
# prerequisite here — no second, silently-diverging definition of "passed".
_PREREQUISITE_PASS_THRESHOLD = 10.0


def _fetch_prerequisites_by_subject(
    db: Session, *, tenant_id: str, subject_ids: list[UUID],
) -> dict[str, list[dict]]:
    if not subject_ids:
        return {}
    stmt = text("""
        SELECT sp.subject_id, ps.id AS prereq_id, ps.name AS prereq_name
        FROM subject_prerequisites sp
        JOIN subjects ps ON ps.id = sp.prerequisite_subject_id
        WHERE sp.tenant_id = :tid AND sp.subject_id IN :ids
    """).bindparams(bindparam("ids", expanding=True))
    rows = db.execute(stmt, {"tid": tenant_id, "ids": [str(s) for s in subject_ids]}).mappings().all()
    result: dict[str, list[dict]] = {}
    for r in rows:
        result.setdefault(str(r["subject_id"]), []).append(
            {"id": str(r["prereq_id"]), "name": r["prereq_name"]}
        )
    return result


def _has_student_validated_subject(db: Session, *, tenant_id: str, student_id: UUID, subject_id: str) -> bool:
    rows = db.execute(text("""
        SELECT g.score, g.max_score
        FROM grades g
        JOIN assessments a ON g.assessment_id = a.id
        WHERE g.student_id = :sid AND g.tenant_id = :tid AND a.subject_id = :subid
          AND g.score IS NOT NULL
    """), {"sid": str(student_id), "tid": tenant_id, "subid": subject_id}).fetchall()
    if not rows:
        return False
    scores = [float(r.score) / float(r.max_score or 20) * 20 for r in rows]
    return (sum(scores) / len(scores)) >= _PREREQUISITE_PASS_THRESHOLD


def _check_prerequisites_or_raise(
    db: Session, *, tenant_id: str, student_id: UUID, subject_ids: list[UUID],
) -> None:
    prereqs_by_subject = _fetch_prerequisites_by_subject(db, tenant_id=tenant_id, subject_ids=subject_ids)
    if not prereqs_by_subject:
        return
    unmet: dict[str, list[str]] = {}
    for subject_id in subject_ids:
        prereqs = prereqs_by_subject.get(str(subject_id), [])
        missing = [
            p["name"] for p in prereqs
            if not _has_student_validated_subject(db, tenant_id=tenant_id, student_id=student_id, subject_id=p["id"])
        ]
        if missing:
            unmet[str(subject_id)] = missing
    if unmet:
        # api_error(), not a bare HTTPException(detail=dict(...)): the global
        # http_exception_handler (app/core/exceptions.py) only forwards a
        # dict detail's "details" key as-is — anything else in the dict is
        # silently flattened away to just its "message" string.
        from app.core.exceptions import api_error, ErrorCode
        raise api_error(
            422,
            "Prérequis non validés pour cette inscription",
            ErrorCode.VALIDATION_ERROR,
            details={"unmet_prerequisites": unmet},
        )


def _check_semester_progression_or_raise(
    db: Session, *, tenant_id: str, student_id: UUID, subject_ids: list[UUID],
) -> None:
    """Blocks registration (422) into a subject tied to a semester whose
    predecessor semester has a credit threshold the student hasn't met yet
    — see app/services/progression.py. A subject with no semester_id (the
    overwhelming majority — school-type tenants and any university tenant
    that hasn't opted into per-semester subjects) is entirely unaffected."""
    if not subject_ids:
        return
    from app.models.subject import Subject
    from app.services.education_modules import require_tenant_module
    if subject_ids and db.query(Subject.id).filter(
        Subject.tenant_id == tenant_id, Subject.id.in_(subject_ids),
        (Subject.semester_id.is_not(None) | (Subject.ects > 0)),
    ).first():
        require_tenant_module(db, tenant_id, "lmd")
    from app.services.progression import check_semester_progression_eligibility

    stmt = text(
        "SELECT id, semester_id FROM subjects WHERE tenant_id = :tid AND id IN :ids AND semester_id IS NOT NULL"
    ).bindparams(bindparam("ids", expanding=True))
    rows = db.execute(stmt, {"tid": tenant_id, "ids": [str(s) for s in subject_ids]}).mappings().all()
    if not rows:
        return

    blocked: dict[str, dict] = {}
    checked_semesters: dict[str, dict] = {}
    for row in rows:
        semester_id = str(row["semester_id"])
        if semester_id not in checked_semesters:
            checked_semesters[semester_id] = check_semester_progression_eligibility(
                db, tenant_id=tenant_id, student_id=str(student_id), target_semester_id=semester_id,
            )
        result = checked_semesters[semester_id]
        if not result["eligible"]:
            blocked[str(row["id"])] = result
    if blocked:
        from app.core.exceptions import api_error, ErrorCode
        raise api_error(
            422,
            "Progression au semestre suivant non autorisée (crédits insuffisants)",
            ErrorCode.VALIDATION_ERROR,
            details={"blocked_by_semester_progression": blocked},
        )


@student_subjects_router.get("/")
def list_student_subjects(
    request: Request,
    student_id: UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:read")),
):
    """GET /student-subjects/?student_id=... — list a student's registered courses."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_student_in_scope(db, tenant_id, current_user, student_id)  # périmètre par cycle (B2b)
    rows = db.execute(text("""
        SELECT s.id, s.name, s.code, s.ects, ss.created_at
        FROM student_subjects ss
        JOIN subjects s ON s.id = ss.subject_id
        WHERE ss.student_id = :sid AND ss.tenant_id = :tid
        ORDER BY s.name
    """), {"sid": str(student_id), "tid": tenant_id}).fetchall()
    return [
        {
            "subject_id": str(r.id), "name": r.name, "code": r.code,
            "ects": float(r.ects or 0),
            "assigned_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@student_subjects_router.post("/", status_code=status.HTTP_201_CREATED)
def assign_subjects_to_student(
    request: Request,
    body: StudentSubjectAssign,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:write")),
):
    """POST /student-subjects/ — assign subjects to a student."""
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_student_in_scope(db, tenant_id, current_user, body.student_id)  # périmètre par cycle (B2b)
    _validate_student_and_subjects_in_tenant(
        db, tenant_id=tenant_id, student_id=body.student_id, subject_ids=body.subject_ids,
    )
    _check_prerequisites_or_raise(
        db, tenant_id=tenant_id, student_id=body.student_id, subject_ids=body.subject_ids,
    )
    _check_semester_progression_or_raise(
        db, tenant_id=tenant_id, student_id=body.student_id, subject_ids=body.subject_ids,
    )
    try:
        assigned = []
        for subject_id in body.subject_ids:
            # Check if already assigned to avoid duplicates
            existing = db.execute(text("""
                SELECT 1 FROM student_subjects
                WHERE student_id = :sid AND subject_id = :subid AND tenant_id = :tid
            """), {"sid": str(body.student_id), "subid": str(subject_id), "tid": tenant_id}).first()
            if not existing:
                db.execute(text("""
                    INSERT INTO student_subjects (student_id, subject_id, tenant_id, created_at)
                    VALUES (:sid, :subid, :tid, :now)
                    ON CONFLICT DO NOTHING
                """), {
                    "sid": str(body.student_id), "subid": str(subject_id), "tid": tenant_id,
                    "now": datetime.now(timezone.utc),
                })
                assigned.append(str(subject_id))
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="ASSIGN_SUBJECTS_TO_STUDENT", resource_type="STUDENT_SUBJECT",
                  resource_id=str(body.student_id),
                  details={"subject_ids": [str(s) for s in body.subject_ids]})
        db.commit()
        return {"assigned": assigned, "total": len(assigned)}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to assign subjects to student: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@student_subjects_router.delete("/{subject_id}/", status_code=status.HTTP_204_NO_CONTENT)
def unassign_subject_from_student(
    request: Request,
    subject_id: UUID,
    student_id: UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:write")),
):
    """DELETE /student-subjects/{subject_id}/?student_id=... — drop a course."""
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_student_in_scope(db, tenant_id, current_user, student_id)  # périmètre par cycle (B2b)
    result = db.execute(text("""
        DELETE FROM student_subjects
        WHERE student_id = :sid AND subject_id = :subid AND tenant_id = :tid
    """), {"sid": str(student_id), "subid": str(subject_id), "tid": tenant_id})
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Inscription introuvable")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="UNASSIGN_SUBJECT_FROM_STUDENT", resource_type="STUDENT_SUBJECT",
              resource_id=str(student_id), details={"subject_id": str(subject_id)})
    db.commit()
    return None


# ─── 9. Push Subscriptions alias (/push-subscriptions/) ───────────────────────

push_subscriptions_router = APIRouter()


class PushSubscriptionUpsert(BaseModel):
    """Persist native push registration fields used by the actual ORM model."""
    endpoint: str
    auth: str
    p256dh: str
    platform: str = "web"


@push_subscriptions_router.post("/upsert/", status_code=status.HTTP_200_OK)
def upsert_push_subscription(
    request: Request,
    subscription_in: PushSubscriptionUpsert,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Idempotently register a push device for the authenticated tenant/user."""
    from app.models import PushSubscription
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="User must belong to a tenant")

    existing = db.query(PushSubscription).filter(
        PushSubscription.tenant_id == tenant_id,
        PushSubscription.user_id == user_id,
        PushSubscription.endpoint == subscription_in.endpoint,
    ).first()

    if existing:
        existing.auth = subscription_in.auth
        existing.p256dh = subscription_in.p256dh
        existing.platform = subscription_in.platform
        existing.is_active = True
        db.commit()
        db.refresh(existing)
        return existing

    new_sub = PushSubscription(
        endpoint=subscription_in.endpoint,
        auth=subscription_in.auth,
        p256dh=subscription_in.p256dh,
        platform=subscription_in.platform,
        user_id=user_id,
        tenant_id=tenant_id,
        is_active=True,
    )
    db.add(new_sub)
    db.commit()
    db.refresh(new_sub)
    return new_sub


@push_subscriptions_router.delete("/", status_code=status.HTTP_204_NO_CONTENT)
def delete_push_subscription(
    request: Request,
    endpoint: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Delete only this device's subscription, never all user devices."""
    from app.models import PushSubscription
    if not endpoint.strip():
        raise HTTPException(status_code=422, detail="Device endpoint is required")
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    query = db.query(PushSubscription).filter(
        PushSubscription.user_id == user_id,
        PushSubscription.tenant_id == tenant_id,
        PushSubscription.endpoint == endpoint,
    )
    query.delete()
    db.commit()
    return None


class OneSignalLinkPayload(BaseModel):
    user_id: str
    tenant_id: str
    fcm_token: Optional[str] = None


@push_subscriptions_router.post("/onesignal-link/", status_code=status.HTTP_200_OK)
async def onesignal_link_user(
    request: Request,
    payload: OneSignalLinkPayload,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    POST /push-subscriptions/onesignal-link/
    Links the authenticated user's internal user_id as the OneSignal external_user_id.
    This enables the backend to send targeted pushes via user ID using OneSignal REST API.
    Requires the tenant to have oneSignalAppId + oneSignalApiKey configured in settings.
    """
    import httpx
    from app.models import Tenant
    from sqlalchemy import text as sa_text

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"status": "skipped", "reason": "no tenant"}

    # Load tenant settings
    row = db.execute(
        sa_text("SELECT settings FROM tenants WHERE id = :tid"),
        {"tid": str(tenant_id)}
    ).mappings().first()

    if not row or not row["settings"]:
        return {"status": "skipped", "reason": "no settings"}

    settings = row["settings"]
    app_id = settings.get("oneSignalAppId", "")
    api_key = settings.get("oneSignalApiKey", "")

    if not app_id or not api_key:
        return {"status": "skipped", "reason": "onesignal not configured"}

    # OneSignal: search for device by FCM token and set external_user_id
    # We use the "Edit device" API if we have a player_id, otherwise skip gracefully.
    # The mobile SDK must call OneSignal.setExternalUserId(user_id) for full linkage.
    # This endpoint serves as the server-side fallback/confirmation.
    user_id = str(current_user.get("id"))

    try:
        # Try to find player by alias (OneSignal v5+ API)
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"https://api.onesignal.com/apps/{app_id}/users/by/external_id/{user_id}",
                headers={"Authorization": f"Key {api_key}", "Content-Type": "application/json"},
            )
            if resp.status_code == 200:
                return {"status": "already_linked", "user_id": user_id}

            # Not linked yet — create or update via alias API
            link_resp = await client.patch(
                f"https://api.onesignal.com/apps/{app_id}/users/by/external_id/{user_id}",
                headers={"Authorization": f"Key {api_key}", "Content-Type": "application/json"},
                json={"properties": {"tags": {"tenant_id": str(tenant_id)}}},
            )
            return {
                "status": "linked" if link_resp.status_code < 300 else "error",
                "user_id": user_id,
                "code": link_resp.status_code,
            }
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}


# ─── 10. User Presence (/presence/) ───────────────────────────────────────────

presence_router = APIRouter()


class PresenceUpdate(BaseModel):
    user_id: str
    # Frontend sends is_online bool; accept both shapes for compatibility
    is_online: Optional[bool] = None
    status: Optional[str] = None   # "online", "offline", "away" (legacy shape)
    is_typing: Optional[bool] = None
    last_seen_at: Optional[str] = None
    current_conversation_id: Optional[str] = None
    tenant_id: Optional[str] = None  # ignored — taken from JWT
    metadata: Optional[Dict[str, Any]] = None


@presence_router.put("/")
def update_presence(
    request: Request,
    body: PresenceUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """PUT /presence/ — update user presence status.

    Accepts two body shapes for compatibility:
    - New shape: { user_id, is_online, is_typing, last_seen_at, current_conversation_id }
    - Legacy shape: { user_id, status, metadata }
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")

    # Only allow updating own presence (or admin)
    if body.user_id != user_id:
        roles = current_user.get("roles", [])
        if "TENANT_ADMIN" not in roles and "SUPER_ADMIN" not in roles:
            raise HTTPException(status_code=403, detail="Can only update your own presence")
        # SECURITY (anti-IDOR) : un administrateur n'agit que sur un utilisateur
        # de SON tenant (tenant résolu ci-dessus). 404 identique pour un id
        # inexistant, invalide ou d'un autre tenant : aucune fuite d'existence.
        try:
            target_id = str(UUID(str(body.user_id)))
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(status_code=404, detail="User not found")
        target = db.execute(
            text("SELECT 1 FROM users WHERE id = :uid AND tenant_id = :tid"),
            {"uid": target_id, "tid": tenant_id},
        ).first()
        if target is None:
            raise HTTPException(status_code=404, detail="User not found")

    # Derive status string from is_online bool if status not provided
    if body.status:
        resolved_status = body.status
    elif body.is_online is True:
        resolved_status = "online"
    elif body.is_online is False:
        resolved_status = "offline"
    else:
        resolved_status = "online"

    try:
        # PostgreSQL : user_presence (avec RLS + policy tenant) est créée
        # exclusivement par la migration 20260717_0001 — le runtime ne fait
        # jamais de DDL (rôle applicatif sans privilège DDL, cf.
        # docs/AZURE_ONE_SHOT_MIGRATIONS.md). Le CREATE ne subsiste que pour
        # SQLite (dev/tests), dont le schéma vient de create_all() sans
        # modèle ORM pour cette table.
        if db.bind is not None and db.bind.dialect.name == "sqlite":
            db.execute(text("""
                CREATE TABLE IF NOT EXISTS user_presence (
                    user_id UUID PRIMARY KEY,
                    tenant_id UUID,
                    status VARCHAR(50) DEFAULT 'online',
                    is_typing BOOLEAN DEFAULT FALSE,
                    current_conversation_id UUID,
                    metadata JSONB,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
            """))
        import json as _json
        metadata_payload = body.metadata
        if body.is_typing is not None or body.current_conversation_id is not None:
            metadata_payload = metadata_payload or {}
            if body.is_typing is not None:
                metadata_payload["is_typing"] = body.is_typing
            if body.current_conversation_id is not None:
                metadata_payload["current_conversation_id"] = body.current_conversation_id

        metadata_json = _json.dumps(metadata_payload) if metadata_payload else None
        # La clause WHERE du DO UPDATE empêche d'écraser la présence d'un
        # utilisateur rattachée à un AUTRE tenant (défense en profondeur, même
        # quand le rôle de connexion contourne la RLS).
        result = db.execute(text("""
            INSERT INTO user_presence (user_id, tenant_id, status, is_typing, current_conversation_id, metadata, updated_at)
            VALUES (:user_id, :tenant_id, :status, :is_typing, :conv_id, CAST(:metadata AS JSONB), NOW())
            ON CONFLICT (user_id) DO UPDATE SET
                tenant_id = excluded.tenant_id,
                status = :status,
                is_typing = :is_typing,
                current_conversation_id = :conv_id,
                metadata = CAST(:metadata AS JSONB),
                updated_at = NOW()
            WHERE user_presence.tenant_id = excluded.tenant_id OR :is_self
        """), {
            # Sa PROPRE ligne peut être rattachée au tenant courant (SUPER_ADMIN
            # qui change d'établissement via X-Tenant-ID) ; celle d'un autre
            # utilisateur, jamais (tenant identique exigé).
            "is_self": body.user_id == user_id,
            "user_id": body.user_id,
            "tenant_id": tenant_id,
            "status": resolved_status,
            "is_typing": body.is_typing or False,
            "conv_id": body.current_conversation_id or None,
            "metadata": metadata_json,
        })
        if result.rowcount == 0:
            # Conflit avec une présence d'un autre tenant : rien n'a été écrit.
            db.rollback()
            raise HTTPException(status_code=404, detail="User not found")
        db.commit()
        return {"user_id": body.user_id, "status": resolved_status, "updated_at": datetime.now(timezone.utc).isoformat()}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to update presence: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update presence. Please try again.")


# ─── 13. Rooms at root (/rooms/) ─────────────────────────────────────────────

rooms_alias_router = APIRouter()


class RoomCreateAlias(BaseModel):
    name: str
    capacity: Optional[int] = None
    campus_id: Optional[UUID] = None


@rooms_alias_router.get("/", response_model=List[dict])
def list_rooms_alias(
    request: Request,
    tenant_id: Optional[str] = Query(None),
    ordering: Optional[str] = Query(None, description="Field to order by (e.g. name)"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /rooms/ — mirrors GET /infrastructure/rooms/

    SECURITY FIX (institutional-readiness audit, 2026-09): the
    client-supplied `tenant_id` query param used to WIN over the caller's
    resolved tenant (`tenant_id or resolve_current_tenant_id(...)`) — any
    authenticated user could read another tenant's rooms by passing
    ?tenant_id=<other-tenant-uuid>. The param is now ignored; only
    resolve_current_tenant_id() (which already handles the legitimate
    SUPER_ADMIN cross-tenant case via X-Tenant-ID) decides the tenant.
    """
    from app.crud import academic as crud
    tid = str(resolve_current_tenant_id(request, current_user, db))
    if not tid:
        return []
    results = crud.get_rooms(db, tenant_id=tid)
    rooms_list = [{k: str(v) if isinstance(v, UUID) else v for k, v in r.__dict__.items() if not k.startswith('_')} for r in results]
    if ordering:
        # SECURITY: Whitelist allowed ordering fields to prevent injection
        ALLOWED_ROOM_ORDER_FIELDS = {"name", "capacity", "created_at", "type", "campus_id"}
        reverse = ordering.startswith('-')
        field = ordering.lstrip('-')
        if field not in ALLOWED_ROOM_ORDER_FIELDS:
            field = "name"  # Default to safe ordering
        rooms_list.sort(key=lambda x: x.get(field, ''), reverse=reverse)
    return rooms_list


@rooms_alias_router.post("/", status_code=status.HTTP_201_CREATED)
def create_room_alias(
    request: Request,
    obj_in: RoomCreateAlias,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("rooms:write")),
):
    """POST /rooms/ — mirrors POST /infrastructure/rooms/"""
    from app.crud import academic as crud
    from app.schemas.academic import RoomCreate
    return crud.create_room(db, obj_in=RoomCreate(**obj_in.model_dump()), tenant_id=str(resolve_current_tenant_id(request, current_user, db)))


@rooms_alias_router.delete("/{room_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_room_alias(
    room_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("rooms:write")),
):
    """DELETE /rooms/{id}/ — same safety rules as /infrastructure/rooms/{id}/."""
    from app.api.v1.endpoints.operational.infrastructure import delete_room
    return delete_room(room_id=room_id, request=request, db=db, current_user=current_user)


@rooms_alias_router.get("/count/")
def count_rooms_alias(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /rooms/count/ — mirrors GET /infrastructure/rooms/count/"""
    from sqlalchemy import text
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return 0
    return db.execute(text("SELECT COUNT(*) FROM rooms WHERE tenant_id = :tid"), {"tid": tenant_id}).scalar() or 0


# ─── 14. Classrooms at root (/classrooms/) ─────────────────────────────────────

classrooms_alias_router = APIRouter()


class ClassroomCreateAlias(BaseModel):
    name: str
    capacity: Optional[int] = None
    level_id: Optional[UUID] = None
    campus_id: Optional[UUID] = None
    department_ids: Optional[List[UUID]] = None


@classrooms_alias_router.get("/", response_model=List[dict])
def list_classrooms_alias(
    request: Request,
    level_id: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /classrooms/ — mirrors GET /infrastructure/classrooms/ with optional filters."""
    from app.crud import academic as crud
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    results = crud.get_classrooms(
        db, tenant_id=tenant_id, scope_class_ids=scoped_class_ids(db, tenant_id, current_user),  # périmètre par cycle (B2b)
    )
    classrooms = [{k: str(v) if isinstance(v, UUID) else v for k, v in r.__dict__.items() if not k.startswith('_')} for r in results]

    # Filter by level_id if provided
    if level_id:
        classrooms = [c for c in classrooms if str(c.get('level_id')) == str(level_id)]

    # Filter by department_id if provided
    if department_id:
        # Classrooms linked to departments via classroom_departments table
        dept_class_ids = db.execute(text("""
            SELECT class_id FROM classroom_departments WHERE department_id = :dept_id AND tenant_id = :tid
        """), {"dept_id": department_id, "tid": tenant_id}).fetchall()
        allowed_ids = {str(r[0]) for r in dept_class_ids}
        classrooms = [c for c in classrooms if str(c.get('id')) in allowed_ids]

    return classrooms


@classrooms_alias_router.post("/", status_code=status.HTTP_201_CREATED)
def create_classroom_alias(
    request: Request,
    obj_in: ClassroomCreateAlias,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("classrooms:write")),
):
    """POST /classrooms/ — mirrors POST /infrastructure/classrooms/"""
    from app.crud import academic as crud
    from app.schemas.academic import ClassroomCreate
    data = obj_in.model_dump()
    # 2026-11-11 (CRAWL-W) : le ValueError de contrôle (niveau, campus… d'un
    # autre établissement) n'était pas converti ici → 500. Même réponse que
    # POST /infrastructure/classrooms/.
    try:
        return crud.create_classroom(db, obj_in=ClassroomCreate(**data), tenant_id=str(resolve_current_tenant_id(request, current_user, db)))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ─── 15. Schedule Slots at root (/schedule-slots/) ─────────────────────────────

schedule_slots_alias_router = APIRouter()


@schedule_slots_alias_router.get("/", response_model=List[dict])
def list_schedule_slots_alias(
    request: Request,
    class_id: Optional[str] = Query(None),
    tenant_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /schedule-slots/ — mirrors GET /schedule/

    SECURITY FIX (institutional-readiness audit, 2026-09): same
    client-supplied-tenant_id-wins bug as list_rooms_alias above — any
    authenticated user could read another tenant's classroom schedule
    (teacher names, room names, times) via ?tenant_id=<other-tenant-uuid>.
    The param is now ignored.
    """
    from sqlalchemy import text as sql_text
    tid = str(resolve_current_tenant_id(request, current_user, db))
    if not tid:
        return []

    where_clauses = ["s.tenant_id = :tenant_id"]
    params = {"tenant_id": tid}

    if class_id and class_id != "none":
        # Périmètre par cycle : même règle que GET /schedule/.
        require_class_in_scope(db, tid, current_user, class_id)
        where_clauses.append("s.class_id = :class_id")
        params["class_id"] = class_id
    scope_sql, scope_binds = class_scope_and(db, tid, current_user, "s.class_id", tag="sls")

    where_sql = " AND ".join(where_clauses) + scope_sql
    sql = sql_text(f"""
        SELECT
            s.*,
            sub.name as subject_name,
            r.name as room_name,
            u.first_name as teacher_first_name,
            u.last_name as teacher_last_name
        FROM schedule s
        LEFT JOIN subjects sub ON sub.id = s.subject_id
        LEFT JOIN rooms r ON r.id = s.room_id
        LEFT JOIN users u ON u.id = s.teacher_id
        WHERE {where_sql}
        ORDER BY s.day_of_week, s.start_time
    """).bindparams(*scope_binds)

    try:
        rows = db.execute(sql, params).fetchall()
        return [
            {
                **dict(r._mapping),
                "subject": {"name": r.subject_name} if r.subject_name else None,
                "room": {"name": r.room_name} if r.room_name else None,
                "teacher": {"first_name": r.teacher_first_name, "last_name": r.teacher_last_name} if r.teacher_first_name else None,
                "start_time": r.start_time.strftime("%H:%M") if r.start_time else None,
                "end_time": r.end_time.strftime("%H:%M") if r.end_time else None,
            }
            for r in rows
        ]
    except Exception:
        return []


# ─── 12. Parents list (/parents/ GET root) ───────────────────────────────────
# =============================================================================
# Achievement Definitions  /achievement-definitions/
# =============================================================================

achievement_router = APIRouter()

class AchievementDefCreate(BaseModel):
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    category: str = "general"
    points_value: int = 10
    trigger_type: str = "manual"
    trigger_threshold: int = 1
    is_active: bool = True


@achievement_router.get("/")
def list_achievement_definitions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text("""
        SELECT id, tenant_id, name, description, icon, category, points_value,
               trigger_type, trigger_threshold, is_active, created_at
        FROM achievement_definitions
        WHERE tenant_id = :tid ORDER BY created_at DESC
    """), {"tid": tenant_id}).mappings().all()
    return [dict(r) for r in rows]


@achievement_router.post("/", status_code=201)
def create_achievement_definition(
    request: Request,
    body: AchievementDefCreate,
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): no permission
    # check at all previously — any authenticated user, including STUDENT/
    # PARENT/ALUMNI, could create a tenant-wide achievement definition with
    # an arbitrary points_value. school_life:write matches the sibling
    # gamification_router.rules CRUD in this same file.
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    row = db.execute(text("""
        INSERT INTO achievement_definitions
            (tenant_id, name, description, icon, category, points_value, trigger_type, trigger_threshold, is_active)
        VALUES (:tid, :name, :desc, :icon, :cat, :pts, :ttype, :thresh, :active)
        RETURNING id, name, description, icon, category, points_value, trigger_type, trigger_threshold, is_active, created_at
    """), {
        "tid": tenant_id, "name": body.name, "desc": body.description,
        "icon": body.icon, "cat": body.category, "pts": body.points_value,
        "ttype": body.trigger_type, "thresh": body.trigger_threshold,
        "active": body.is_active,
    }).mappings().first()
    db.commit()
    return dict(row)


@achievement_router.patch("/{achievement_id}/")
def update_achievement_definition(
    request: Request,
    achievement_id: str,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    allowed = {"name", "description", "icon", "category", "points_value", "trigger_type", "trigger_threshold", "is_active"}
    updates = {k: v for k, v in body.items() if k in allowed}
    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields")
    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    updates["id"] = achievement_id
    updates["tid"] = tenant_id
    row = db.execute(text(f"""
        UPDATE achievement_definitions SET {set_clause}
        WHERE id = :id AND tenant_id = :tid
        RETURNING id, name, is_active
    """), updates).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    db.commit()
    return dict(row)


@achievement_router.delete("/{achievement_id}/", status_code=204)
def delete_achievement_definition(
    request: Request,
    achievement_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.execute(text("DELETE FROM achievement_definitions WHERE id = :id AND tenant_id = :tid"),
               {"id": achievement_id, "tid": tenant_id})
    db.commit()


# =============================================================================
# Student Achievements  /student-achievements/
# =============================================================================

student_achievement_router = APIRouter()


@student_achievement_router.get("/")
def list_student_achievements(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    student_id: Optional[str] = Query(None),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    scope_sql, scope_binds = student_account_scope_and(db, tenant_id, current_user, "sa.student_id", tag="sca")
    extra = ""
    params: dict = {"tid": tenant_id}
    if student_id:
        extra = " AND sa.student_id = :sid"
        params["sid"] = student_id
    rows = db.execute(text(f"""
        SELECT sa.id, sa.student_id, sa.achievement_id, sa.earned_at,
               ad.name as achievement_name, ad.icon, ad.points_value
        FROM student_achievements sa
        JOIN achievement_definitions ad ON ad.id = sa.achievement_id
        WHERE sa.tenant_id = :tid {extra}{scope_sql}
        ORDER BY sa.earned_at DESC LIMIT 500
    """).bindparams(*scope_binds), params).mappings().all()
    return [dict(r) for r in rows]


@student_achievement_router.post("/", status_code=201)
def award_student_achievement(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): no permission
    # check at all previously — any authenticated user, including STUDENT/
    # PARENT, could award an arbitrary achievement_id to any student_id in
    # the tenant. This is a direct manual award (unlike the automatic,
    # self-triggerable /gamification/process-event/ below), so it always
    # requires school_life:write — no self-service exception.
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    try:
        row = db.execute(text("""
            INSERT INTO student_achievements (tenant_id, student_id, achievement_id, awarded_by)
            VALUES (:tid, :sid, :aid, :awarded_by)
            ON CONFLICT (student_id, achievement_id) DO NOTHING
            RETURNING id, student_id, achievement_id, earned_at
        """), {
            "tid": tenant_id,
            "sid": body.get("student_id"),
            "aid": body.get("achievement_id"),
            "awarded_by": str(user_id) if user_id else None,
        }).mappings().first()
        db.commit()
        return dict(row) if row else {"status": "already_awarded"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# =============================================================================
# Gamification process-event  /gamification/process-event/
# =============================================================================

gamification_router = APIRouter()


def _can_trigger_event_for_student(db: Session, *, current_user: dict, student_id: str, tenant_id: str) -> bool:
    """Whether current_user may trigger a gamification event for student_id.

    A privileged role (TEACHER/DIRECTOR/TENANT_ADMIN, all holding
    school_life:write) triggers this after grading/marking attendance for
    any student. A STUDENT triggers it for themselves right after
    submitting their own homework (onHomeworkSubmitted, gamification-
    triggers.ts) — no other self-service case exists, so that is the only
    exception granted.
    """
    from app.core.security import user_has_permission
    from app.models.student import Student

    if user_has_permission(current_user, "school_life:write"):
        return True
    student = db.query(Student).filter(
        Student.id == student_id, Student.tenant_id == tenant_id,
    ).first()
    return bool(student and student.user_id and str(student.user_id) == str(current_user.get("id")))


@gamification_router.post("/process-event/")
def process_gamification_event(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): no permission
    # or ownership check at all previously — any authenticated user could
    # POST an arbitrary event_type/student_id pair to farm gamification
    # points/badges for any student. See
    # _can_trigger_event_for_student() for the exact rule.
    current_user: dict = Depends(get_current_user),
):
    """Process a gamification event and award matching achievements."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    event_type = body.get("event_type", "")
    student_id = body.get("student_id")

    if not student_id or not event_type:
        raise HTTPException(status_code=400, detail="student_id and event_type required")
    if not _can_trigger_event_for_student(db, current_user=current_user, student_id=student_id, tenant_id=tenant_id):
        raise HTTPException(status_code=403, detail="Vous ne pouvez pas déclencher cet événement pour cet élève")

    # Find matching achievement definitions for this event type
    rows = db.execute(text("""
        SELECT id, name, points_value FROM achievement_definitions
        WHERE tenant_id = :tid AND is_active = TRUE AND trigger_type = :etype
    """), {"tid": tenant_id, "etype": event_type}).mappings().all()

    awarded = []
    for ach in rows:
        try:
            result = db.execute(text("""
                INSERT INTO student_achievements (tenant_id, student_id, achievement_id)
                VALUES (:tid, :sid, :aid)
                ON CONFLICT (student_id, achievement_id) DO NOTHING
                RETURNING id
            """), {"tid": tenant_id, "sid": student_id, "aid": str(ach["id"])}).mappings().first()
            if result:
                awarded.append({"achievement_id": str(ach["id"]), "name": ach["name"]})
        except Exception:
            pass

    db.commit()
    return {"event_type": event_type, "student_id": student_id, "achievements_awarded": awarded}


@gamification_router.get("/rules/")
def list_gamification_rules(
    request: Request,
    is_active: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /gamification/rules/ — list tenant's gamification rules."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["tenant_id = :tid"]
    params: dict = {"tid": tenant_id}
    if is_active in ("true", "1"):
        where.append("is_active = TRUE")
    try:
        rows = db.execute(text(f"""
            SELECT id, tenant_id, name, description, event_type, conditions,
                   reward_type, reward_value, reward_badge_id, is_active, priority,
                   created_at, updated_at
            FROM gamification_rules
            WHERE {' AND '.join(where)}
            ORDER BY priority ASC, created_at DESC
            LIMIT 200
        """), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


@gamification_router.post("/rules/", status_code=201)
def create_gamification_rule(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """POST /gamification/rules/ — create a new rule."""
    import uuid as _uuid, json as _json
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        new_id = str(_uuid.uuid4())
        conditions = body.get("conditions", {})
        if isinstance(conditions, (dict, list)):
            conditions = _json.dumps(conditions)
        db.execute(text("""
            INSERT INTO gamification_rules
            (id, tenant_id, name, description, event_type, conditions,
             reward_type, reward_value, reward_badge_id, is_active, priority, created_at, updated_at)
            VALUES (:id, :tid, :name, :desc, :etype, CAST(:cond AS JSONB),
                    :rtype, :rvalue, :rbadge, :active, :prio, NOW(), NOW())
        """), {
            "id": new_id, "tid": tenant_id,
            "name": body.get("name", ""),
            "desc": body.get("description"),
            "etype": body.get("event_type", ""),
            "cond": conditions,
            "rtype": body.get("reward_type", "POINTS"),
            "rvalue": body.get("reward_value"),
            "rbadge": body.get("reward_badge_id"),
            "active": body.get("is_active", True),
            "prio": body.get("priority", 0),
        })
        db.commit()
        return {"id": new_id, **body, "tenant_id": tenant_id}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@gamification_router.patch("/rules/{rule_id}/")
def update_gamification_rule(
    request: Request,
    rule_id: str,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """PATCH /gamification/rules/{id}/ — update a rule."""
    import json as _json
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    allowed = {"name", "description", "event_type", "conditions",
               "reward_type", "reward_value", "reward_badge_id", "is_active", "priority"}
    sets, params = [], {"id": rule_id, "tid": tenant_id}
    for k, v in body.items():
        if k not in allowed:
            continue
        if k == "conditions" and isinstance(v, (dict, list)):
            v = _json.dumps(v)
            sets.append(f"{k} = CAST(:{k} AS JSONB)")
        else:
            sets.append(f"{k} = :{k}")
        params[k] = v
    if not sets:
        raise HTTPException(status_code=400, detail="No updatable fields provided")
    sets.append("updated_at = NOW()")
    try:
        db.execute(text(f"""
            UPDATE gamification_rules SET {', '.join(sets)}
            WHERE id = :id AND tenant_id = :tid
        """), params)
        db.commit()
        return {"id": rule_id, **body}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@gamification_router.delete("/rules/{rule_id}/", status_code=204)
def delete_gamification_rule(
    request: Request,
    rule_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """DELETE /gamification/rules/{id}/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.execute(text("DELETE FROM gamification_rules WHERE id = :id AND tenant_id = :tid"),
               {"id": rule_id, "tid": tenant_id})
    db.commit()


@gamification_router.get("/event-logs/")
def list_gamification_event_logs(
    request: Request,
    limit: int = Query(100, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /gamification/event-logs/ — list recent gamification events."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    scope_sql, scope_binds = student_account_scope_and(db, tenant_id, current_user, "student_id", tag="sge")
    try:
        rows = db.execute(text(f"""
            SELECT id, tenant_id, event_type, event_id, student_id,
                   rules_applied, created_at
            FROM gamification_event_logs
            WHERE tenant_id = :tid{scope_sql}
            ORDER BY created_at DESC
            LIMIT :limit
        """).bindparams(*scope_binds), {"tid": tenant_id, "limit": limit}).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


# ─── Homework Submissions at root (/homework-submissions/) ───────────────────

homework_submissions_router = APIRouter()


@homework_submissions_router.get("/")
def list_homework_submissions(
    request: Request,
    homework_id: Optional[str] = None,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """GET /homework-submissions?homework_id=X"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["hs.tenant_id = :tenant_id"]
    params: dict = {"tenant_id": tenant_id}
    scope_binds = []
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : les rendus des seuls élèves du périmètre, avant LIMIT.
        scope_sql, scope_binds = student_scope_sql(
            "hs.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="hws",
        )
        where.append(scope_sql)

    # HOMEWORK-SUBMISSIONS-LEAK-01 : homework:read est détenu par STUDENT et
    # PARENT ; sans ce filtre, un élève lisait le contenu, la note et
    # l'appréciation des remises de tout l'établissement. Même règle que les
    # notes : élève = ses remises, parent = celles de ses enfants.
    from app.api.v1.endpoints.academic.grades import _allowed_student_ids_for_caller
    allowed_ids = _allowed_student_ids_for_caller(db, current_user=current_user, tenant_id=tenant_id)
    if allowed_ids is not None:
        if not allowed_ids or (student_id is not None and str(student_id) not in allowed_ids):
            return []
        placeholders = []
        for index, allowed_id in enumerate(sorted(allowed_ids)):
            key = f"allowed_sid_{index}"
            params[key] = allowed_id
            placeholders.append(f":{key}")
        where.append(f"hs.student_id IN ({', '.join(placeholders)})")

    if homework_id:
        where.append("hs.homework_id = :homework_id")
        params["homework_id"] = homework_id
    if student_id:
        where.append("hs.student_id = :student_id")
        params["student_id"] = student_id

    rows = db.execute(text(f"""
        SELECT hs.id, hs.homework_id, hs.student_id, hs.content,
               hs.grade, hs.feedback, hs.graded_at, hs.graded_by,
               hs.submitted_at,
               st.first_name, st.last_name
        FROM homework_submissions hs
        LEFT JOIN students st ON st.id = hs.student_id AND st.tenant_id = hs.tenant_id
        WHERE {' AND '.join(where)}
        ORDER BY hs.submitted_at DESC
        LIMIT 200
    """).bindparams(*scope_binds), params).mappings().all()

    return [
        {
            **{k: v for k, v in dict(r).items() if k not in ("first_name", "last_name")},
            "student": {
                "id": str(r["student_id"]),
                "first_name": r["first_name"],
                "last_name": r["last_name"],
            } if r["student_id"] else None,
        }
        for r in rows
    ]


@homework_submissions_router.put("/{submission_id}")
def update_homework_submission(
    request: Request,
    submission_id: str,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """PUT /homework-submissions/{id} — grade a submission.

    BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): two gaps.
    (a) graded_by came from the request body, falling back to the caller
    only if absent — any holder of homework:write could attribute a grade
    to an arbitrary user id instead of themselves, breaking the "who
    actually graded this" audit trail. (b) grade (NUMERIC(5,2), no CHECK
    constraint) was inserted with no bound at all; homework_submissions
    has no max_score column to validate against (unlike Grade), so this
    uses the same 0-20 scale already the default for assessments
    (school_life.py's AssessmentBase.max_score = 20.0).
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_submission_in_scope(db, tenant_id, current_user, submission_id)
    require_teacher_submission_class(db, tenant_id, current_user, submission_id)

    grade = body.get("grade")
    if grade is not None and not (0 <= float(grade) <= 20):
        raise HTTPException(status_code=422, detail="La note doit être comprise entre 0 et 20")

    # BUG FIX (institutional-readiness audit, 2026-09): `:graded_at::timestamptz`
    # (no space before the cast) is never recognized as a bind parameter by
    # SQLAlchemy's text() — its regex treats a `:` immediately followed by
    # `:` as Postgres's own cast operator, not a param reference. The
    # literal string ":graded_at::timestamptz" was sent to Postgres
    # verbatim, so every call with a truthy body["graded_at"] (or even
    # None, since psycopg still chokes on the stray `:`) raised a syntax
    # error — this endpoint has never actually worked. Same class of bug
    # already found in operational/parents.py's create_parent_appointment_slot.
    row = db.execute(text("""
        UPDATE homework_submissions
        SET grade = :grade,
            feedback = :feedback,
            graded_by = :graded_by,
            graded_at = COALESCE(:graded_at ::timestamptz, NOW())
        WHERE id = :id AND tenant_id = :tenant_id
        RETURNING id, homework_id, student_id, grade, feedback, graded_at
    """), {
        "id": submission_id,
        "tenant_id": tenant_id,
        "grade": grade,
        "feedback": body.get("feedback"),
        "graded_by": current_user.get("id"),
        "graded_at": body.get("graded_at"),
    }).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")

    db.commit()
    return dict(row)


# ─── Grade History at root (/grade-history) ───────────────────────────────────

grade_history_router = APIRouter()


@grade_history_router.get("/")
def list_grade_history_alias(
    request: Request,
    grade_id: Optional[str] = None,
    student_id: Optional[str] = None,
    ordering: str = "-created_at",
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("grades:read")),
):
    """GET /grade-history?grade_id=X — délègue à GET /grades/history/.

    GRADE-HISTORY-LEAK-01 : l'alias ne filtrait que par établissement ; un
    élève, un parent ou un ancien élève (grades:read) lisait les 200 dernières
    modifications de notes de tout l'établissement. La route canonique applique
    le périmètre élève/parent."""
    from app.api.v1.endpoints.academic.grades import list_grade_history
    return list_grade_history(
        request=request, grade_id=grade_id, student_id=student_id, ordering=ordering,
        db=db, current_user=current_user,
    )


# ─── Shared Notes (/shared-notes/, /shared-note-likes/, /shared-note-comments/) ─

shared_notes_router = APIRouter()


@shared_notes_router.get("/")
def list_shared_notes(
    request: Request,
    ordering: str = "-is_pinned,-created_at",
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /shared-notes/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text("""
        SELECT sn.id, sn.title, sn.content, sn.is_pinned, sn.visibility,
               sn.view_count, sn.tags, sn.created_at, sn.updated_at,
               sn.classroom_id, sn.subject_id,
               u.id as author_id, u.first_name, u.last_name
        FROM shared_notes sn
        LEFT JOIN users u ON u.id = sn.author_id
        WHERE sn.tenant_id = :tenant_id
        ORDER BY sn.is_pinned DESC, sn.created_at DESC
        LIMIT :limit
    """), {"tenant_id": tenant_id, "limit": limit}).mappings().all()

    return [
        {
            **{k: v for k, v in dict(r).items() if k not in ("first_name", "last_name", "author_id")},
            "author": {
                "id": str(r["author_id"]),
                "first_name": r["first_name"],
                "last_name": r["last_name"],
            } if r["author_id"] else None,
        }
        for r in rows
    ]


@shared_notes_router.post("/", status_code=201)
def create_shared_note(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /shared-notes/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    tags = body.get("tags", [])

    row = db.execute(text("""
        INSERT INTO shared_notes (tenant_id, author_id, title, content, visibility, tags, classroom_id, subject_id)
        VALUES (:tenant_id, :author_id, :title, :content, :visibility, :tags, :classroom_id, :subject_id)
        RETURNING id, title, content, is_pinned, visibility, view_count, tags, created_at, updated_at
    """), {
        "tenant_id": tenant_id,
        "author_id": user_id,
        "title": body.get("title", ""),
        "content": body.get("content", ""),
        "visibility": body.get("visibility", "class"),
        "tags": tags if isinstance(tags, list) else [],
        "classroom_id": body.get("classroom_id"),
        "subject_id": body.get("subject_id"),
    }).mappings().first()
    db.commit()
    return dict(row)


@shared_notes_router.delete("/{note_id}", status_code=204)
def delete_shared_note(
    request: Request,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """DELETE /shared-notes/{id}

    SECURITY FIX (institutional-readiness audit, 2026-09): this had no
    author check and no permission gate at all — any authenticated tenant
    user (STUDENT included) could delete any other user's shared note by
    id, unlike create_shared_note() which correctly stamps author_id.
    Restricted to the note's own author or a school_life:write holder
    (teacher/admin moderation).
    """
    from app.core.security import user_has_permission

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not user_has_permission(current_user, "school_life:write"):
        note = db.execute(text("SELECT author_id FROM shared_notes WHERE id = :id AND tenant_id = :tid"),
                           {"id": note_id, "tid": tenant_id}).mappings().first()
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        if str(note["author_id"]) != str(current_user.get("id")):
            raise HTTPException(status_code=403, detail="Vous ne pouvez pas supprimer la note d'un autre utilisateur")
    db.execute(text("DELETE FROM shared_notes WHERE id = :id AND tenant_id = :tid"),
               {"id": note_id, "tid": tenant_id})
    db.commit()


shared_note_likes_router = APIRouter()


@shared_note_likes_router.get("/")
def list_note_likes(
    request: Request,
    note_id__in: Optional[str] = None,
    user_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /shared-note-likes/

    SECURITY FIX (institutional-readiness audit, 2026-09): shared_note_likes
    has no tenant_id column of its own — this endpoint never joined to
    shared_notes to scope by tenant, unlike shared_notes_router just above
    it. Any authenticated user in any tenant could read likes for a
    note_id belonging to a different school.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["n.tenant_id = :tenant_id"]
    params: dict = {"tenant_id": tenant_id}

    if note_id__in:
        ids = [i.strip() for i in note_id__in.split(",") if i.strip()]
        if ids:
            where.append("l.note_id = ANY(:ids)")
            params["ids"] = ids
    if user_id:
        where.append("l.user_id = :user_id")
        params["user_id"] = user_id

    sql = """
        SELECT l.id, l.note_id, l.user_id, l.created_at
        FROM shared_note_likes l
        JOIN shared_notes n ON n.id = l.note_id
        WHERE """ + " AND ".join(where) + " LIMIT 1000"

    rows = db.execute(text(sql), params).mappings().all()
    return [dict(r) for r in rows]


@shared_note_likes_router.post("/", status_code=201)
def like_note(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /shared-note-likes/

    SECURITY FIX (institutional-readiness audit, 2026-09): note_id was
    never checked against the caller's tenant — any authenticated user
    could like a note belonging to a different school.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    note_id = body.get("note_id")
    note = db.execute(text("SELECT id FROM shared_notes WHERE id = :id AND tenant_id = :tid"),
                       {"id": note_id, "tid": tenant_id}).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    try:
        db.execute(text("""
            INSERT INTO shared_note_likes (note_id, user_id)
            VALUES (:note_id, :user_id)
            ON CONFLICT (note_id, user_id) DO NOTHING
        """), {"note_id": note_id, "user_id": user_id})
        db.commit()
        return {"liked": True}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@shared_note_likes_router.delete("/")
def unlike_note(
    request: Request,
    note_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """DELETE /shared-note-likes/?note_id=X

    SECURITY FIX (institutional-readiness audit, 2026-09): note_id was
    never checked against the caller's tenant.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    note = db.execute(text("SELECT id FROM shared_notes WHERE id = :id AND tenant_id = :tid"),
                       {"id": note_id, "tid": tenant_id}).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    db.execute(text("DELETE FROM shared_note_likes WHERE note_id = :nid AND user_id = :uid"),
               {"nid": note_id, "uid": user_id})
    db.commit()
    return {"liked": False}


shared_note_comments_router = APIRouter()


@shared_note_comments_router.get("/")
def list_note_comments(
    request: Request,
    note_id: Optional[str] = None,
    note_id__in: Optional[str] = None,
    ordering: str = "created_at",
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /shared-note-comments/

    SECURITY FIX (institutional-readiness audit, 2026-09): shared_note_comments
    has no tenant_id column of its own — this endpoint never joined to
    shared_notes to scope by tenant. Any authenticated user in any tenant
    could read comments on a note belonging to a different school.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["n.tenant_id = :tenant_id"]
    params: dict = {"tenant_id": tenant_id}

    if note_id:
        where.append("snc.note_id = :note_id")
        params["note_id"] = note_id
    elif note_id__in:
        ids = [i.strip() for i in note_id__in.split(",") if i.strip()]
        if ids:
            where.append("snc.note_id = ANY(:ids)")
            params["ids"] = ids

    sql = """
        SELECT snc.id, snc.note_id, snc.content, snc.created_at,
               u.id as user_id, u.first_name, u.last_name
        FROM shared_note_comments snc
        JOIN shared_notes n ON n.id = snc.note_id
        LEFT JOIN users u ON u.id = snc.user_id
        WHERE """ + " AND ".join(where) + """
        ORDER BY snc.created_at ASC LIMIT 500
    """

    rows = db.execute(text(sql), params).mappings().all()
    return [
        {
            **{k: v for k, v in dict(r).items() if k not in ("first_name", "last_name", "user_id")},
            "user": {
                "id": str(r["user_id"]),
                "first_name": r["first_name"],
                "last_name": r["last_name"],
            } if r["user_id"] else None,
        }
        for r in rows
    ]


@shared_note_comments_router.post("/", status_code=201)
def create_note_comment(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /shared-note-comments/

    SECURITY FIX (institutional-readiness audit, 2026-09): note_id was
    never checked against the caller's tenant.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    note_id = body.get("note_id")
    content = body.get("content", "")
    if not note_id or not content:
        raise HTTPException(status_code=400, detail="note_id and content required")
    note = db.execute(text("SELECT id FROM shared_notes WHERE id = :id AND tenant_id = :tid"),
                       {"id": note_id, "tid": tenant_id}).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    row = db.execute(text("""
        INSERT INTO shared_note_comments (note_id, user_id, content)
        VALUES (:note_id, :user_id, :content)
        RETURNING id, note_id, user_id, content, created_at
    """), {"note_id": note_id, "user_id": user_id, "content": content}).mappings().first()
    db.commit()
    return dict(row)


# ─── /courses/ alias → /analytics/elearning/courses/ ────────────────────────

courses_alias_router = APIRouter()


@courses_alias_router.get("/")
def list_courses_alias(
    request: Request,
    is_published: Optional[bool] = None,
    ordering: str = "-created_at",
    limit: int = Query(20, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /courses/ — alias for /analytics/elearning/courses/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["tenant_id = :tid"]
    params: dict = {"tid": tenant_id, "limit": limit}

    if is_published is not None:
        where.append("is_published = :pub")
        params["pub"] = is_published

    order_col = "created_at"
    order_dir = "DESC"
    if ordering and ordering.lstrip("-") in ("created_at", "title", "updated_at"):
        order_col = ordering.lstrip("-")
        order_dir = "ASC" if not ordering.startswith("-") else "DESC"

    try:
        rows = db.execute(text(f"""
            SELECT id, tenant_id, title, description, status, is_published,
                   thumbnail_url, duration_hours, teacher_id, created_at, updated_at
            FROM elearning_courses
            WHERE {' AND '.join(where)}
            ORDER BY {order_col} {order_dir}
            LIMIT :limit
        """), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


# ─── /course-discussions/ ─────────────────────────────────────────────────────

course_discussions_router = APIRouter()


@course_discussions_router.get("/")
def list_course_discussions(
    request: Request,
    course_id: Optional[str] = None,
    top_level: bool = False,
    limit: int = Query(10, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /course-discussions/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["cd.tenant_id = :tid"]
    params: dict = {"tid": tenant_id, "limit": limit}

    if course_id:
        where.append("cd.course_id = :course_id")
        params["course_id"] = course_id
    if top_level:
        # Messages principaux seulement (sans les réponses).
        where.append("cd.parent_id IS NULL")

    try:
        rows = db.execute(text(f"""
            SELECT cd.id, cd.course_id, cd.user_id, cd.content,
                   cd.parent_id, cd.created_at,
                   u.first_name, u.last_name, ec.title AS course_title
            FROM course_discussions cd
            LEFT JOIN users u ON u.id = cd.user_id
            LEFT JOIN elearning_courses ec ON ec.id = cd.course_id AND ec.tenant_id = cd.tenant_id
            WHERE {' AND '.join(where)}
            ORDER BY cd.created_at DESC
            LIMIT :limit
        """), params).mappings().all()
        return [
            {
                **{k: v for k, v in dict(r).items() if k not in ("first_name", "last_name", "course_title")},
                "author": {"first_name": r["first_name"], "last_name": r["last_name"]}
                if r["user_id"] else None,
                "course": {"id": r["course_id"], "title": r["course_title"]} if r["course_title"] else None,
            }
            for r in rows
        ]
    except Exception as e:
        # Avant : liste vide silencieuse sur toute erreur (2026-11-11).
        logger.error("list_course_discussions failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@course_discussions_router.post("/", status_code=201)
def create_course_discussion(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /course-discussions/

    DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09): course_id
    was inserted verbatim with no check it belongs to the caller's tenant
    — any authenticated user could attach a forum post to an arbitrary or
    cross-tenant course_id.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    try:
        course_id = body.get("course_id")
        course = db.execute(text(
            "SELECT id FROM elearning_courses WHERE id = :cid AND tenant_id = :tid"
        ), {"cid": course_id, "tid": tenant_id}).first()
        if not course:
            raise HTTPException(status_code=404, detail="Cours introuvable dans cet établissement")

        row = db.execute(text("""
            INSERT INTO course_discussions (tenant_id, course_id, user_id, content, parent_id)
            VALUES (:tid, :course_id, :user_id, :content, :parent_id)
            RETURNING id, course_id, user_id, content, parent_id, created_at
        """), {
            "tid": tenant_id,
            "course_id": course_id,
            "user_id": user_id,
            "content": body.get("content", ""),
            "parent_id": body.get("parent_id"),
        }).mappings().first()
        db.commit()
        return dict(row)
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# ─── /student-check-ins/ alias → /school-life/check-ins/ ─────────────────────

student_check_ins_router = APIRouter()


@student_check_ins_router.get("/")
def list_student_check_ins(
    request: Request,
    student_id: Optional[UUID] = None,
    classroom_id: Optional[UUID] = None,
    tenant_id: Optional[UUID] = None,
    checked_at_gte: Optional[datetime] = None,
    checked_at_lte: Optional[datetime] = None,
    checked_at_lt: Optional[datetime] = None,
    complete_day: bool = False,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Historique autorisé, du plus récent au plus ancien, sur la journée locale demandée."""
    from sqlalchemy import or_, select
    from app.api.v1.endpoints.operational.school_life import (
        _can_access_checkin_for_student, _teacher_session_query, _teacher_student_ids,
    )
    from app.core.security import user_has_permission
    from app.core.teacher_scope import is_scoped_teacher
    from app.models.parent_student import ParentStudent
    from app.models.student import Student
    from app.models.student_check_in import StudentCheckIn

    tenant = resolve_current_tenant_id(request, current_user, db)
    if tenant_id is not None and tenant_id != tenant:
        raise HTTPException(status_code=403, detail="Établissement non autorisé")
    user_id = current_user["id"]
    query = db.query(StudentCheckIn, Student.first_name, Student.last_name, Student.registration_number).join(
        Student, (Student.id == StudentCheckIn.student_id) & (Student.tenant_id == StudentCheckIn.tenant_id),
    ).filter(StudentCheckIn.tenant_id == tenant)

    scope = scoped_class_ids(db, tenant, current_user)
    if scope is not None:
        query = query.filter(student_scope_clause(StudentCheckIn.student_id, scope, tenant_id=tenant))
    if classroom_id is not None:
        query = query.filter(student_scope_clause(StudentCheckIn.student_id, [classroom_id], tenant_id=tenant))
    if not user_has_permission(current_user, "school_life:read"):
        if student_id is not None:
            if not _can_access_checkin_for_student(db, current_user=current_user, student_id=student_id,
                                                   tenant_id=tenant, write=False):
                raise HTTPException(status_code=403, detail="Pointages non autorisés pour cet élève")
        else:
            # Même relation élève / responsable que la lecture de vie scolaire.
            children = select(ParentStudent.student_id).where(ParentStudent.tenant_id == tenant,
                                                              ParentStudent.parent_id == user_id)
            query = query.filter(or_(Student.user_id == user_id, Student.id.in_(children)))
    if student_id is not None:
        query = query.filter(StudentCheckIn.student_id == student_id)
    if is_scoped_teacher(current_user):
        roster = _teacher_student_ids(db, tenant_id=str(tenant), user_id=user_id)
        query = query.filter(or_(StudentCheckIn.student_id.in_(roster),
                                 StudentCheckIn.session_id.in_(_teacher_session_query(tenant, user_id))))

    def utc_naive(value):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value and value.tzinfo else value

    start, inclusive_end, exclusive_end = map(utc_naive, (checked_at_gte, checked_at_lte, checked_at_lt))
    if inclusive_end is not None and exclusive_end is not None:
        raise HTTPException(status_code=422, detail="Choisir une seule borne de fin")
    end = exclusive_end if exclusive_end is not None else inclusive_end
    if start and end and end < start:
        raise HTTPException(status_code=422, detail="Intervalle de pointage invalide")
    if complete_day and (not start or not end or end - start > timedelta(hours=26)):
        raise HTTPException(status_code=422, detail="Une journée bornée est requise")
    if start is not None:
        query = query.filter(StudentCheckIn.checked_at >= start)
    if inclusive_end is not None:
        query = query.filter(StudentCheckIn.checked_at <= inclusive_end)
    if exclusive_end is not None:
        query = query.filter(StudentCheckIn.checked_at < exclusive_end)
    query = query.order_by(StudentCheckIn.checked_at.desc(), StudentCheckIn.id.desc())
    if not complete_day:
        query = query.limit(200)

    types = {"IN": "ENTRY", "ENTRY": "ENTRY", "OUT": "EXIT", "EXIT": "EXIT"}
    return [
        {"id": row.id, "student_id": row.student_id, "source": row.source,
         "check_in_type": types.get((row.direction or "").upper()),
         "checked_at": row.checked_at.replace(tzinfo=timezone.utc) if row.checked_at.tzinfo is None else row.checked_at,
         "student": {"id": row.student_id, "first_name": first, "last_name": last, "registration_number": reg}}
        for row, first, last, reg in query
    ]


# ─── /student-badges/ alias → /school-life/badges/ ───────────────────────────

student_badges_router = APIRouter()


@student_badges_router.get("/")
def list_student_badges(
    request: Request,
    student_id: Optional[str] = None,
    classroom_id: Optional[str] = None,
    db: Session = Depends(get_db),
    # Était get_current_user : tout élève, parent, ancien élève ou enseignant
    # listait les badges de tout l'établissement (ou d'un student_id
    # arbitraire). Aligné sur la route jumelle GET /school-life/badges/
    # (students:write, 2026-11-04) ; le front n'appelle pas cette route.
    current_user: dict = Depends(require_permission("students:write")),
):
    """GET /student-badges/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["b.tenant_id = :tid"]
    params: dict = {"tid": tenant_id}
    scope_binds = []
    if is_cycle_restricted(current_user):
        # Périmètre par cycle (B2c-2) : les badges des seuls élèves du périmètre. Calculé hors du
        # ``try`` ci-dessous : une erreur de périmètre ne doit jamais devenir une liste vide.
        scope_sql, scope_binds = student_scope_sql(
            "b.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="sbd",
        )
        where.append(scope_sql)

    # Identifiants mal formés : 422 explicite plutôt qu'une erreur de base.
    for name, value in (("student_id", student_id), ("classroom_id", classroom_id)):
        if value:
            try:
                params[name] = str(uuid.UUID(str(value)))
            except ValueError:
                raise HTTPException(status_code=422, detail=f"{name} : identifiant invalide")
            where.append(f"b.{name} = :{name}")

    rows = db.execute(text(f"""
        SELECT b.id, b.student_id, b.badge_type, b.badge_name,
               b.description, b.icon, b.status, b.awarded_at,
               b.classroom_id, b.tenant_id
        FROM student_badges b
        WHERE {' AND '.join(where)}
        ORDER BY b.awarded_at DESC
        LIMIT 500
    """).bindparams(*scope_binds), params).mappings().all()
    return [dict(r) for r in rows]


@student_badges_router.post("/", status_code=201)
def create_student_badge(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """POST /student-badges/

    DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09):
    student_id was inserted verbatim with no check it belongs to the
    caller's tenant — a staff account could award a badge to a
    student_id from any other tenant, polluting cross-tenant gamification
    data. Same bug class already fixed for mentorship-request/
    job-application student_id spoofing.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        # body may be a list or a single object
        items = body if isinstance(body, list) else [body]
        if is_cycle_restricted(current_user):
            # Périmètre par cycle (B2c-2), AVANT toute écriture : chaque élève du lot (et chaque
            # classe fournie) doit être dans le périmètre, sinon 404 et rien n'est écrit.
            dicts = [item if isinstance(item, dict) else {} for item in items]
            require_students_in_scope(
                db, tenant_id, current_user, [item.get("student_id") for item in dicts],
                detail="Élève introuvable dans cet établissement",
            )
            require_classes_in_scope(
                db, tenant_id, current_user,
                [item["classroom_id"] for item in dicts if item.get("classroom_id") is not None],
            )
        created = []
        for item in items:
            student_id = item.get("student_id")
            student = db.execute(text(
                "SELECT id FROM students WHERE id = :sid AND tenant_id = :tid"
            ), {"sid": student_id, "tid": tenant_id}).first()
            if not student:
                raise HTTPException(status_code=404, detail=f"Élève introuvable dans cet établissement : {student_id}")
            # Anti-IDOR : la classe reçue doit appartenir à l'établissement.
            ensure_refs_in_tenant(db, tenant_id, ("classes", item.get("classroom_id")))
            row = db.execute(text("""
                INSERT INTO student_badges
                (tenant_id, student_id, badge_type, badge_name, description, icon, status, classroom_id)
                VALUES (:tid, :sid, :btype, :bname, :desc, :icon, 'ACTIVE', :cid)
                RETURNING id, student_id, badge_type, badge_name, status
            """), {
                "tid": tenant_id,
                "sid": item.get("student_id"),
                "btype": item.get("badge_type", "MERIT"),
                "bname": item.get("badge_name", item.get("name", "Badge")),
                "desc": item.get("description", ""),
                "icon": item.get("icon", "⭐"),
                "cid": item.get("classroom_id"),
            }).mappings().first()
            if row:
                created.append(dict(row))
        db.commit()
        return created
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        # Ne jamais renvoyer l'erreur de base au client : journal serveur seulement.
        logger.error("Error creating student badge: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Impossible d'enregistrer le badge.")


@student_badges_router.delete("/{badge_id}/", status_code=204)
def delete_student_badge(
    request: Request,
    badge_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """DELETE /student-badges/{id}/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        badge_uuid = str(uuid.UUID(str(badge_id)))
    except ValueError:
        raise HTTPException(status_code=404, detail="Badge introuvable")
    if is_cycle_restricted(current_user):
        # Périmètre par cycle (B2c-2), avant toute écriture : l'élève du badge doit être dans le
        # périmètre ; un badge hors périmètre répond comme un badge inexistant (404).
        owner = db.execute(
            text("SELECT student_id FROM student_badges WHERE id = :id AND tenant_id = :tid"),
            {"id": badge_uuid, "tid": tenant_id},
        ).first()
        if owner is None:
            raise HTTPException(status_code=404, detail="Badge introuvable")
        require_students_in_scope(db, tenant_id, current_user, [owner[0]], detail="Badge introuvable")
    result = db.execute(text("DELETE FROM student_badges WHERE id = :id AND tenant_id = :tid"),
                        {"id": badge_uuid, "tid": tenant_id})
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=404, detail="Badge introuvable")
    db.commit()


# ─── /trusted-devices/ ───────────────────────────────────────────────────────

trusted_devices_router = APIRouter()


@trusted_devices_router.post("/", status_code=201)
def register_trusted_device(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /trusted-devices/ — register a trusted device for 2FA bypass.

    SECURITY FIX (institutional-readiness audit, 2026-09): user_id used to
    come from the request body, falling back to current_user only if
    absent. Any authenticated user could pass an arbitrary user_id and
    register their own device as a trusted (2FA-bypassing) device for a
    victim account, with no ownership or tenant check at all. This is a
    self-service endpoint — it can only ever register a device for the
    caller.
    """
    user_id = current_user.get("id")
    try:
        db.execute(text("""
            INSERT INTO trusted_devices
            (user_id, device_name, device_fingerprint, expires_at)
            VALUES (:uid, :name, :fingerprint, :expires)
            ON CONFLICT (user_id, device_fingerprint) DO UPDATE
            SET expires_at = EXCLUDED.expires_at, updated_at = NOW()
        """), {
            "uid": user_id,
            "name": body.get("device_name", "Unknown Device"),
            "fingerprint": body.get("device_fingerprint", ""),
            "expires": body.get("expires_at"),
        })
        db.commit()
        return {"success": True, "message": "Device registered"}
    except Exception:
        db.rollback()
        return {"success": True, "message": "Device noted"}  # non-blocking


@trusted_devices_router.get("/")
def list_trusted_devices(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /trusted-devices/ — list current user's trusted devices."""
    user_id = current_user.get("id")
    try:
        rows = db.execute(text("""
            SELECT id, device_name, device_fingerprint, expires_at, created_at
            FROM trusted_devices
            WHERE user_id = :uid AND expires_at > NOW()
            ORDER BY created_at DESC
        """), {"uid": user_id}).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


# ─── /point-transactions/ ───────────────────────────────────────────────────

point_transactions_router = APIRouter()


@point_transactions_router.get("/")
def list_point_transactions(
    request: Request,
    student_id: Optional[str] = None,
    limit: int = Query(100, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /point-transactions/ — list gamification point transactions."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    scope_sql, scope_binds = student_account_scope_and(db, tenant_id, current_user, "pt.student_id", tag="spt")
    where = ["pt.tenant_id = :tid"]
    params: dict = {"tid": tenant_id, "limit": limit}

    if student_id:
        where.append("pt.student_id = :student_id")
        params["student_id"] = student_id

    try:
        rows = db.execute(text(f"""
            SELECT pt.id, pt.student_id, pt.points, pt.reason, pt.category,
                   pt.reference_id, pt.created_at, pt.tenant_id,
                   u.first_name, u.last_name
            FROM point_transactions pt
            LEFT JOIN users u ON u.id = pt.student_id
            WHERE {' AND '.join(where)}{scope_sql}
            ORDER BY pt.created_at DESC
            LIMIT :limit
        """).bindparams(*scope_binds), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


@point_transactions_router.post("/", status_code=201)
def create_point_transaction(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """POST /point-transactions/ — award or deduct points.

    DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09): student_id
    was inserted verbatim with no check it belongs to the caller's tenant
    — a staff account could award/deduct points on a student_id from any
    other tenant, polluting cross-tenant gamification data. (This column
    actually references users.id, per list_point_transactions' own
    `LEFT JOIN users u ON u.id = pt.student_id` above.)
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    import uuid as _uuid
    try:
        student_id = body.get("student_id")
        target = db.execute(text(
            "SELECT id FROM users WHERE id = :uid AND tenant_id = :tid"
        ), {"uid": student_id, "tid": tenant_id}).first()
        if not target:
            raise HTTPException(status_code=404, detail=f"Utilisateur introuvable dans cet établissement : {student_id}")

        new_id = str(_uuid.uuid4())
        db.execute(text("""
            INSERT INTO point_transactions
            (id, student_id, points, reason, category, reference_id, tenant_id, created_at)
            VALUES (:id, :student_id, :points, :reason, :category, :ref_id, :tid, NOW())
        """), {
            "id": new_id,
            "student_id": student_id,
            "points": body.get("points", 0),
            "reason": body.get("reason", ""),
            "category": body.get("category", "manual"),
            "ref_id": body.get("reference_id"),
            "tid": tenant_id,
        })
        db.commit()
        return {"id": new_id, **body, "tenant_id": tenant_id}
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# ─── /quiz-questions/ ───────────────────────────────────────────────────────

quiz_questions_router = APIRouter()


@quiz_questions_router.get("/")
def list_quiz_questions(
    request: Request,
    quiz_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /quiz-questions/?quiz_id=X"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["qq.tenant_id = :tid"]
    params: dict = {"tid": tenant_id}

    if quiz_id:
        where.append("qq.quiz_id = :quiz_id")
        params["quiz_id"] = quiz_id

    try:
        rows = db.execute(text(f"""
            SELECT qq.id, qq.quiz_id, qq.question_text, qq.question_type,
                   qq.options, qq.correct_answer, qq.points, qq.order_index,
                   qq.created_at, qq.tenant_id
            FROM quiz_questions qq
            WHERE {' AND '.join(where)}
            ORDER BY qq.order_index ASC, qq.created_at ASC
            LIMIT 200
        """), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        return []


@quiz_questions_router.post("/", status_code=201)
def create_quiz_question(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """POST /quiz-questions/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    import uuid as _uuid
    import json as _json
    try:
        new_id = str(_uuid.uuid4())
        options = body.get("options")
        if isinstance(options, (list, dict)):
            options = _json.dumps(options)
        db.execute(text("""
            INSERT INTO quiz_questions
            (id, quiz_id, question_text, question_type, options, correct_answer,
             points, order_index, tenant_id, created_at)
            VALUES (:id, :quiz_id, :question_text, :question_type, :options,
                    :correct_answer, :points, :order_index, :tid, NOW())
        """), {
            "id": new_id,
            "quiz_id": body.get("quiz_id"),
            "question_text": body.get("question_text", ""),
            "question_type": body.get("question_type", "single_choice"),
            "options": options,
            "correct_answer": body.get("correct_answer"),
            "points": body.get("points", 1),
            "order_index": body.get("order_index", 0),
            "tid": tenant_id,
        })
        db.commit()
        return {"id": new_id, **body, "tenant_id": tenant_id}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@quiz_questions_router.delete("/{question_id}/", status_code=204)
def delete_quiz_question(
    request: Request,
    question_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """DELETE /quiz-questions/{id}/

    BUG FIX (institutional-readiness audit, 2026-09): missing db.commit()
    — SessionLocal is autocommit=False and get_db()'s finally only calls
    db.close(), which rolls back a pending transaction. The API returned
    204 but the row was never actually removed; every other write
    endpoint in this file commits explicitly.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.execute(text("DELETE FROM quiz_questions WHERE id = :id AND tenant_id = :tid"),
               {"id": question_id, "tid": tenant_id})
    db.commit()


# ─── 33. Subject preferred rooms (/subject-preferred-rooms/) ──────────────────

subject_preferred_rooms_router = APIRouter()


class SubjectPreferredRoomCreateBody(BaseModel):
    """2026-11-11 (CRAWL-W) : le corps était un dict lu par obj_in["..."] —
    un champ manquant donnait un KeyError, donc une 500 au lieu d'une 422."""
    subject_id: UUID
    room_id: UUID


@subject_preferred_rooms_router.get("/", response_model=List[Dict[str, Any]])
def list_subject_preferred_rooms(
    request: Request,
    subject_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:read")),
):
    """GET /subject-preferred-rooms/ — list preferred rooms for a subject."""
    from app.crud import academic as crud
    from app.schemas.academic import SubjectPreferredRoom as SubjectPreferredRoomSchema
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = crud.get_subject_preferred_rooms(db, tenant_id=tenant_id, subject_id=subject_id)
    return [SubjectPreferredRoomSchema.model_validate(r).model_dump(mode="json") for r in rows]


@subject_preferred_rooms_router.post("/", status_code=status.HTTP_201_CREATED, response_model=Dict[str, Any])
def create_subject_preferred_room(
    request: Request,
    obj_in: SubjectPreferredRoomCreateBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:write")),
):
    """POST /subject-preferred-rooms/ — link a room as preferred for a subject."""
    from app.crud import academic as crud
    from app.schemas.academic import SubjectPreferredRoomCreate, SubjectPreferredRoom as SubjectPreferredRoomSchema
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    payload = SubjectPreferredRoomCreate(subject_id=obj_in.subject_id, room_id=obj_in.room_id)
    try:
        result = crud.create_subject_preferred_room(db, obj_in=payload, tenant_id=tenant_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return SubjectPreferredRoomSchema.model_validate(result).model_dump(mode="json")


@subject_preferred_rooms_router.delete("/{link_id}/", status_code=204)
def delete_subject_preferred_room(
    request: Request,
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:write")),
):
    """DELETE /subject-preferred-rooms/{id}/ — remove a preferred room link."""
    from app.crud import academic as crud
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    found = crud.delete_subject_preferred_room(db, link_id=link_id, tenant_id=tenant_id)
    if not found:
        raise HTTPException(status_code=404, detail="Preferred room link not found")
    db.commit()
