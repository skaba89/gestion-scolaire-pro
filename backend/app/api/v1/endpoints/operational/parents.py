import logging
import uuid
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from sqlalchemy import and_, bindparam, or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from typing import List, Optional, Any
from uuid import UUID
from datetime import date, datetime
from pydantic import BaseModel, EmailStr, Field
import math
import secrets
import json
from urllib.parse import quote
import html
import re

logger = logging.getLogger(__name__)

from app.core.cycle_scope import require_student_in_scope, student_scope_and
from app.core.database import get_db
from app.utils.money import Money, to_cents
from app.core.config import settings
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.tenant_resolution import (
    enter_tenant_context_or_404,
    find_user_by_email_in_any_tenant,
    resolve_current_tenant_id,
)
from app.schemas.parents import ParentStudent, ParentStudentCreate
from app.crud import parents as crud_parents
from app.utils.audit import log_audit
from app.models.base import GUID
from app.services import appointments as appointments_svc
from app.services.payment_gateways import (
    CinetPayGateway, GatewayUnavailable, OrangeMoneyGateway, PayTechGateway, WaveGateway, get_gateway,
)
from app.services.notifications import EmailSender
from app.services.mobile_money_initiation import idempotency_key_from, initiate_mobile_money
from app.models import ParentStudent as ParentStudentModel, User, UserRole
from app.models.payment_webhook_event import PaymentWebhookEvent

router = APIRouter()


def _send_webhook_rejection_alert(gateway: str, transaction_id: Optional[str], reason: Optional[str]) -> None:
    """Best-effort email to support when a payment webhook is rejected —
    a rejected signature/verification can mean fraud attempt or a broken
    gateway config, either way support should know without having to poll
    GET /platform/tenants/{id}/health/ manually. No-ops silently if
    ALERT_EMAIL isn't configured (see docs/TENANT_MONITORING.md — this was
    the one "alerte automatique" item still fully missing from that audit)."""
    if not settings.ALERT_EMAIL:
        return
    try:
        sender = EmailSender(
            resend_api_key=settings.RESEND_API_KEY,
            smtp_host=settings.SMTP_HOST,
            smtp_port=settings.SMTP_PORT,
            smtp_user=settings.SMTP_USER,
            smtp_pass=settings.SMTP_PASS,
            from_email=settings.FROM_EMAIL,
            from_name=settings.FROM_NAME,
        )
        subject = f"[Academy Guinéenne] Webhook paiement rejeté — {gateway}"
        html = (
            f"<p>Un webhook <strong>{gateway}</strong> a été rejeté (signature ou "
            f"vérification invalide).</p>"
            f"<p><strong>Transaction :</strong> {transaction_id or 'inconnue'}<br>"
            f"<strong>Raison :</strong> {reason or 'non précisée'}</p>"
            f"<p>Cause fréquente : tentative de fraude, identifiants marchand mal "
            f"configurés, ou changement d'infrastructure côté fournisseur. "
            f"Voir <code>GET /platform/tenants/{{id}}/health/</code> pour le détail "
            f"par établissement.</p>"
        )
        sender.send(settings.ALERT_EMAIL, subject, html)
    except Exception as exc:
        logger.warning("Failed to send webhook rejection alert: %s", exc)


def _log_webhook_event(
    db: Session, *, tenant_id: Optional[str], gateway: str,
    transaction_id: Optional[str], outcome: str, reason: Optional[str] = None,
    background_tasks: Optional[BackgroundTasks] = None,
) -> None:
    """Persist one row per webhook call so support can answer "did a
    webhook ever arrive, and what happened" — previously only a
    logger.warning() on failure, not queryable (see
    GET /platform/tenants/{id}/health/). Committed in its own transaction
    so a failure downstream in the caller never rolls this log back.
    A "rejected" outcome also schedules a best-effort alert email (never
    inline — always via BackgroundTasks so a slow/unreachable mail
    provider never delays the webhook response back to the gateway)."""
    try:
        db.add(PaymentWebhookEvent(
            tenant_id=tenant_id, gateway=gateway, transaction_id=transaction_id,
            outcome=outcome, reason=(reason or "")[:500] or None,
        ))
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Failed to persist webhook event log: %s", exc)

    if outcome == "rejected" and background_tasks is not None:
        background_tasks.add_task(_send_webhook_rejection_alert, gateway, transaction_id, reason)

# --- List all parents ---

# SECURITY (institutional-readiness audit, 2026-09): this endpoint returns
# the full tenant parent directory (name, email, phone, address, occupation,
# and which students each parent is linked to). It previously only depended
# on get_current_user() — no require_permission() at all — so ANY
# authenticated user in the tenant (STUDENT, TEACHER, ALUMNI...) could pull
# every parent's contact details, not just staff managing student records.
# Same bug class/fix pattern as the hr.py and communication.py fixes above.
@router.get("/", response_model=List[dict])
def list_parents(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("parents:read")),
    search: Optional[str] = Query(None, description="Search by first_name, last_name, or email"),
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
):
    """List all parents for the tenant. GET /parents/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    query = db.query(User).join(
        UserRole,
        and_(
            UserRole.user_id == User.id,
            UserRole.tenant_id == User.tenant_id,
        ),
    ).filter(
        User.tenant_id == tenant_id,
        UserRole.role == "PARENT",
    )
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(
            User.first_name.ilike(pattern),
            User.last_name.ilike(pattern),
            User.email.ilike(pattern),
        ))

    parents = (
        query.order_by(User.last_name, User.first_name, User.id)
        .limit(page_size)
        .offset((page - 1) * page_size)
        .all()
    )
    parent_ids = [parent.id for parent in parents]
    links_by_parent: dict[str, list[str]] = {}
    if parent_ids:
        links = db.query(ParentStudentModel).filter(
            ParentStudentModel.tenant_id == tenant_id,
            ParentStudentModel.parent_id.in_(parent_ids),
        ).all()
        for link in links:
            links_by_parent.setdefault(str(link.parent_id), []).append(str(link.student_id))

    return [
        {
            "id": str(parent.id),
            "tenant_id": str(parent.tenant_id),
            "first_name": parent.first_name,
            "last_name": parent.last_name,
            "email": parent.email,
            "phone": parent.phone,
            "occupation": parent.occupation,
            "address": parent.address,
            "avatar_url": parent.avatar_url,
            "is_active": parent.is_active,
            "is_verified": parent.is_verified,
            "student_ids": links_by_parent.get(str(parent.id), []),
            "created_at": parent.created_at,
            "updated_at": parent.updated_at,
        }
        for parent in parents
    ]

# --- Create parent (POST /parents/) ---

class ParentCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=20)
    occupation: Optional[str] = Field(default=None, max_length=100)
    address: Optional[str] = Field(default=None, max_length=500)


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_parent(
    request: Request,
    parent_in: ParentCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Create a new parent. POST /parents/"""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    normalized_email = str(parent_in.email).strip().lower()
    # Platform-wide check (strict RLS would only show this tenant's users).
    if find_user_by_email_in_any_tenant(db, normalized_email):
        raise HTTPException(status_code=409, detail="An account already exists for this email")

    try:
        parent = User(
            tenant_id=tenant_id,
            email=normalized_email,
            username=normalized_email,
            first_name=parent_in.first_name.strip(),
            last_name=parent_in.last_name.strip(),
            phone=parent_in.phone,
            occupation=parent_in.occupation,
            address=parent_in.address,
            password_hash=None,
            is_active=False,
            is_verified=False,
            must_change_password=True,
        )
        db.add(parent)
        db.flush()
        db.add(UserRole(
            tenant_id=tenant_id,
            user_id=parent.id,
            role="PARENT",
        ))
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_PARENT", resource_type="PARENT",
                  resource_id=str(parent.id),
                  details={"first_name": parent_in.first_name, "last_name": parent_in.last_name})
        db.commit()
        db.refresh(parent)
        return {
            "id": str(parent.id),
            "tenant_id": str(tenant_id),
            "first_name": parent.first_name,
            "last_name": parent.last_name,
            "email": parent.email,
            "phone": parent.phone,
            "occupation": parent.occupation,
            "address": parent.address,
            "is_active": parent.is_active,
        }
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account already exists for this email")
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to create parent: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.delete("/pending/{parent_id}/")
def delete_pending_parent(
    request: Request,
    parent_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete a pending parent identity; active portal accounts are preserved."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")

    parent = db.query(User).join(
        UserRole,
        and_(
            UserRole.user_id == User.id,
            UserRole.tenant_id == User.tenant_id,
        ),
    ).filter(
        User.id == parent_id,
        User.tenant_id == tenant_id,
        UserRole.role == "PARENT",
    ).first()
    if not parent:
        raise HTTPException(status_code=404, detail="Parent not found")
    if parent.is_active:
        raise HTTPException(status_code=409, detail="Active parent accounts cannot be deleted here")

    db.query(ParentStudentModel).filter(
        ParentStudentModel.parent_id == parent.id,
        ParentStudentModel.tenant_id == tenant_id,
    ).delete(synchronize_session=False)
    db.query(UserRole).filter(
        UserRole.user_id == parent.id,
        UserRole.tenant_id == tenant_id,
    ).delete(synchronize_session=False)
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="DELETE_PENDING_PARENT",
        resource_type="PARENT",
        resource_id=str(parent.id),
    )
    db.delete(parent)
    db.commit()
    return {"status": "deleted", "id": str(parent_id)}


# --- Existing endpoints ---

@router.get("/children/", response_model=List[ParentStudent])
def read_parent_children(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Retrieve all children associated with the current parent user."""
    return crud_parents.get_parent_children(db, parent_id=current_user.get("id"), tenant_id=resolve_current_tenant_id(request, current_user, db))


@router.get("/children-teachers/")
def read_children_teachers(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Teachers assigned to the current parent's own children's classrooms —
    the recipient list for the "Messages" nav item and the "Appointments"
    booking form.

    Permissions audit (2026-09): parentsService.getChildrenTeachers() and
    Appointments.tsx both called endpoints (/parents/children-teachers/,
    /parents/teachers/) that never existed anywhere in the backend — every
    call 404'd, silently in the Messages case (caught and swallowed into an
    empty array) so a PARENT could never see a recipient to message or a
    teacher to book an appointment with. This single endpoint replaces both
    dead call sites, scoped to the caller's own children only (never all of
    the tenant's teachers) via teacher_assignments joined on the children's
    current enrollments, same join pattern as
    departments.py::department_teachers.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    parent_id = current_user.get("id")
    if not tenant_id or not parent_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    rows = db.execute(text("""
        SELECT DISTINCT u.id, u.first_name, u.last_name, u.email, u.avatar_url
        FROM parent_students ps
        JOIN enrollments e ON e.student_id = ps.student_id AND e.status = 'ACTIVE'
        JOIN teacher_assignments ta ON ta.classroom_id = e.class_id AND ta.tenant_id = :tenant_id
        JOIN users u ON u.id = ta.user_id
        WHERE ps.parent_id = :parent_id AND ps.tenant_id = :tenant_id
        ORDER BY u.last_name
    """), {"parent_id": parent_id, "tenant_id": tenant_id}).fetchall()

    return [{
        "id": str(r.id), "first_name": r.first_name, "last_name": r.last_name,
        "email": r.email, "avatar_url": r.avatar_url,
    } for r in rows]


# SECURITY (institutional-readiness audit, 2026-09): took an arbitrary
# student_id with no permission check and no ownership check — any
# authenticated user (e.g. a STUDENT) could pass a classmate's student_id
# and get that classmate's parents' names/email/phone. STUDENT does not
# hold students:read (blocked outright by the gate below), but PARENT does
# (it needs it for its own child's grades/homework), so gating on
# students:read alone would still let a PARENT enumerate any other family's
# contact info — hence the extra ownership check for PARENT-only callers,
# same pattern as generate_smart_report_card in school_life.py. Staff roles
# (TENANT_ADMIN/DIRECTOR/STAFF/SECRETARY) keep full access; a TEACHER (e.g.
# notifying a parent of an absence, see useAbsenceNotifications) is limited
# to the students of their own classes (2026-12-13).
@router.get("/students/{student_id}/parents/", response_model=List[ParentStudent])
def read_student_parents(
    request: Request,
    student_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:read")),
):
    """Retrieve all parents associated with a specific student."""
    tenant_id = resolve_current_tenant_id(request, current_user, db)

    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
                          "DEPARTMENT_HEAD", "SECRETARY", "STAFF"}
    if not privileged and "PARENT" in roles:
        own_children = crud_parents.get_parent_children(
            db, parent_id=current_user.get("id"), tenant_id=tenant_id
        )
        if str(student_id) not in {str(link.student_id) for link in own_children}:
            raise HTTPException(status_code=403, detail="Accès refusé aux informations de ce parent")

    # Un enseignant ne lit que les contacts des familles de ses classes.
    require_student_in_scope(db, tenant_id, current_user, student_id)
    return crud_parents.get_student_parents(db, student_id=student_id, tenant_id=tenant_id)


# --- Relationship Management ---

class LinkRequest(BaseModel):
    parent_id: UUID
    student_id: UUID
    is_primary: bool = False
    relation_type: Optional[str] = None


@router.post("/link/", status_code=status.HTTP_201_CREATED)
def create_parent_student_link(
    request: Request,
    link: LinkRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("parents:link")),
):
    """Create a parent-student link."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_student_in_scope(db, tenant_id, current_user, link.student_id)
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


@router.delete("/link/{link_id}/")
def remove_parent_student_link(
    request: Request,
    link_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Remove a parent-student link."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            DELETE FROM parent_students WHERE id = :lid AND tenant_id = :tid
        """), {"lid": str(link_id), "tid": tenant_id})
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Link not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="DELETE_PARENT_STUDENT_LINK", resource_type="PARENT_STUDENT",
                  resource_id=str(link_id))
        db.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to delete parent-student link: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to delete resource. Please try again.")


@router.get("/unlinked-students/")
def get_unlinked_students(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    """Get students without parent links."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="unl")
    # NOTE: students n'a ni colonne is_archived ni classroom_id (supprimées par
    # migration) — le statut fait foi et la classe vient de class_name.
    rows = db.execute(text(f"""
        SELECT s.id, s.first_name, s.last_name, s.registration_number,
               NULL AS classroom_id,
               s.class_name AS classroom_name
        FROM students s
        WHERE s.tenant_id = :tid
          AND s.status = 'ACTIVE'
          AND s.id NOT IN (
              SELECT DISTINCT student_id FROM parent_students WHERE tenant_id = :tid
          ){scope_sql}
        ORDER BY s.last_name, s.first_name, s.id
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).mappings().all()
    return rows


# --- Dashboard (existing) ---

@router.get("/dashboard/")
def get_parent_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Retrieve all aggregated metrics for the Parent Dashboard."""
    parent_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not parent_id or not tenant_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Fetch children IDs for this parent
    children_res = db.execute(text("""
        SELECT student_id, students.first_name, students.last_name, students.registration_number, students.photo_url,
               students.date_of_birth, students.gender
        FROM parent_students
        JOIN students ON parent_students.student_id = students.id AND students.tenant_id = parent_students.tenant_id
        WHERE parent_id = :parent_id AND parent_students.tenant_id = :tenant_id
    """), {"parent_id": parent_id, "tenant_id": tenant_id}).fetchall()

    children_list = [dict(r._mapping) for r in children_res]
    student_ids = [str(c["student_id"]) for c in children_list]

    if not student_ids:
        return {
            "children": [], "unpaidInvoices": [], "upcomingEvents": [],
            "recentGrades": [], "attendanceAlerts": [], "latestScans": [],
            "notifications": [], "unreadMessagesCount": 0
        }

    params_base = {"tenant_id": tenant_id, "student_ids": student_ids}

    # Unpaid Invoices
    query_invoices = text("""
        SELECT * FROM invoices
        WHERE student_id = ANY(:student_ids) AND status IN ('PENDING', 'PARTIAL', 'OVERDUE')
        AND tenant_id = :tenant_id
    """)
    unpaid_invoices = [dict(r._mapping) for r in db.execute(query_invoices, params_base).fetchall()]

    # Recent Grades
    query_grades = text("""
        SELECT g.id, g.score, g.created_at,
               a.name as assessment_name, a.max_score,
               s.name as subject_name,
               st.first_name, st.last_name
        FROM grades g
        JOIN assessments a ON g.assessment_id = a.id
        LEFT JOIN subjects s ON a.subject_id = s.id
        JOIN students st ON g.student_id = st.id
        WHERE g.student_id = ANY(:student_ids) AND g.score IS NOT NULL
        AND g.tenant_id = :tenant_id
        ORDER BY g.created_at DESC LIMIT 5
    """)
    recent_grades = [dict(r._mapping) for r in db.execute(query_grades, params_base).fetchall()]

    # Format grades to match frontend expectation
    formatted_grades = []
    for g in recent_grades:
         formatted_grades.append({
             "id": g["id"], "score": g["score"], "created_at": g["created_at"],
             "assessments": { "max_score": g["max_score"], "name": g["assessment_name"], "subjects": {"name": g["subject_name"]} },
             "students": {"first_name": g["first_name"], "last_name": g["last_name"]}
         })

    # Attendance Alerts
    query_attendance = text("""
        SELECT a.id, a.date, a.status, st.first_name, st.last_name
        FROM attendance a
        JOIN students st ON a.student_id = st.id
        WHERE a.student_id = ANY(:student_ids) AND a.status IN ('ABSENT', 'LATE')
        AND a.tenant_id = :tenant_id
        ORDER BY a.date DESC LIMIT 5
    """)
    attendance_alerts = []
    for a in db.execute(query_attendance, params_base).fetchall():
        row = dict(a._mapping)
        attendance_alerts.append({
            "id": row["id"], "date": row["date"].isoformat() if row["date"] else None, "status": row["status"],
            "students": {"first_name": row["first_name"], "last_name": row["last_name"]}
        })

    # Upcoming Events
    today = datetime.now().date().isoformat()
    upcoming_events = [dict(r._mapping) for r in db.execute(text("""
        SELECT * FROM school_events
        WHERE tenant_id = :tenant_id AND start_date >= :today
        ORDER BY start_date ASC LIMIT 5
    """), {"tenant_id": tenant_id, "today": today}).fetchall()]

    # Notifications
    notifications = [dict(r._mapping) for r in db.execute(text("""
        SELECT * FROM notifications
        WHERE user_id = :parent_id AND is_read = false
        ORDER BY created_at DESC LIMIT 5
    """), {"parent_id": parent_id}).fetchall()]

    # Student Check-ins / Scans
    scans = [dict(r._mapping) for r in db.execute(text("""
        SELECT c.*, st.first_name, st.last_name
        FROM student_check_ins c
        JOIN students st ON c.student_id = st.id
        WHERE c.student_id = ANY(:student_ids)
        AND c.tenant_id = :tenant_id
        ORDER BY c.checked_at DESC LIMIT 10
    """), params_base).fetchall()]

    formatted_scans = []
    for s in scans:
        formatted_scans.append({
            # La table porte « direction » (IN/OUT) ; le contrat de l'API reste ENTRY/EXIT.
            "id": s["id"], "check_in_type": "EXIT" if (s["direction"] or "").upper() in ("OUT", "EXIT") else "ENTRY",
            "checked_at": s["checked_at"].isoformat() if s["checked_at"] else None,
            "students": {"first_name": s["first_name"], "last_name": s["last_name"]}
        })

    # Clean lists of dates for JSON response
    def clean_row(row):
        for k, v in row.items():
            if isinstance(v, datetime): row[k] = v.isoformat()
        return row

    return {
        "children": children_list,
        "unpaidInvoices": [clean_row(inv) for inv in unpaid_invoices],
        "upcomingEvents": [clean_row(ev) for ev in upcoming_events],
        "recentGrades": formatted_grades,
        "attendanceAlerts": attendance_alerts,
        "latestScans": formatted_scans,
        "notifications": [clean_row(n) for n in notifications],
        "unreadMessagesCount": 0
    }


# ─── Parent Portal Endpoints ──────────────────────────────────────────────────
# These endpoints are called by the frontend parent portal.


# --- GET /parents/terms/ --- Alias to terms for parent dashboard ---

@router.get("/terms/")
def list_parent_terms(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """List all terms for the tenant — parent portal alias."""
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        from app.models.term import Term
        from app.models.academic_year import AcademicYear
        rows = db.query(Term, AcademicYear.name).outerjoin(
            AcademicYear, and_(AcademicYear.id == Term.academic_year_id, AcademicYear.tenant_id == tenant_id),
        ).filter(Term.tenant_id == tenant_id).order_by(Term.start_date, Term.id).all()
        return [{
            "id": str(term.id), "name": term.name, "start_date": term.start_date,
            "end_date": term.end_date, "academic_year_id": str(term.academic_year_id),
            "sequence_number": term.sequence_number, "is_active": term.is_active,
            "created_at": term.created_at, "updated_at": term.updated_at,
            "academic_year": {"name": year_name} if year_name else None,
        } for term, year_name in rows]
    except SQLAlchemyError as exc:
        logger.error("Parent term lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Impossible de charger les périodes pour le moment")


# --- GET /parents/risk-scores/ --- Student risk scores for parent dashboard ---

@router.get("/risk-scores/")
def get_risk_scores(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Retrieve risk scores for the parent's children."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    if not user_id or not tenant_id:
        return []

    # Get children for this parent
    children = db.execute(text(
        "SELECT student_id FROM parent_students WHERE parent_id = :uid AND tenant_id = :tid"
    ), {"uid": user_id, "tid": tenant_id}).fetchall()
    if not children:
        return []

    child_ids = [str(c.student_id) for c in children]
    placeholders = ",".join([f":id{i}" for i in range(len(child_ids))])
    params = {f"id{i}": cid for i, cid in enumerate(child_ids)}
    params["tid"] = tenant_id

    rows = db.execute(text(
        f"SELECT * FROM student_risk_scores "
        f"WHERE tenant_id = :tid AND student_id IN ({placeholders}) "
        f"ORDER BY calculated_at DESC NULLS LAST"
    ), params).fetchall()
    return [dict(r._mapping) for r in rows]


# --- GET /parents/payment-schedules/ --- Alias to payment schedules ---

@router.get("/payment-schedules/")
def list_parent_payment_schedules(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    student_id: Optional[str] = Query(None),
    invoice_id: Optional[str] = Query(None),
    ps_status: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
):
    """List payment schedules — parent portal alias scoped to parent's children."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    if not tenant_id:
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "pages": 1}

    offset = (page - 1) * page_size
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": offset}

    # SECURITY FIX (institutional-readiness audit, 2026-09): this ownership
    # check previously only ran in the `if not student_id` branch below —
    # passing an explicit ?student_id= for any student in the tenant
    # skipped it entirely and returned that family's payment schedule
    # (amounts, due dates, status) regardless of caller, mirroring the
    # `parent_students` ownership check every other endpoint in this file
    # (e.g. create_parent_payment above) already applies before touching a
    # student_id.
    own_children = db.execute(text(
        "SELECT student_id FROM parent_students WHERE parent_id = :uid AND tenant_id = :tid"
    ), {"uid": user_id, "tid": tenant_id}).fetchall() if user_id else []
    own_child_ids = [str(c.student_id) for c in own_children]

    if student_id:
        if student_id not in own_child_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size, "pages": 1}
        child_ids = [student_id]
    else:
        if not own_child_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size, "pages": 1}
        child_ids = own_child_ids
    params["child_ids"] = child_ids

    extra_where = ""
    if params["child_ids"]:
        extra_where += " AND i.student_id = ANY(:child_ids)"
    if invoice_id:
        extra_where += " AND ps.invoice_id = :invoice_id"
        params["invoice_id"] = invoice_id
    if ps_status:
        extra_where += " AND ps.status = :ps_status"
        params["ps_status"] = ps_status

    sql = text(f"""
        SELECT ps.id, ps.tenant_id, ps.invoice_id, ps.installment_number,
               ps.amount, ps.due_date, ps.paid_date, ps.status, ps.notes,
               ps.created_at, ps.updated_at
        FROM payment_schedules ps
        LEFT JOIN invoices i ON ps.invoice_id = i.id
        WHERE ps.tenant_id = :tenant_id {extra_where}
        ORDER BY ps.installment_number ASC, ps.id
        LIMIT :limit OFFSET :offset
    """)
    rows = db.execute(sql, params).fetchall()

    count_sql = text(f"""
        SELECT COUNT(*) FROM payment_schedules ps
        LEFT JOIN invoices i ON ps.invoice_id = i.id
        WHERE ps.tenant_id = :tenant_id {extra_where}
    """)
    total = db.execute(
        count_sql,
        {k: v for k, v in params.items() if k not in ("limit", "offset")}
    ).scalar() or 0

    items = []
    for r in rows:
        items.append({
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
        })

    return {
        "items": items,
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(float(total or 0) / page_size) if total and total > 0 else 1,
    }


# --- GET /parents/family-account/ --- Solde de tous les enfants du parent connecté ---

@router.get("/family-account/")
def read_own_family_account(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:read")),
):
    """Toujours le compte de l'utilisateur connecté : aucun identifiant de famille n'est accepté."""
    from app.services.family_account import family_account

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return family_account(db, tenant_id, current_user["id"]) or {
        "parent_id": str(current_user["id"]), "children": [], "totals": []}


# --- POST /parents/payments/create/ --- Create payment for an invoice ---

ONLINE_METHODS = {"CINETPAY", "PAYTECH", "WAVE", "ORANGE_MONEY", "MOBILE_MONEY", "CARD", "STRIPE"}


class ParentPaymentCreate(BaseModel):
    invoice_id: str
    amount: Money = Field(..., gt=0, le=10_000_000)
    method: str = "CASH"
    reference: Optional[str] = None
    notes: Optional[str] = None
    # Online payment extras (sent by the frontend)
    invoiceNumber: Optional[str] = None
    studentName: Optional[str] = None
    tenantName: Optional[str] = None
    customerPhone: Optional[str] = None
    customerEmail: Optional[str] = None


@router.post("/payments/create/", status_code=status.HTTP_201_CREATED)
def create_parent_payment(
    body: ParentPaymentCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Parent creates or initiates a payment against an invoice.

    - CASH / BANK_TRANSFER  → recorded immediately as COMPLETED
    - CINETPAY / PAYTECH / WAVE / ORANGE_MONEY / MOBILE_MONEY → returns a redirect
      URL; marked PENDING until the operator confirms
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    if not tenant_id or not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Verify the invoice belongs to one of the parent's children
    children = db.execute(text(
        "SELECT student_id FROM parent_students WHERE parent_id = :uid AND tenant_id = :tid"
    ), {"uid": user_id, "tid": tenant_id}).fetchall()
    if not children:
        raise HTTPException(status_code=403, detail="No children linked")
    child_ids = [str(c.student_id) for c in children]

    inv = db.execute(text(
        "SELECT id, invoice_number, total_amount, paid_amount, status, student_id, currency "
        "FROM invoices WHERE id = :invoice_id AND tenant_id = :tenant_id"
    ), {"invoice_id": body.invoice_id, "tenant_id": tenant_id}).mappings().first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if str(inv["student_id"]) not in child_ids:
        raise HTTPException(status_code=403, detail="Invoice not linked to your children")
    if inv["status"] == "PAID":
        raise HTTPException(status_code=400, detail="Invoice is already fully paid")
    if inv["status"] == "CANCELLED":
        raise HTTPException(status_code=400, detail="Cette facture est annulée")

    outstanding = float(to_cents(inv["total_amount"]) - to_cents(inv["paid_amount"]))
    if body.amount > outstanding:
        raise HTTPException(status_code=400, detail="Le montant dépasse le reste à payer")

    method_upper = body.method.upper()
    is_online = method_upper in ONLINE_METHODS

    if method_upper in {"CARD", "STRIPE"}:
        raise HTTPException(
            status_code=400,
            detail="Le paiement par carte n'est pas configuré pour cet établissement.",
        )

    # ── Online payment via gateway ────────────────────────────────────────────
    if is_online and method_upper not in ("CARD", "STRIPE"):
        # Fetch tenant settings to get gateway credentials
        tenant_row = db.execute(text(
            "SELECT settings, slug FROM tenants WHERE id = :tid"
        ), {"tid": tenant_id}).mappings().first()
        tenant_settings: dict = {}
        if tenant_row and tenant_row["settings"]:
            raw = tenant_row["settings"]
            tenant_settings = raw if isinstance(raw, dict) else json.loads(raw)

        gateway = get_gateway(method_upper, tenant_settings)
        if not gateway:
            raise HTTPException(
                status_code=400,
                detail=f"La passerelle {method_upper} n'est pas configurée pour cet établissement."
            )

        # Build callback URLs
        backend_url = settings.BACKEND_URL or str(request.base_url).rstrip("/")
        # Retour dans l'application (page Factures du parent), comme pour le
        # personnel : l'ancienne route API /parents/payments/return/ exige un
        # jeton que la redirection du navigateur ne porte pas (réponse 401).
        tenant_slug = str((tenant_row or {}).get("slug") or "")
        return_url = (
            f"{settings.FRONTEND_URL.rstrip('/')}/{quote(tenant_slug, safe='')}/parent/invoices"
            f"?payment=processing&invoice_id={quote(str(inv['id']), safe='')}"
        )
        gateway_name = gateway.provider
        notify_url = f"{backend_url}/api/v1/parents/payments/webhook/{gateway.webhook_path}/"

        invoice_number = body.invoiceNumber or str(inv["invoice_number"] or body.invoice_id)
        # Réservation durable avant l'appel opérateur (P0 Mobile Money) : une
        # seule initiation active par facture, issue incertaine conservée.
        outcome = initiate_mobile_money(
            db, gateway=gateway, provider=gateway_name, tenant_id=tenant_id, user_id=user_id,
            invoice_id=str(inv["id"]), student_id=str(inv["student_id"]), amount=body.amount,
            currency=str(inv["currency"] or tenant_settings.get("currency", "GNF")),
            idempotency_key=idempotency_key_from(request),
            gateway_kwargs={
                "invoice_number": invoice_number,
                "student_name": body.studentName or "",
                "tenant_name": body.tenantName or "",
                "return_url": return_url,
                "notify_url": notify_url,
                "customer_phone": body.customerPhone,
                "customer_email": body.customerEmail,
            },
        )
        initiation = outcome.initiation
        if not outcome.replayed:
            log_audit(db, user_id=user_id, tenant_id=tenant_id,
                      action="INITIATE_PAYMENT", resource_type="PAYMENT",
                      resource_id=str(initiation.payment_id),
                      details={"invoice_id": body.invoice_id, "method": method_upper,
                               "reference": initiation.transaction_id, "amount": body.amount})
            db.commit()

        return {
            "url": initiation.payment_url,
            "status": "pending",
            "reference": initiation.transaction_id,
            "gateway_ref": initiation.gateway_ref,
            "method": method_upper,
            "replayed": outcome.replayed,
        }

    # ── Direct payment (CASH / BANK_TRANSFER) ────────────────────────────────
    if method_upper not in {"CASH", "BANK_TRANSFER"}:
        raise HTTPException(status_code=400, detail="Méthode de paiement non prise en charge")
    # F1 (recette B6, P0) : un encaissement en espèces ou par virement est
    # enregistré directement COMPLETED et crédite la facture. Un parent
    # pouvait donc solder lui-même la facture de son enfant par un simple
    # appel d'API, sans payer ni validation. Seul le personnel habilité à
    # encaisser (payments:write) peut enregistrer ce type de paiement ; un
    # parent paie en ligne (Mobile Money), confirmé par le webhook signé.
    if not user_has_permission(current_user, "payments:write"):
        raise HTTPException(status_code=403, detail=(
            "Les paiements en espèces ou par virement sont enregistrés par l'établissement. "
            "Utilisez le paiement Mobile Money en ligne."
        ))

    reference = body.reference or f"PAY-{secrets.token_hex(6).upper()}"

    try:
        payment_id = db.execute(text("""
            INSERT INTO payments
                (id, tenant_id, student_id, invoice_id, amount, currency,
                 payment_method, reference, notes, status, payment_date,
                 created_at, updated_at)
            VALUES
                (:id, :tenant_id, :student_id, :invoice_id, :amount, :currency,
                 :method, :reference, :notes, 'COMPLETED', CURRENT_DATE,
                 NOW(), NOW())
            RETURNING id
        """), {
            "id": str(uuid.uuid4()),
            "tenant_id": tenant_id,
            "student_id": str(inv["student_id"]),
            "invoice_id": body.invoice_id,
            "amount": body.amount,
            "currency": str(inv["currency"] or "GNF"),
            "method": method_upper,
            "reference": reference,
            "notes": body.notes,
        }).scalar()

        # Incrément calculé par la base (deux encaissements simultanés
        # s'additionnent, F2).
        credited = _credit_invoice_atomically(
            db, invoice_id=body.invoice_id, tenant_id=tenant_id, amount=body.amount,
        )
        if credited is None:
            raise ValueError("invoice cancelled or amount above its outstanding balance")
        new_paid, new_status = credited

        log_audit(db, user_id=user_id, tenant_id=tenant_id,
                  action="REGISTER_PAYMENT", resource_type="PAYMENT",
                  resource_id=str(payment_id),
                  details={"invoice_id": body.invoice_id, "amount": body.amount, "method": method_upper})
        db.commit()
        return {"id": str(payment_id), "reference": reference,
                "status": new_status, "paid_amount": new_paid}
    except Exception as e:
        db.rollback()
        logger.error("Failed to create payment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")


# ─── Payment webhooks (gateway callbacks) ─────────────────────────────────────

def _gateway_amount_matches(expected: float, received: float) -> bool:
    """Reject empty, partial or altered gateway confirmations."""
    if expected <= 0 or received <= 0:
        return False
    return abs(expected - received) <= 0.01


# Requêtes fixes (aucune interpolation) : SQLite ne connaît pas FOR UPDATE.
_PENDING_PAYMENT_SQL = text("""
    SELECT p.id, p.invoice_id, p.tenant_id, p.amount, p.currency
    FROM payments p
    WHERE p.reference = :ref AND p.status = 'PENDING'
    LIMIT 1
""")
_PENDING_PAYMENT_FOR_UPDATE_SQL = text("""
    SELECT p.id, p.invoice_id, p.tenant_id, p.amount, p.currency
    FROM payments p
    WHERE p.reference = :ref AND p.status = 'PENDING'
    LIMIT 1
    FOR UPDATE
""")


def _credit_invoice_atomically(db: Session, *, invoice_id: str, tenant_id: str, amount: float):
    """Ajoute `amount` au montant payé de la facture EN UNE SEULE requête : la
    base calcule l'incrément et le statut sur la valeur courante, sous le
    verrou de ligne de l'UPDATE. Deux encaissements simultanés s'additionnent
    au lieu de s'écraser (F2). Renvoie (paid_amount, status), ou None si la
    facture est introuvable, annulée, ou si le montant dépasse son solde
    (PAY-OVER-01)."""
    row = db.execute(text("""
        UPDATE invoices
           SET paid_amount = COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC),
               status = CASE
                   WHEN COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC) >= total_amount THEN 'PAID'
                   WHEN COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC) > 0 THEN 'PARTIAL'
                   ELSE status END,
               updated_at = NOW()
         WHERE id = :id AND tenant_id = :tid
           AND status <> 'CANCELLED'
           AND COALESCE(paid_amount, 0) + CAST(:amount AS NUMERIC) <= total_amount + 0.01
     RETURNING paid_amount, status
    """), {"amount": amount, "id": invoice_id, "tid": tenant_id}).mappings().first()
    return (float(row["paid_amount"]), str(row["status"])) if row else None


def _confirm_gateway_payment(
    db: Session, transaction_id: str, amount: float, tenant_id_hint: Optional[str] = None,
    currency: Optional[str] = None,
):
    """
    Shared logic: find the pending payment by reference and mark it COMPLETED,
    then update the invoice accordingly.

    F2 (recette B6) : le paiement était lu sans verrou puis passé en
    COMPLETED sans condition, et la facture recalculée par lecture-écriture.
    Deux confirmations simultanées (plusieurs workers) faisaient perdre un
    paiement du solde de la facture. Désormais : paiement verrouillé
    (PostgreSQL), passage PENDING → COMPLETED conditionnel, incrément de la
    facture calculé par la base.
    """
    payment = db.execute(
        _PENDING_PAYMENT_SQL if settings.is_sqlite else _PENDING_PAYMENT_FOR_UPDATE_SQL,
        {"ref": transaction_id},
    ).mappings().first()

    if not payment:
        logger.warning("Webhook: no pending payment found for ref %s", transaction_id)
        return False

    tenant_id = str(payment["tenant_id"])
    invoice_id = str(payment["invoice_id"])
    pay_amount = float(payment["amount"])

    if tenant_id_hint and tenant_id != str(tenant_id_hint):
        logger.warning("Webhook tenant mismatch for ref %s", transaction_id)
        return False
    if currency and currency != str(payment["currency"] or "GNF").upper():
        logger.warning("Webhook currency mismatch for ref %s", transaction_id)
        return False
    if not _gateway_amount_matches(pay_amount, float(amount or 0)):
        logger.warning(
            "Webhook amount mismatch for ref %s: expected=%s received=%s",
            transaction_id,
            pay_amount,
            amount,
        )
        return False

    completed = db.execute(text(
        "UPDATE payments SET status = 'COMPLETED', updated_at = NOW() "
        "WHERE id = :pid AND status = 'PENDING'"
    ), {"pid": str(payment["id"])})
    if completed.rowcount != 1:
        # Déjà confirmé par une notification concurrente : rien à créditer.
        logger.info("Webhook: payment %s already confirmed", transaction_id)
        return False

    if _credit_invoice_atomically(db, invoice_id=invoice_id, tenant_id=tenant_id, amount=pay_amount) is None:
        # Argent reçu mais non imputable : le paiement reste PENDING et
        # l'alerte demande un traitement manuel. Jamais de crédit forcé.
        logger.error("Webhook: invoice %s cannot be credited (missing, cancelled or above balance)", invoice_id)
        db.rollback()
        return False
    return True


def _resolve_payment_tenant(db: Session, reference: str):
    """Find which tenant owns payment `reference` and enter its RLS context.

    Payment webhooks are middleware-exempt (the gateway has no JWT), so they
    start with no tenant context: under the restricted runtime role
    (NOBYPASSRLS) a plain lookup on the strict `payments` table found
    nothing and every IPN was logged "no matching payment reference" —
    no Mobile Money payment could ever be confirmed (incident 2026-10-07).
    The owning tenant is resolved in ONE indexed lookup by the SECURITY
    DEFINER function `resolve_payment_tenant()` (migration 20261007_0001,
    returns the tenant_id only) — constant cost whatever the number of
    tenants, so an unauthenticated caller cannot make the database scan
    every tenant per request. Then the rest of the webhook — gateway
    verification, confirmation, invoice update — runs strictly under the
    owning tenant's context. Returns {"tenant_id": ...} or None.
    """
    if settings.is_sqlite:
        # No RLS on SQLite (dev/test): a plain lookup sees every row.
        tenant_id = db.execute(
            text("SELECT p.tenant_id FROM payments p WHERE p.reference = :ref LIMIT 1"), {"ref": reference}
        ).scalar()
    else:
        tenant_id = db.execute(text("SELECT public.resolve_payment_tenant(:ref)"), {"ref": reference}).scalar()
    if tenant_id is None:
        return None
    enter_tenant_context_or_404(db, tenant_id)
    return {"tenant_id": tenant_id}


async def _read_webhook_payload(request: Request) -> dict:
    """Corps JSON ou formulaire ; tout autre contenu donne {} (ignoré)."""
    try:
        payload = await request.json()
    except ValueError:
        payload = dict(await request.form())
    return payload if isinstance(payload, dict) else {}


def _webhook_reference(payload: dict, *fields: str) -> str:
    for field in fields:
        value = payload.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _tenant_gateway_settings(db: Session, tenant_id: str) -> dict:
    raw = db.execute(text("SELECT settings FROM tenants WHERE id = :tid"), {"tid": tenant_id}).scalar()
    if not raw:
        return {}
    return raw if isinstance(raw, dict) else json.loads(raw)


# Motif commun aux refus après encaissement ; la relance (LOT-05) ne relit plus
# un paiement qui le porte.
UNALLOCATED_REASON = "paiement encaissé non imputé"
_MANUAL_PAYMENT_REASON = (
    f"{UNALLOCATED_REASON} : un encaissement a été saisi sur la facture depuis, vérification manuelle requise"
)
_LOCK_PENDING_INVOICE_SQL = text("""
    SELECT i.id FROM invoices i
     WHERE i.id = (SELECT p.invoice_id FROM payments p WHERE p.reference = :ref AND p.status = 'PENDING')
       FOR UPDATE
""")
# Les références des opérateurs (CP-/PT-/WV-/OM- et 16 caractères) ne sont pas des saisies.
_MANUAL_PAYMENT_SQL = text("""
    SELECT 1 FROM payments p
      JOIN payments m ON m.tenant_id = p.tenant_id AND m.invoice_id = p.invoice_id
     WHERE p.reference = :ref AND p.status = 'PENDING'
       AND m.status = 'COMPLETED' AND m.created_at >= p.created_at
       AND COALESCE(m.reference, '') NOT LIKE :cinetpay AND COALESCE(m.reference, '') NOT LIKE :paytech
       AND COALESCE(m.reference, '') NOT LIKE :wave AND COALESCE(m.reference, '') NOT LIKE :orange_money
     LIMIT 1
""")


def _manual_payment_since(db: Session, transaction_id: str) -> bool:
    """Le personnel a-t-il encaissé sur la facture depuis l'ouverture de ce
    paiement ? Paiement puis facture restent verrouillés : aucune saisie ne peut
    s'intercaler avant le crédit (SQLite : pas de verrou de ligne)."""
    if not settings.is_sqlite:
        if db.execute(_PENDING_PAYMENT_FOR_UPDATE_SQL, {"ref": transaction_id}).first() is None:
            return False
        db.execute(_LOCK_PENDING_INVOICE_SQL, {"ref": transaction_id})
    return db.execute(_MANUAL_PAYMENT_SQL, {
        "ref": transaction_id, "cinetpay": "CP-" + "_" * 16, "paytech": "PT-" + "_" * 16,
        "wave": "WV-" + "_" * 16, "orange_money": "OM-" + "_" * 16,
    }).first() is not None


def _settle_gateway_payment(
    db: Session, background_tasks: BackgroundTasks, *, gateway: str, tenant_id: str,
    transaction_id: str, amount: Optional[float], currency: Optional[str] = None,
) -> dict:
    """Crédite un paiement confirmé par l'opérateur, ou explique pourquoi non."""
    if _manual_payment_since(db, transaction_id):
        # Peut-être ce même argent, saisi à la main : le paiement reste PENDING.
        # Alerte unique : les opérateurs renvoient leurs notifications. Le
        # verrou du paiement, tenu jusqu'au commit du journal, évite un doublon.
        known = db.query(PaymentWebhookEvent.id).filter(
            PaymentWebhookEvent.tenant_id == tenant_id, PaymentWebhookEvent.transaction_id == transaction_id,
            PaymentWebhookEvent.outcome == "rejected", PaymentWebhookEvent.reason == _MANUAL_PAYMENT_REASON,
        ).first()
        _log_webhook_event(
            db, tenant_id=tenant_id, gateway=gateway, transaction_id=transaction_id,
            outcome="processed" if known else "rejected",
            reason="already flagged for manual review" if known else _MANUAL_PAYMENT_REASON,
            background_tasks=background_tasks,
        )
        return {"status": "processed"}

    if _confirm_gateway_payment(db, transaction_id, amount or 0, tenant_id, currency):
        db.commit()
        logger.info("%s payment confirmed: %s", gateway, transaction_id)
        _log_webhook_event(db, tenant_id=tenant_id, gateway=gateway, transaction_id=transaction_id,
                           outcome="confirmed", reason=None)
        return {"status": "ok"}

    db.rollback()
    still_pending = db.execute(_PENDING_PAYMENT_SQL, {"ref": transaction_id}).first() is not None
    if still_pending:
        # L'opérateur a encaissé, la facture n'est pas créditée : alerte.
        _log_webhook_event(
            db, tenant_id=tenant_id, gateway=gateway, transaction_id=transaction_id, outcome="rejected",
            reason=f"{UNALLOCATED_REASON} (montant, devise, facture annulée ou solde dépassé) : "
                   "rapprochement manuel requis",
            background_tasks=background_tasks,
        )
    else:
        _log_webhook_event(db, tenant_id=tenant_id, gateway=gateway, transaction_id=transaction_id,
                           outcome="processed", reason="already settled")
    return {"status": "processed"}


@router.post("/payments/webhook/cinetpay/")
async def cinetpay_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """
    CinetPay IPN (Instant Payment Notification) webhook.
    No auth required — status and amount come only from CinetPay's /check
    endpoint, never from the notification body. Runs in a threadpool: the
    HTTP call to CinetPay must not block the API event loop (PAY-BLOCK-01).
    """
    payload = await _read_webhook_payload(request)
    return await run_in_threadpool(
        _process_cinetpay, db, background_tasks, payload, {"x-token": request.headers.get("x-token")},
    )


def _process_cinetpay(db: Session, background_tasks: BackgroundTasks, payload: dict, headers: dict) -> dict:
    transaction_id = _webhook_reference(payload, "cpm_trans_id", "transaction_id")
    # Contenu complet non journalisé : il peut contenir nom et téléphone du payeur.
    logger.info("CinetPay webhook received (ref=%s)", transaction_id)
    if not transaction_id:
        _log_webhook_event(db, tenant_id=None, gateway="cinetpay", transaction_id=None,
                           outcome="ignored", reason="no transaction_id in payload")
        return {"status": "ignored", "reason": "no transaction_id"}

    payment_row = _resolve_payment_tenant(db, transaction_id)
    if not payment_row:
        _log_webhook_event(db, tenant_id=None, gateway="cinetpay", transaction_id=transaction_id,
                           outcome="ignored", reason="no matching payment reference")
        return {"status": "processed"}

    tenant_id = str(payment_row["tenant_id"])
    tenant_settings = _tenant_gateway_settings(db, tenant_id)
    api_key = tenant_settings.get("cinetPayApiKey", "")
    site_id = tenant_settings.get("cinetPaySiteId", "")
    if not (api_key and site_id):
        _log_webhook_event(db, tenant_id=tenant_id, gateway="cinetpay", transaction_id=transaction_id,
                           outcome="ignored", reason="gateway not configured for tenant")
        return {"status": "processed"}

    gw = CinetPayGateway(api_key=api_key, site_id=site_id, secret_key=tenant_settings.get("cinetPaySecretKey", ""))
    if not gw.verify_webhook(payload, headers):
        logger.warning("CinetPay webhook verification failed for %s", transaction_id)
        _log_webhook_event(db, tenant_id=tenant_id, gateway="cinetpay", transaction_id=transaction_id,
                           outcome="rejected", reason="verification failed",
                           background_tasks=background_tasks)
        return {"status": "rejected", "reason": "verification failed"}

    try:
        check = gw.check_transaction(transaction_id)
    except GatewayUnavailable as exc:
        # 503 : CinetPay pourra renvoyer la notification. Un 200 ferait perdre
        # un paiement réellement encaissé (PAY-RECON-01).
        logger.error("CinetPay check unavailable for %s: %s", transaction_id, exc)
        _log_webhook_event(db, tenant_id=tenant_id, gateway="cinetpay", transaction_id=transaction_id,
                           outcome="error", reason=str(exc))
        raise HTTPException(status_code=503, detail="Vérification du paiement momentanément impossible")

    if check.status != "COMPLETED":
        _log_webhook_event(db, tenant_id=tenant_id, gateway="cinetpay", transaction_id=transaction_id,
                           outcome="processed", reason=f"status={check.status}")
        return {"status": "processed"}
    return _settle_gateway_payment(
        db, background_tasks, gateway="cinetpay", tenant_id=tenant_id, transaction_id=transaction_id,
        # Devise absente de /check : refusée, jamais supposée.
        amount=check.amount, currency=check.currency or "?",
    )


@router.post("/payments/webhook/paytech/")
async def paytech_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """PayTech IPN webhook."""
    payload = await _read_webhook_payload(request)
    return await run_in_threadpool(_process_paytech, db, background_tasks, payload)


def _process_paytech(db: Session, background_tasks: BackgroundTasks, payload: dict) -> dict:
    transaction_id = _webhook_reference(payload, "ref_command")
    # Contenu complet non journalisé : il peut contenir nom et téléphone du payeur.
    logger.info("PayTech webhook received (ref=%s)", transaction_id)
    if not transaction_id:
        _log_webhook_event(db, tenant_id=None, gateway="paytech", transaction_id=None,
                           outcome="ignored", reason="no transaction_id in payload")
        return {"status": "ignored"}

    payment_row = _resolve_payment_tenant(db, transaction_id)
    if not payment_row:
        _log_webhook_event(db, tenant_id=None, gateway="paytech", transaction_id=transaction_id,
                           outcome="ignored", reason="no matching payment reference")
        return {"status": "processed"}

    tenant_id = str(payment_row["tenant_id"])
    tenant_settings = _tenant_gateway_settings(db, tenant_id)
    api_key = tenant_settings.get("paytechApiKey", "")
    secret_key = tenant_settings.get("paytechSecretKey", "")
    if not (api_key and secret_key):
        _log_webhook_event(db, tenant_id=tenant_id, gateway="paytech", transaction_id=transaction_id,
                           outcome="ignored", reason="gateway not configured for tenant")
        return {"status": "processed"}

    gw = PayTechGateway(api_key=api_key, secret_key=secret_key)
    signed_amount = gw.verified_amount(payload)
    if signed_amount is None:
        _log_webhook_event(db, tenant_id=tenant_id, gateway="paytech", transaction_id=transaction_id,
                           outcome="rejected", reason="verification failed",
                           background_tasks=background_tasks)
        return {"status": "processed"}

    pay_status = gw.parse_webhook_status(payload)
    if pay_status != "COMPLETED":
        _log_webhook_event(db, tenant_id=tenant_id, gateway="paytech", transaction_id=transaction_id,
                           outcome="processed", reason=f"status={pay_status}")
        return {"status": "processed"}
    # Montant couvert par la signature, comparé au paiement attendu.
    return _settle_gateway_payment(
        db, background_tasks, gateway="paytech", tenant_id=tenant_id,
        transaction_id=transaction_id, amount=signed_amount,
    )


# ─── Wave (connexion directe) ─────────────────────────────────────────────────

@router.post("/payments/webhook/wave/")
async def wave_webhook(request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Webhook Wave Checkout. Corps brut signé (`Wave-Signature`) : il est lu
    tel quel, avant tout décodage, pour que la signature porte sur les octets
    réellement reçus."""
    raw_body = await request.body()
    return await run_in_threadpool(
        _process_wave, db, background_tasks, raw_body, request.headers.get("wave-signature"),
    )


def _process_wave(db: Session, background_tasks: BackgroundTasks, raw_body: bytes,
                  signature: Optional[str]) -> dict:
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (UnicodeDecodeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    # Référence lue avant la signature pour trouver l'établissement (et donc son
    # secret) ; rien d'autre n'est utilisé tant que la signature n'est pas valide.
    transaction_id, state, amount, currency = WaveGateway.parse_event(payload)
    logger.info("Wave webhook received (ref=%s)", transaction_id)
    if not transaction_id:
        _log_webhook_event(db, tenant_id=None, gateway="wave", transaction_id=None,
                           outcome="ignored", reason="no client_reference in payload")
        return {"status": "ignored"}

    payment_row = _resolve_payment_tenant(db, transaction_id)
    if not payment_row:
        _log_webhook_event(db, tenant_id=None, gateway="wave", transaction_id=transaction_id,
                           outcome="ignored", reason="no matching payment reference")
        return {"status": "processed"}

    tenant_id = str(payment_row["tenant_id"])
    tenant_settings = _tenant_gateway_settings(db, tenant_id)
    api_key = tenant_settings.get("waveApiKey", "")
    webhook_secret = tenant_settings.get("waveWebhookSecret", "")
    if not (api_key and webhook_secret):
        _log_webhook_event(db, tenant_id=tenant_id, gateway="wave", transaction_id=transaction_id,
                           outcome="ignored", reason="gateway not configured for tenant")
        return {"status": "processed"}

    gw = WaveGateway(api_key=api_key, webhook_secret=webhook_secret)
    if not gw.verify_signature(raw_body, signature):
        logger.warning("Wave webhook signature verification failed for %s", transaction_id)
        _log_webhook_event(db, tenant_id=tenant_id, gateway="wave", transaction_id=transaction_id,
                           outcome="rejected", reason="verification failed",
                           background_tasks=background_tasks)
        return {"status": "rejected", "reason": "verification failed"}

    if state != "COMPLETED":
        _log_webhook_event(db, tenant_id=tenant_id, gateway="wave", transaction_id=transaction_id,
                           outcome="processed", reason=f"status={state}")
        return {"status": "processed"}
    # Montant et devise couverts par la signature, comparés au paiement attendu.
    return _settle_gateway_payment(
        db, background_tasks, gateway="wave", tenant_id=tenant_id, transaction_id=transaction_id,
        amount=amount, currency=currency or "?",
    )


# ─── Orange Money (connexion directe) ─────────────────────────────────────────

_PENDING_GATEWAY_TOKEN_SQL = text("""
    SELECT p.amount, p.currency, p.transaction_id FROM payments p
     WHERE p.reference = :ref AND p.tenant_id = :tid AND p.status = 'PENDING'
     LIMIT 1
""")


@router.post("/payments/webhook/orange-money/")
async def orange_money_webhook(
    request: Request, background_tasks: BackgroundTasks, ref: Optional[str] = Query(None, max_length=64),
    db: Session = Depends(get_db),
):
    """Notification Orange Money Web Payment : simple déclencheur. Le statut
    est relu chez Orange (transactionstatus) ; le corps reçu n'est jamais cru.
    Appel HTTP sortant : exécuté hors de la boucle d'événements."""
    payload = await _read_webhook_payload(request)
    return await run_in_threadpool(_process_orange_money, db, background_tasks, (ref or "").strip(), payload)


def _process_orange_money(db: Session, background_tasks: BackgroundTasks, transaction_id: str,
                          payload: dict) -> dict:
    logger.info("Orange Money webhook received (ref=%s, status=%s)",
                transaction_id, str(payload.get("status") or "")[:20])
    if not transaction_id:
        _log_webhook_event(db, tenant_id=None, gateway="orange_money", transaction_id=None,
                           outcome="ignored", reason="no ref in notification URL")
        return {"status": "ignored"}

    payment_row = _resolve_payment_tenant(db, transaction_id)
    if not payment_row:
        _log_webhook_event(db, tenant_id=None, gateway="orange_money", transaction_id=transaction_id,
                           outcome="ignored", reason="no matching payment reference")
        return {"status": "processed"}

    tenant_id = str(payment_row["tenant_id"])
    tenant_settings = _tenant_gateway_settings(db, tenant_id)
    try:
        gw = OrangeMoneyGateway(
            client_id=tenant_settings.get("orangeMoneyClientId", ""),
            client_secret=tenant_settings.get("orangeMoneyClientSecret", ""),
            merchant_key=tenant_settings.get("orangeMoneyMerchantKey", ""),
            country=tenant_settings.get("orangeMoneyCountry", ""),
        )
    except ValueError:
        _log_webhook_event(db, tenant_id=tenant_id, gateway="orange_money", transaction_id=transaction_id,
                           outcome="ignored", reason="gateway not configured for tenant")
        return {"status": "processed"}

    pending = db.execute(_PENDING_GATEWAY_TOKEN_SQL, {"ref": transaction_id, "tid": tenant_id}).mappings().first()
    if not pending:
        _log_webhook_event(db, tenant_id=tenant_id, gateway="orange_money", transaction_id=transaction_id,
                           outcome="processed", reason="already settled")
        return {"status": "processed"}
    # Aucune transaction (ni verrou) gardée pendant l'appel à Orange.
    db.rollback()

    try:
        check = gw.check_transaction(transaction_id, float(pending["amount"]), str(pending["transaction_id"] or ""))
    except GatewayUnavailable as exc:
        # 503 : Orange pourra renvoyer la notification.
        logger.error("Orange Money check unavailable for %s: %s", transaction_id, exc)
        _log_webhook_event(db, tenant_id=tenant_id, gateway="orange_money", transaction_id=transaction_id,
                           outcome="error", reason=str(exc))
        raise HTTPException(status_code=503, detail="Vérification du paiement momentanément impossible")

    if check.status != "COMPLETED":
        _log_webhook_event(db, tenant_id=tenant_id, gateway="orange_money", transaction_id=transaction_id,
                           outcome="processed", reason=f"status={check.status}")
        return {"status": "processed"}
    enter_tenant_context_or_404(db, tenant_id)
    return _settle_gateway_payment(
        db, background_tasks, gateway="orange_money", tenant_id=tenant_id, transaction_id=transaction_id,
        amount=check.amount, currency=str(pending["currency"] or "GNF").upper(),
    )


@router.get("/payments/return/")
def payment_return(
    invoice_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Return URL after gateway redirect.
    The parent is sent back here after paying on the gateway page.
    We redirect them to the invoices page — the webhook handles status update.
    """
    # In production this would redirect to the frontend
    return {
        "message": "Paiement en cours de traitement. Vérifiez votre espace dans quelques instants.",
        "invoice_id": invoice_id,
    }


# --- Notes et bulletins du portail parent ---

def _parent_student_ids(db: Session, *, tenant_id: str, user_id: str) -> set[str]:
    from app.models.student import Student
    return {str(row[0]) for row in db.query(ParentStudentModel.student_id).join(
        Student, and_(Student.id == ParentStudentModel.student_id, Student.tenant_id == tenant_id),
    ).filter(ParentStudentModel.tenant_id == tenant_id, ParentStudentModel.parent_id == user_id).all()}


@router.get("/grades/")
def list_parent_grades(
    request: Request,
    student_id: Optional[UUID] = None,
    term_id: Optional[UUID] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("grades:read")),
):
    """Notes paginées de ses enfants avec les métadonnées réellement affichées."""
    from app.models.grade import Grade
    from app.models.assessment import Assessment
    from app.models.subject import Subject
    from app.models.student import Student
    from app.models.term import Term
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        allowed = _parent_student_ids(db, tenant_id=tenant_id, user_id=current_user["id"])
        if student_id and str(student_id) not in allowed:
            raise HTTPException(status_code=404, detail="Élève introuvable")
        if term_id and not db.query(Term.id).filter(Term.id == term_id, Term.tenant_id == tenant_id).first():
            raise HTTPException(status_code=404, detail="Période introuvable")
        selected = [str(student_id)] if student_id else list(allowed)
        query = db.query(Grade, Assessment, Subject, Student, Term).join(
            Assessment, and_(Assessment.id == Grade.assessment_id, Assessment.tenant_id == tenant_id),
        ).join(Student, and_(Student.id == Grade.student_id, Student.tenant_id == tenant_id)).outerjoin(
            Subject, and_(Subject.id == Assessment.subject_id, Subject.tenant_id == tenant_id),
        ).outerjoin(Term, and_(Term.id == Assessment.term_id, Term.tenant_id == tenant_id)).filter(
            Grade.tenant_id == tenant_id, Grade.student_id.in_(selected),
        )
        if term_id:
            query = query.filter(Assessment.term_id == term_id)
        total = query.count()
        rows = query.order_by(Grade.created_at.desc(), Grade.id).offset((page - 1) * page_size).limit(page_size).all()
        items = [{
            "id": str(grade.id), "student_id": str(grade.student_id),
            "score": grade.score, "max_score": grade.max_score, "coefficient": grade.coefficient,
            "created_at": grade.created_at,
            "students": {"id": str(student.id), "first_name": student.first_name, "last_name": student.last_name},
            "assessments": {
                "id": str(assessment.id), "name": assessment.name, "date": assessment.date,
                "max_score": assessment.max_score,
                "term_id": str(assessment.term_id) if assessment.term_id else None,
                "subjects": {"id": str(subject.id) if subject else None,
                             "name": subject.name if subject else "Matière inconnue",
                             "coefficient": subject.coefficient if subject else 1},
                "terms": {"id": str(period.id), "name": period.name} if period else None,
            },
        } for grade, assessment, subject, student, period in rows]
        return {"items": items, "total": total, "page": page, "page_size": page_size,
                "pages": max(1, math.ceil(total / page_size))}
    except SQLAlchemyError as exc:
        logger.error("Parent grade lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Impossible de charger les notes pour le moment")


class ReportCardGenerateRequest(BaseModel):
    student_id: UUID
    term_id: UUID


@router.post("/report-cards/generate/", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def generate_report_card(
    request: Request,
    body: ReportCardGenerateRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("grades:read")),
):
    """PDF commun aux bulletins scolaires ; aucun calcul transmis par le client."""
    from app.models.term import Term
    from app.models.enrollment import Enrollment
    from app.models.classroom import Classroom
    from app.api.v1.endpoints.operational import school_life
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        allowed = _parent_student_ids(db, tenant_id=tenant_id, user_id=current_user["id"])
        if str(body.student_id) not in allowed:
            raise HTTPException(status_code=403, detail="Cet élève n'est pas rattaché à votre compte")
        period = db.query(Term).filter(Term.id == body.term_id, Term.tenant_id == tenant_id).first()
        if not period:
            raise HTTPException(status_code=404, detail="Période introuvable")
        classrooms = db.query(Enrollment.class_id).join(
            Classroom, and_(Classroom.id == Enrollment.class_id, Classroom.tenant_id == tenant_id),
        ).filter(Enrollment.tenant_id == tenant_id, Enrollment.student_id == body.student_id,
                 Enrollment.academic_year_id == period.academic_year_id,
                 or_(Classroom.academic_year_id == period.academic_year_id, Classroom.academic_year_id.is_(None)),
                 Enrollment.status == "ACTIVE").distinct().limit(2).all()
        if not classrooms:
            raise HTTPException(status_code=404, detail="Aucune inscription active pour l'année de cette période")
        if len(classrooms) != 1:
            raise HTTPException(status_code=409, detail="Plusieurs classes correspondent à cette période ; contactez l'établissement")
        return school_life.generate_report_card_pdf(
            request=request,
            body=school_life.SmartReportCardRequest(student_id=str(body.student_id), term_id=str(body.term_id),
                                                   classroom_id=str(classrooms[0][0])),
            db=db, current_user=current_user,
        )
    except SQLAlchemyError as exc:
        logger.error("Parent report card lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Impossible de générer le bulletin pour le moment")


class TranscriptGenerateRequest(BaseModel):
    student_id: UUID


def _document_value(value: Any) -> str:
    """Escape every database value before inserting it in official HTML."""
    if value is None:
        return "—"
    return html.escape(str(value))


def _document_number(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return _document_value(value)


def _render_parent_transcript_pdf(*, tenant: Any, academic_years: List[dict]) -> bytes:
    """Render server-computed transcript years to one archival PDF."""
    from weasyprint import HTML
    from app.core.ssrf_protection import get_weasyprint_safe_url_fetcher

    student = academic_years[0]["student"]
    year_sections = []
    for year in academic_years:
        period_sections = []
        for period in year["periods"]:
            subject_rows = []
            for subject in period["subjects"]:
                decision = "Validée" if subject.get("passed") else "Non validée"
                subject_rows.append(
                    "<tr>"
                    f"<td>{_document_value(subject.get('subject_name'))}</td>"
                    f"<td>{_document_number(subject.get('coefficient'))}</td>"
                    f"<td>{_document_number(subject.get('average'))}</td>"
                    f"<td>{_document_number(subject.get('ects'))}</td>"
                    f"<td>{decision}</td>"
                    "</tr>"
                )
            if not subject_rows:
                subject_rows.append('<tr><td colspan="5" class="empty">Aucune note enregistrée</td></tr>')
            ects_average = period.get("term_average_ects_weighted")
            ects_summary = (
                f" · Moyenne pondérée ECTS : <strong>{_document_number(ects_average)}/20</strong>"
                if ects_average is not None else ""
            )
            period_sections.append(
                f"<h3>{_document_value(period.get('term_name'))}</h3>"
                '<table><thead><tr><th>Matière / UE</th><th>Coefficient</th>'
                '<th>Moyenne /20</th><th>ECTS</th><th>Décision</th></tr></thead>'
                f"<tbody>{''.join(subject_rows)}</tbody></table>"
                '<div class="period-summary">'
                f"Moyenne de la période : <strong>{_document_number(period.get('term_average'))}/20</strong>"
                f"{ects_summary}"
                "</div>"
            )
        annual_ects_average = year.get("annual_average_ects_weighted")
        annual_ects_summary = (
            f" · Moyenne annuelle pondérée ECTS : <strong>{_document_number(annual_ects_average)}/20</strong>"
            if annual_ects_average is not None else ""
        )
        year_sections.append(
            '<section class="year">'
            f"<h2>Année académique {_document_value(year.get('year_name'))}</h2>"
            '<div class="year-summary">'
            f"Moyenne annuelle : <strong>{_document_number(year.get('annual_average'))}/20</strong> · "
            f"ECTS acquis : <strong>{_document_number(year.get('ects_earned'))}/"
            f"{_document_number(year.get('ects_possible'))}</strong>"
            f"{annual_ects_summary}"
            "</div>"
            f"{''.join(period_sections)}"
            "</section>"
        )

    document = f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 18mm 14mm; @bottom-center {{ content: "Page " counter(page) " / " counter(pages); font-size: 8pt; color: #64748b; }} }}
body {{ font-family: Arial, sans-serif; color: #172033; font-size: 10pt; }}
header {{ border-bottom: 3px solid #1d4ed8; padding-bottom: 10px; margin-bottom: 16px; }}
h1 {{ color: #1d4ed8; font-size: 20pt; margin: 14px 0 4px; text-align: center; }}
h2 {{ color: #1e3a8a; font-size: 14pt; margin: 18px 0 8px; }}
h3 {{ font-size: 11pt; margin: 14px 0 6px; }}
.school {{ font-size: 15pt; font-weight: bold; }} .muted {{ color: #64748b; }}
.identity, .year-summary {{ background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; padding: 9px; margin: 9px 0; }}
.year {{ break-inside: avoid; }} table {{ width: 100%; border-collapse: collapse; margin-bottom: 6px; }}
th {{ background: #1e3a8a; color: white; text-align: left; }} th, td {{ border: 1px solid #cbd5e1; padding: 5px; }}
.empty {{ text-align: center; color: #64748b; }} .period-summary {{ text-align: right; margin-bottom: 10px; }}
</style></head><body>
<header><div class="school">{_document_value(tenant.name)}</div><div class="muted">{_document_value(tenant.address)}</div></header>
<h1>Relevé complet de notes</h1>
<div class="identity"><strong>{_document_value(student.get('first_name'))} {_document_value(student.get('last_name'))}</strong><br>
Matricule : {_document_value(student.get('registration_number'))}</div>
{''.join(year_sections)}
</body></html>"""
    return HTML(string=document, url_fetcher=get_weasyprint_safe_url_fetcher()).write_pdf()


@router.post("/transcript/generate/", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def generate_parent_transcript(
    request: Request,
    body: TranscriptGenerateRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("grades:read")),
):
    """Generate one authoritative PDF from all enrolled academic years.

    The client supplies only the child identifier. Years, periods, grades,
    coefficients, validation decisions and ECTS all come from the database.
    """
    from app.models.tenant import Tenant
    from app.models.academic_year import AcademicYear
    from app.models.enrollment import Enrollment
    from app.models.term import Term
    from app.api.v1.endpoints.academic import transcripts

    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        allowed = _parent_student_ids(db, tenant_id=tenant_id, user_id=current_user["id"])
        if str(body.student_id) not in allowed:
            raise HTTPException(status_code=403, detail="Cet élève n'est pas rattaché à votre compte")

        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        years = db.query(AcademicYear).join(
            Enrollment,
            and_(Enrollment.academic_year_id == AcademicYear.id, Enrollment.tenant_id == tenant_id),
        ).join(
            Term,
            and_(Term.academic_year_id == AcademicYear.id, Term.tenant_id == tenant_id),
        ).filter(
            AcademicYear.tenant_id == tenant_id,
            Enrollment.student_id == body.student_id,
        ).distinct().order_by(AcademicYear.start_date, AcademicYear.id).all()
        if not tenant or not years:
            raise HTTPException(status_code=404, detail="Aucun historique académique disponible")

        academic_years = []
        for year in years:
            data = transcripts.build_transcript_data(
                db=db,
                current_user=current_user,
                tenant_id=tenant_id,
                student_id=str(body.student_id),
                academic_year_id=str(year.id),
            )
            academic_years.append({**data, "year_name": year.name})

        pdf_bytes = _render_parent_transcript_pdf(tenant=tenant, academic_years=academic_years)
        student = academic_years[0]["student"]
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{student.get('last_name', '')}_{student.get('first_name', '')}").strip("_") or "eleve"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="Releve_notes_{safe_name}.pdf"'},
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Parent transcript lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Impossible de générer le relevé pour le moment")
    except Exception as exc:
        logger.error("Parent transcript rendering failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Impossible de générer le relevé")


# --- POST /parents/invoices/pdf/ --- Generate invoice PDF (stub) ---

@router.post("/invoices/pdf/")
def generate_invoice_pdf(
    request: Request,
    invoice_id: str = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Generate a PDF for an invoice (parent portal stub).
    Returns invoice data ready for client-side PDF generation."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    if not tenant_id or not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Verify invoice belongs to parent's child
    children = db.execute(text(
        "SELECT student_id FROM parent_students WHERE parent_id = :uid AND tenant_id = :tid"
    ), {"uid": user_id, "tid": tenant_id}).fetchall()
    child_ids = [str(c.student_id) for c in children]

    inv = db.execute(text("""
        SELECT i.*, s.first_name, s.last_name, s.registration_number, s.phone
        FROM invoices i
        LEFT JOIN students s ON s.id = i.student_id
        WHERE i.id = :invoice_id AND i.tenant_id = :tenant_id
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).mappings().first()

    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if str(inv["student_id"]) not in child_ids:
        raise HTTPException(status_code=403, detail="Invoice not linked to your children")

    # Get payment schedules for this invoice
    schedules = db.execute(text("""
        SELECT installment_number, amount, due_date, paid_date, status
        FROM payment_schedules
        WHERE invoice_id = :invoice_id AND tenant_id = :tenant_id
        ORDER BY installment_number
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).fetchall()

    # Get payments for this invoice
    payments = db.execute(text("""
        SELECT id, amount, payment_date, payment_method, reference
        FROM payments
        WHERE invoice_id = :invoice_id AND tenant_id = :tenant_id AND status = 'COMPLETED'
        ORDER BY payment_date DESC
    """), {"invoice_id": invoice_id, "tenant_id": tenant_id}).fetchall()

    def _clean(row):
        d = dict(row._mapping) if hasattr(row, '_mapping') else dict(row)
        for k, v in d.items():
            if isinstance(v, datetime):
                d[k] = v.isoformat()
        return d

    return {
        "invoice": _clean(inv),
        "schedules": [_clean(s) for s in schedules],
        "payments": [_clean(p) for p in payments],
        "generated_at": datetime.now().isoformat(),
        "message": "Invoice data ready for PDF generation",
    }


# --- Rendez-vous parents-enseignants, côté parent ---------------------------
# Logique métier : app/services/appointments.py. Réservé au rôle PARENT ; un
# parent ne voit, ne réserve et n'annule que pour lui-même et ses enfants.

def _require_parent(current_user: dict) -> str:
    if "PARENT" not in (current_user.get("roles") or []):
        raise HTTPException(status_code=403, detail="Réservé aux parents")
    return str(current_user.get("id"))


@router.get("/appointments/")
def list_parent_appointments(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("me:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
):
    """Rendez-vous du parent connecté (page paginée `items`)."""
    parent_id = _require_parent(current_user)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    items, total = appointments_svc.list_appointments(
        db, tenant_id, parent_id=parent_id, limit=page_size, offset=(page - 1) * page_size,
    )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, math.ceil(total / page_size)),
    }


class AppointmentCreate(BaseModel):
    slot_id: uuid.UUID
    student_id: uuid.UUID
    notes: Optional[str] = Field(None, max_length=2000)


@router.post("/appointments/", status_code=status.HTTP_201_CREATED)
def create_parent_appointment(
    request: Request,
    body: AppointmentCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("me:read")),
):
    """Réserve un créneau pour l'un de ses enfants. Avant : échec sur
    PostgreSQL à chaque appel (`:appointment_date::date` jamais lié), et
    enseignant / date / heure fournis par le client. Désormais tout vient du
    créneau, verrouillé pendant la réservation (pas de double réservation)."""
    parent_id = _require_parent(current_user)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    link = db.execute(
        text(
            "SELECT 1 FROM parent_students WHERE parent_id = :uid AND student_id = :sid AND tenant_id = :tid"
        ).bindparams(
            bindparam("uid", type_=GUID()), bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID()),
        ),
        {"uid": parent_id, "sid": str(body.student_id), "tid": tenant_id},
    ).first()
    if not link:
        raise HTTPException(status_code=403, detail="Cet élève n'est pas rattaché à votre compte")
    appointment_id = appointments_svc.book(
        db, tenant_id, parent_id=parent_id, student_id=str(body.student_id),
        slot_id=str(body.slot_id), notes=(body.notes or None),
    )
    log_audit(db, user_id=parent_id, tenant_id=tenant_id,
              action="CREATE_APPOINTMENT", resource_type="APPOINTMENT", resource_id=appointment_id,
              details={"slot_id": str(body.slot_id), "student_id": str(body.student_id)})
    db.commit()
    return appointments_svc.get_appointment(db, tenant_id, appointment_id)


@router.post("/appointments/{appointment_id}/cancel/")
def cancel_parent_appointment(
    request: Request,
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("me:read")),
):
    """Annule l'un de SES rendez-vous (demandé ou confirmé) ; le créneau
    redevient disponible. Route appelée par Appointments.tsx mais absente
    jusqu'ici (404)."""
    parent_id = _require_parent(current_user)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    appointment = appointments_svc.get_appointment(db, tenant_id, str(appointment_id))
    if (appointment["parent"] or {}).get("id") != parent_id:
        # Même réponse qu'un rendez-vous inexistant : ne pas révéler celui d'un autre parent.
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    appointments_svc.change_status(
        db, tenant_id, str(appointment_id), appointment["status"], appointments_svc.CANCELLED,
    )
    log_audit(db, user_id=parent_id, tenant_id=tenant_id,
              action="CANCEL_APPOINTMENT", resource_type="APPOINTMENT", resource_id=str(appointment_id),
              details={"from": appointment["status"]})
    db.commit()
    return appointments_svc.get_appointment(db, tenant_id, str(appointment_id))


@router.get("/appointment-slots/")
def list_parent_appointment_slots(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("me:read")),
    teacher_id: Optional[uuid.UUID] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
):
    """Créneaux encore réservables (à partir d'aujourd'hui, non complets)."""
    _require_parent(current_user)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    start = max(date_from or date.today(), date.today())
    items, _total = appointments_svc.list_slots(
        db, tenant_id, teacher_id=str(teacher_id) if teacher_id else None,
        date_from=start.isoformat(), date_to=date_to.isoformat() if date_to else None, limit=500,
    )
    return [s for s in items if s["is_available"]]


# --- POST /parents/appointment-slots/ --- Create appointment slot ---

class AppointmentSlotCreate(BaseModel):
    teacher_id: Optional[str] = None
    date: str
    start_time: str
    end_time: str
    max_appointments: int = 1
    location: Optional[str] = None


@router.post("/appointment-slots/", status_code=status.HTTP_201_CREATED)
def create_parent_appointment_slot(
    request: Request,
    body: AppointmentSlotCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Create an appointment slot (parent portal).
    Typically used by admin/teachers to make slots available for booking.

    SECURITY FIX (institutional-readiness audit, 2026-09): had no
    permission check at all despite this docstring — any authenticated
    user, including PARENT/STUDENT, could inject fake appointment slots
    under an arbitrary teacher_id. Real caller is
    src/pages/teacher/AppointmentSlots.tsx (a teacher publishing their own
    availability); settings:write holders (admins) may create a slot for
    any teacher, everyone else only for themselves.
    """
    from app.core.security import user_has_permission

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    if not tenant_id or not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not user_has_permission(current_user, "settings:write"):
        if "TEACHER" not in current_user.get("roles", []):
            raise HTTPException(status_code=403, detail="Permission refusée")
        if body.teacher_id and str(body.teacher_id) != str(user_id):
            raise HTTPException(status_code=403, detail="Vous ne pouvez créer un créneau que pour vous-même")
        body.teacher_id = user_id

    try:
        import uuid
        slot_id = str(uuid.uuid4())
        # BUG (found while testing the ownership fix above, 2026-09):
        # `:date::date` (no space before the cast) is never recognized as
        # a bind parameter by SQLAlchemy's text() — its regex deliberately
        # treats a colon immediately followed by another colon as
        # PostgreSQL's own `::` cast operator, not a param reference — so
        # this literal `:date::date`/`:start_time::time`/`:end_time::time`
        # text was sent to Postgres unresolved on every call, always
        # raising a syntax error. This endpoint had zero test coverage
        # (found only once a real permission/ownership check was added and
        # actually exercised end-to-end), so it apparently never worked
        # against Postgres. Fixed with the space SQLAlchemy's own docs
        # recommend for this exact case.
        db.execute(text("""
            INSERT INTO appointment_slots (
                id, tenant_id, teacher_id, date, start_time, end_time,
                max_appointments, location, is_active,
                created_at, updated_at
            ) VALUES (
                :id, :tenant_id, :teacher_id, :date ::date,
                :start_time ::time, :end_time ::time,
                :max_appointments, :location, true, NOW(), NOW()
            ) RETURNING id
        """), {
            "id": slot_id,
            "tenant_id": tenant_id,
            "teacher_id": body.teacher_id,
            "date": body.date,
            "start_time": body.start_time,
            "end_time": body.end_time,
            "max_appointments": body.max_appointments,
            "location": body.location,
        })

        log_audit(db, user_id=user_id, tenant_id=tenant_id,
                  action="CREATE_APPOINTMENT_SLOT", resource_type="APPOINTMENT_SLOT",
                  resource_id=slot_id,
                  details={"date": body.date, "start": body.start_time, "end": body.end_time})
        db.commit()
        return {"id": slot_id, "message": "Appointment slot created"}
    except Exception as e:
        db.rollback()
        logger.error("Failed to create appointment slot: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")
