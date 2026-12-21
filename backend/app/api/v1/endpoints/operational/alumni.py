"""Alumni Portal endpoints — sovereign backend replacing Supabase direct access."""
import logging
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import Optional
from uuid import UUID
from pydantic import BaseModel
import datetime

from app.core.database import get_db
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)
router = APIRouter()


# ─── Schemas ──────────────────────────────────────────────────────────────────

class DocumentRequestCreate(BaseModel):
    document_type: str          # transcript | diploma | certificate | attestation | other
    document_description: Optional[str] = None
    purpose: str
    urgency: str = "normal"     # normal | urgent
    delivery_method: str = "email"  # email | mail | pickup
    delivery_address: Optional[str] = None


# ─── Dashboard ────────────────────────────────────────────────────────────────

@router.get("/dashboard/")
def alumni_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """
        Aggregate stats for the alumni dashboard:
        - document requests counts by status
        - unread messages count
        - 3 most recent requests
        """
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not user_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        # Document request stats
        stats_rows = db.execute(text("""
            SELECT status, COUNT(*) AS cnt
            FROM alumni_document_requests
            WHERE alumni_id = :user_id
            GROUP BY status
        """), {"user_id": user_id}).fetchall()

        status_map: dict[str, int] = {}
        for r in stats_rows:
            status_map[r.status] = r.cnt

        pending = status_map.get("pending", 0)
        in_progress = (status_map.get("in_progress", 0) + status_map.get("awaiting_validation", 0))
        completed = status_map.get("completed", 0)
        total = sum(status_map.values())

        # Unread messages count (via sovereign messaging)
        unread = db.execute(text("""
            SELECT COUNT(m.id) AS cnt
            FROM messages m
            JOIN conversation_participants cp ON cp.conversation_id = m.conversation_id
            WHERE cp.user_id = :user_id
              AND m.sender_id != :user_id
              AND (cp.last_read_at IS NULL OR m.created_at > cp.last_read_at)
        """), {"user_id": user_id}).scalar() or 0

        # Recent requests (last 3)
        recent = db.execute(text("""
            SELECT id, document_type, status, urgency, created_at
            FROM alumni_document_requests
            WHERE alumni_id = :user_id
            ORDER BY created_at DESC
            LIMIT 3
        """), {"user_id": user_id}).fetchall()

        return {
            "requests_stats": {
                "pending": pending,
                "in_progress": in_progress,
                "completed": completed,
                "total": total,
            },
            "unread_count": unread,
            "recent_requests": [{
                "id": str(r.id),
                "document_type": r.document_type,
                "status": r.status,
                "urgency": r.urgency,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            } for r in recent],
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error in alumni_dashboard: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Document Requests ────────────────────────────────────────────────────────

@router.get("/document-requests/")
def list_document_requests(
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """List all document requests for the current alumni user."""
        user_id = current_user.get("id")
        if not user_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        rows = db.execute(text("""
            SELECT id, document_type, document_description, purpose, urgency,
                   delivery_method, delivery_address, status, validation_notes,
                   created_at, updated_at
            FROM alumni_document_requests
            WHERE alumni_id = :user_id
            ORDER BY created_at DESC, id DESC
            LIMIT :limit OFFSET :offset
        """), {"user_id": user_id, "limit": page_size, "offset": (page - 1) * page_size}).fetchall()

        return [{
            "id": str(r.id),
            "document_type": r.document_type,
            "document_description": r.document_description,
            "purpose": r.purpose,
            "urgency": r.urgency,
            "delivery_method": r.delivery_method,
            "delivery_address": r.delivery_address,
            "status": r.status,
            "validation_notes": r.validation_notes,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        } for r in rows]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error listing document requests: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/document-requests/", status_code=status.HTTP_201_CREATED)
def create_document_request(
    request: Request,
    body: DocumentRequestCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """Submit a new document request."""
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not user_id or not tenant_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        request_id = db.execute(text("""
            INSERT INTO alumni_document_requests
                (tenant_id, alumni_id, document_type, document_description, purpose,
                 urgency, delivery_method, delivery_address, status, created_at, updated_at)
            VALUES
                (:tenant_id, :alumni_id, :document_type, :document_description, :purpose,
                 :urgency, :delivery_method, :delivery_address, 'pending', NOW(), NOW())
            RETURNING id
        """), {
            "tenant_id": tenant_id,
            "alumni_id": user_id,
            "document_type": body.document_type,
            "document_description": body.document_description,
            "purpose": body.purpose,
            "urgency": body.urgency,
            "delivery_method": body.delivery_method,
            "delivery_address": body.delivery_address if body.delivery_method != "email" else None,
        }).scalar()

        # Log history entry
        db.execute(text("""
            INSERT INTO alumni_request_history
                (request_id, action, new_status, performed_by, notes, created_at)
            VALUES (:request_id, 'created', 'pending', :user_id, 'Demande soumise', NOW())
        """), {"request_id": str(request_id), "user_id": user_id})

        db.commit()
        return {"id": str(request_id), "message": "Demande soumise avec succès"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating document request: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.patch("/document-requests/{request_id}/cancel/")
def cancel_document_request(
    request_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """Cancel a pending document request (alumni can only cancel their own pending requests)."""
        user_id = current_user.get("id")
        if not user_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        result = db.execute(text("""
            UPDATE alumni_document_requests
            SET status = 'cancelled', updated_at = NOW()
            WHERE id = :request_id AND alumni_id = :user_id AND status = 'pending'
        """), {"request_id": request_id, "user_id": user_id})

        if result.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Demande introuvable ou ne peut pas être annulée"
            )

        db.execute(text("""
            INSERT INTO alumni_request_history
                (request_id, action, new_status, performed_by, notes, created_at)
            VALUES (:request_id, 'cancelled', 'cancelled', :user_id, 'Annulé par l''alumni', NOW())
        """), {"request_id": request_id, "user_id": user_id})

        db.commit()
        return {"message": "Demande annulée"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error cancelling document request: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/document-requests/{request_id}/history/")
def get_request_history(
    request: Request,
    request_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """Get the action history for a specific document request.

        Accessible by the alumnus who owns the request, or by staff holding
        users:read (this endpoint is reused by the admin request-management
        page, not just the alumni self-service one).

        SECURITY FIX (permissions audit, 2026-09): the ownership check used
        to accept `tenant_id = :tenant_id` as an alternative to owning the
        request, which admits ANY authenticated user of the tenant (any
        ALUMNI, STUDENT, PARENT, TEACHER...), not just staff — despite the
        docstring's own claim of "any staff member". Any tenant user who
        could see or guess another alumnus's request id (ids are returned
        to any users:read holder by GET /alumni/admin/document-requests/)
        could read that alumnus's request action history. Narrowed to the
        actual staff permission the docstring describes.
        """
        user_id = current_user.get("id")
        if not user_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        check = db.execute(text("""
            SELECT id FROM alumni_document_requests
            WHERE id = :id AND alumni_id = :user_id
        """), {"id": request_id, "user_id": user_id}).fetchone()
        if not check and not user_has_permission(current_user, "users:read"):
            raise HTTPException(status_code=404, detail="Demande introuvable")
        if not check:
            tenant_id = str(resolve_current_tenant_id(request, current_user, db))
            check = db.execute(text("""
                SELECT id FROM alumni_document_requests
                WHERE id = :id AND tenant_id = :tenant_id
            """), {"id": request_id, "tenant_id": tenant_id}).fetchone()
        if not check:
            raise HTTPException(status_code=404, detail="Demande introuvable")

        rows = db.execute(text("""
            SELECT h.id, h.action, h.new_status, h.notes, h.created_at,
                   u.first_name, u.last_name
            FROM alumni_request_history h
            LEFT JOIN users u ON u.id = h.performed_by
            WHERE h.request_id = :request_id
            ORDER BY h.created_at DESC
        """), {"request_id": request_id}).fetchall()

        return [{
            "id": str(r.id),
            "action": r.action,
            "new_status": r.new_status,
            "notes": r.notes,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "performer": {"first_name": r.first_name, "last_name": r.last_name} if r.first_name else None,
        } for r in rows]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error getting request history: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Careers ──────────────────────────────────────────────────────────────────

@router.get("/careers/jobs/")
def alumni_job_offers(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """List active job offers for the tenant."""
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []

        rows = db.execute(text("""
            SELECT id, title, company_name, offer_type, description, location,
                   is_remote, application_deadline, contact_email, created_at
            FROM job_offers
            WHERE tenant_id = :tenant_id AND is_active = true
            ORDER BY created_at DESC
        """), {"tenant_id": tenant_id}).fetchall()

        return [{
            "id": str(r.id), "title": r.title, "company_name": r.company_name,
            "offer_type": r.offer_type, "description": r.description,
            "location": r.location, "is_remote": r.is_remote,
            "application_deadline": r.application_deadline.isoformat() if r.application_deadline else None,
            "contact_email": r.contact_email,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error listing job offers: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/careers/mentors/")
def alumni_mentors(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """List available alumni mentors for the tenant."""
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []

        rows = db.execute(text("""
            SELECT id, first_name, last_name, current_position, current_company,
                   bio, expertise_areas, linkedin_url
            FROM alumni_mentors
            WHERE tenant_id = :tenant_id AND is_available = true
            ORDER BY first_name
        """), {"tenant_id": tenant_id}).fetchall()

        return [{
            "id": str(r.id), "first_name": r.first_name, "last_name": r.last_name,
            "current_position": r.current_position, "current_company": r.current_company,
            "bio": r.bio, "expertise_areas": r.expertise_areas or [],
            "linkedin_url": r.linkedin_url,
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error listing mentors: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/careers/events/")
def alumni_career_events(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """List upcoming career events for the tenant."""
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()

        rows = db.execute(text("""
            SELECT id, title, description, event_type, start_datetime,
                   location, is_online
            FROM career_events
            WHERE tenant_id = :tenant_id AND is_active = true
              AND start_datetime >= :now
            ORDER BY start_datetime ASC
        """), {"tenant_id": tenant_id, "now": now}).fetchall()

        return [{
            "id": str(r.id), "title": r.title, "description": r.description,
            "event_type": r.event_type,
            "start_datetime": r.start_datetime.isoformat() if r.start_datetime else None,
            "location": r.location, "is_online": r.is_online,
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error listing career events: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Career Applications ──────────────────────────────────────────────────────

def _caller_student_id(db: Session, tenant_id: str, user_id) -> Optional[str]:
    """Fiche élève de l'appelant (élève ou ancien élève), par `students.user_id`
    dans son établissement.

    Avant (2026-11-11) : l'identifiant du COMPTE était écrit dans
    `student_id`, colonne à clé étrangère vers `students(id)` — toute vraie
    candidature ou demande de mentorat échouait sur PostgreSQL (les tests
    faisaient passer l'identifiant d'élève pour celui du compte)."""
    row = db.execute(text(
        "SELECT id FROM students WHERE user_id = :uid AND tenant_id = :tid LIMIT 1"
    ), {"uid": str(user_id), "tid": tenant_id}).first()
    return str(row[0]) if row else None


MENTORSHIP_STATUSES = ("PENDING", "ACCEPTED", "ACTIVE", "COMPLETED", "CANCELLED")


@router.get("/careers/applications/")
def list_job_applications(
    request: Request,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /alumni/careers/applications/ — list job applications (scoped to student if provided)."""
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        user_id = current_user.get("id")
        where = ["ja.tenant_id = :tid"]
        params: dict = {"tid": tenant_id}

        # SECURITY (institutional-readiness audit, 2026-09): a non-admin used
        # to be scoped to `student_id or user_id` — i.e. the CLIENT-SUPPLIED
        # student_id won whenever present, letting any authenticated alumnus
        # read another alumnus's job applications (including cover letters)
        # by simply passing ?student_id=<other>. Only TENANT_ADMIN/DIRECTOR/
        # STAFF may look up another student's applications; everyone else is
        # always scoped to their own id regardless of the query param.
        roles = current_user.get("roles", [])
        if not any(r in roles for r in ("TENANT_ADMIN", "DIRECTOR", "STAFF")):
            own = _caller_student_id(db, tenant_id, user_id)
            if not own:
                return []
            where.append("ja.student_id = :uid")
            params["uid"] = own
        elif student_id:
            where.append("ja.student_id = :uid")
            params["uid"] = student_id

        rows = db.execute(text(f"""
            SELECT ja.id, ja.student_id, ja.job_offer_id, ja.cover_letter,
                   ja.status, ja.applied_at, ja.created_at,
                   jo.title as job_title, jo.company_name
            FROM job_applications ja
            LEFT JOIN job_offers jo ON jo.id = ja.job_offer_id
            WHERE {' AND '.join(where)}
            ORDER BY ja.applied_at DESC NULLS LAST, ja.created_at DESC
            LIMIT 200
        """), params).mappings().all()
        # Statuts en majuscules, comme les attend la page Carrières
        # (stockés « pending » à la création).
        return [{**dict(r), "status": (r["status"] or "PENDING").upper()} for r in rows]
    except Exception as e:
        logger.error("Error listing job applications: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/careers/applications/", status_code=201)
def create_job_application(
    request: Request,
    body: dict,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """POST /alumni/careers/applications/ — apply to a job offer."""
    import uuid as _uuid
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    try:
        # SECURITY (institutional-readiness audit, 2026-09, 10e vague):
        # job_applications.job_offer_id has a real FK to job_offers(id), but
        # that FK is NOT tenant-scoped (job_offers(id) is a global unique
        # key) — a caller could apply to a job_offer_id belonging to another
        # tenant entirely, since nothing here ever checked it belonged to
        # the caller's own tenant. Same class of cross-tenant FK injection
        # already fixed on clubs/e-learning/payment-schedules elsewhere.
        offer = db.execute(text(
            "SELECT id FROM job_offers WHERE id = :jid AND tenant_id = :tid"
        ), {"jid": body.get("job_offer_id"), "tid": tenant_id}).first()
        if not offer:
            raise HTTPException(status_code=404, detail="Offre d'emploi introuvable")
        own_student_id = _caller_student_id(db, tenant_id, user_id)
        if not own_student_id:
            raise HTTPException(status_code=403, detail="Aucune fiche élève n'est liée à votre compte")

        new_id = str(_uuid.uuid4())
        db.execute(text("""
            INSERT INTO job_applications
            (id, tenant_id, student_id, job_offer_id, cover_letter, status, applied_at, created_at)
            VALUES (:id, :tid, :sid, :jid, :cover, 'pending', NOW(), NOW())
            ON CONFLICT (student_id, job_offer_id) DO NOTHING
        """), {
            "id": new_id,
            "tid": tenant_id,
            # SECURITY (institutional-readiness audit, 2026-09): previously
            # `body.get("student_id") or user_id` — a client-supplied
            # student_id let anyone submit a job application AS another
            # student. An application always belongs to its caller.
            "sid": own_student_id,
            "jid": body.get("job_offer_id"),
            "cover": body.get("cover_letter", ""),
        })
        db.commit()
        return {"id": new_id, **body, "status": "pending"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating job application: %s", e)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/mentorship-requests/")
def list_mentorship_requests_student(
    request: Request,
    student_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /alumni/mentorship-requests/ — student-facing list of mentorship requests."""
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        user_id = current_user.get("id")
        # SECURITY (institutional-readiness audit, 2026-09): this endpoint
        # blindly trusted a client-supplied ?student_id=, with no admin
        # exception at all — any authenticated user could read another
        # student's mentorship requests (personal message/goals + mentor
        # identity) by passing someone else's id. There is no legitimate
        # frontend use of this param (see the dedicated, permission-gated
        # GET /alumni/admin/mentorship-requests/ for staff), so it is now
        # always ignored in favour of the caller's own id.
        effective_id = _caller_student_id(db, tenant_id, user_id)
        if not effective_id:
            return []
        # BUG (found while adding the ownership-scoping fix above, 2026-09):
        # this SELECT referenced m.goals, a column that has never existed on
        # mentorship_requests (create_mentorship_request folds goals into
        # the message column — see MentorshipRequestCreate below). Every
        # call therefore raised, was swallowed by the except below, and
        # silently returned [] — this student-facing list has apparently
        # never actually worked against Postgres.
        rows = db.execute(text("""
            SELECT m.id, m.student_id, m.mentor_id, m.message,
                   m.status, m.created_at,
                   am.first_name as mentor_first_name, am.last_name as mentor_last_name,
                   am.current_position, am.current_company
            FROM mentorship_requests m
            LEFT JOIN alumni_mentors am ON am.id = m.mentor_id
            WHERE m.tenant_id = :tid AND m.student_id = :sid
            ORDER BY m.created_at DESC
            LIMIT 100
        """), {"tid": tenant_id, "sid": effective_id}).mappings().all()
        return [{**dict(r), "status": (r["status"] or "PENDING").upper()} for r in rows]
    except Exception as e:
        logger.error("Error listing mentorship requests: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Messaging recipients (staff for alumni to contact) ───────────────────────

@router.get("/messaging/staff-recipients/")
def alumni_staff_recipients(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        """
        Return staff/admin users available for the alumni to message.
        Replaces the Supabase multi-step query in AlumniMessages.tsx.
        """
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        user_id = current_user.get("id")
        if not tenant_id or not user_id:
            raise HTTPException(status_code=401, detail="Unauthorized")

        rows = db.execute(text("""
            SELECT DISTINCT u.id, u.first_name, u.last_name, u.email, ur.role
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.id
            WHERE ur.tenant_id = :tenant_id
              AND ur.role IN ('STAFF', 'TENANT_ADMIN', 'DIRECTOR')
              AND u.id != :user_id
            ORDER BY u.last_name, u.first_name
        """), {"tenant_id": tenant_id, "user_id": user_id}).fetchall()

        role_label = {"STAFF": "Secrétariat", "TENANT_ADMIN": "Administration", "DIRECTOR": "Direction"}

        return [{
            "id": str(r.id),
            "first_name": r.first_name or "",
            "last_name": r.last_name or "",
            "email": r.email or "",
            "info": role_label.get(r.role, r.role),
        } for r in rows]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error listing staff recipients: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

# ─── Admin Endpoints ─────────────────────────────────────────────────────────

@router.get("/admin/mentors/")
def admin_list_mentors(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")), # Simplified permission
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        rows = db.execute(text("""
            SELECT * FROM alumni_mentors WHERE tenant_id = :tenant_id
            ORDER BY created_at DESC
        """), {"tenant_id": tenant_id}).mappings().all()
        return rows
    except Exception as e:
        db.rollback()
        logger.error("Error admin listing mentors: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/admin/mentorship-requests/")
def admin_list_mentorship_requests(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        rows = db.execute(text("""
            SELECT 
                m.*,
                s.id as student_id, s.first_name as student_first_name, s.last_name as student_last_name, s.email as student_email,
                am.id as mentor_id, am.first_name as mentor_first_name, am.last_name as mentor_last_name, 
                am.current_company, am.current_position
            FROM mentorship_requests m
            LEFT JOIN students s ON s.id = m.student_id
            LEFT JOIN alumni_mentors am ON am.id = m.mentor_id
            WHERE m.tenant_id = :tenant_id
            ORDER BY m.created_at DESC
        """), {"tenant_id": tenant_id}).fetchall()

        return [{
            **dict(r._mapping),
            "status": (r.status or "PENDING").upper(),
            "students": {"id": r.student_id, "first_name": r.student_first_name, "last_name": r.student_last_name, "email": r.student_email},
            "alumni_mentors": {"id": r.mentor_id, "first_name": r.mentor_first_name, "last_name": r.mentor_last_name, "current_company": r.current_company, "current_position": r.current_position}
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error admin listing mentorship requests: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

class MentorshipStatusUpdate(BaseModel):
    status: str


@router.patch("/admin/mentorship-requests/{request_id}/")
def admin_update_mentorship_request_status(
    request: Request,
    request_id: UUID,
    body: MentorshipStatusUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Change le statut d'une demande de mentorat (page admin « Mentors
    alumni »). Route appelée par la page mais absente jusqu'ici (`PUT
    /hr/mentorship-requests/{id}/` → 404) : aucune demande ne pouvait être
    acceptée ni clôturée."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    new_status = body.status.strip().upper()
    if new_status not in MENTORSHIP_STATUSES:
        raise HTTPException(status_code=422, detail=f"Statut invalide (attendu : {', '.join(MENTORSHIP_STATUSES)})")
    result = db.execute(text(
        "UPDATE mentorship_requests SET status = :status, updated_at = now() "
        "WHERE id = :id AND tenant_id = :tid"
    ), {"status": new_status, "id": str(request_id), "tid": tenant_id})
    if result.rowcount != 1:
        raise HTTPException(status_code=404, detail="Demande de mentorat introuvable")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="UPDATE_MENTORSHIP_STATUS", resource_type="MENTORSHIP_REQUEST",
              resource_id=str(request_id), details={"status": new_status})
    db.commit()
    return {"id": str(request_id), "status": new_status}


@router.get("/admin/document-requests/")
def admin_list_document_requests(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        rows = db.execute(text("""
            SELECT * FROM alumni_document_requests WHERE tenant_id = :tenant_id
            ORDER BY created_at DESC
        """), {"tenant_id": tenant_id}).mappings().all()
        return rows
    except Exception as e:
        db.rollback()
        logger.error("Error admin listing document requests: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/admin/job-applications/")
def admin_list_job_applications(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        rows = db.execute(text("""
            SELECT 
                app.*,
                s.id as student_id, s.first_name, s.last_name, s.registration_number, s.email,
                jo.id as job_id, jo.title, jo.company_name
            FROM job_applications app
            LEFT JOIN students s ON s.id = app.student_id
            LEFT JOIN job_offers jo ON jo.id = app.job_offer_id
            WHERE app.tenant_id = :tenant_id
            ORDER BY app.applied_at DESC
        """), {"tenant_id": tenant_id}).fetchall()

        return [{
            **dict(r._mapping),
            "students": {"id": r.student_id, "first_name": r.first_name, "last_name": r.last_name, "registration_number": r.registration_number, "email": r.email},
            "job_offers": {"id": r.job_id, "title": r.title, "company_name": r.company_name}
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error admin listing job applications: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

class MentorshipRequestCreate(BaseModel):
    mentor_id: str
    student_id: str
    message: Optional[str] = None
    goals: Optional[str] = None
    status: str = "pending"


@router.post("/mentorship-requests/", status_code=201)
def create_mentorship_request(
    request: Request,
    payload: MentorshipRequestCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """SECURITY FIX (institutional-readiness audit, 2026-09): payload.student_id
    used to be inserted verbatim — any authenticated user could pass someone
    else's student_id and create a mentorship request that appears to come
    from that other student. Same class of bug as create_job_application()
    a few lines above, missed in that same pass. A request always belongs
    to its caller; mentor_id is also checked against the caller's own
    tenant to avoid leaking cross-tenant mentor ids."""
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            raise HTTPException(status_code=400, detail="tenant_id required")
        student_id = _caller_student_id(db, tenant_id, current_user.get("id"))
        if not student_id:
            raise HTTPException(status_code=403, detail="Aucune fiche élève n'est liée à votre compte")

        mentor = db.execute(text(
            "SELECT id FROM alumni_mentors WHERE id = :mid AND tenant_id = :tid"
        ), {"mid": payload.mentor_id, "tid": tenant_id}).first()
        if not mentor:
            raise HTTPException(status_code=404, detail="Mentor introuvable")

        # Combine message and goals into the message field
        combined_message = payload.message or ""
        if payload.goals:
            combined_message = (combined_message + "\n\nObjectifs: " + payload.goals).strip()

        import uuid as uuid_mod
        new_id = str(uuid_mod.uuid4())
        db.execute(text("""
            INSERT INTO mentorship_requests
                (id, tenant_id, student_id, mentor_id, status, message)
            VALUES (:id, :tenant_id, :student_id, :mentor_id, :status, :message)
            ON CONFLICT DO NOTHING
        """), {
            "id": new_id,
            "tenant_id": tenant_id,
            "student_id": student_id,
            "mentor_id": payload.mentor_id,
            # Toujours « en attente » : le statut fourni par le client était
            # écrit tel quel (une demande pouvait naître « ACTIVE »).
            "status": "PENDING",
            "message": combined_message or None,
        })
        db.commit()
        return {"id": new_id, "mentor_id": payload.mentor_id, "student_id": student_id, "status": "PENDING"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating mentorship request: %s", e)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/admin/event-registrations/")
def admin_list_event_registrations(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        rows = db.execute(text("""
            SELECT event_id, id FROM career_event_registrations WHERE tenant_id = :tenant_id
        """), {"tenant_id": tenant_id}).mappings().all()
        return rows
    except Exception as e:
        db.rollback()
        logger.error("Error admin listing event registrations: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")
