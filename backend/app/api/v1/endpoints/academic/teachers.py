import logging
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import and_, text
from sqlalchemy.exc import SQLAlchemyError
from typing import List, Optional
from pydantic import BaseModel
from uuid import UUID

from app.core.cycle_scope import (
    class_scope_and, class_scope_clause, is_cycle_restricted, require_class_in_scope, scoped_class_ids,
)
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.core.teacher_scope import PRIVILEGED_SCOPE_ROLES
from app.services.dashboard_home import teacher_home
from app.models import Classroom, Room, ScheduleSlot, Subject, User
from app.utils.audit import log_audit

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/{teacher_id}/schedule/")
def get_teacher_schedule(
    teacher_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Return one teacher's schedule without widening schedule access.

    A teacher may read only their own schedule. Tenant administration roles
    may inspect another teacher from the same institution. Roles such as
    STUDENT/PARENT also hold broad schedule/settings read permissions for
    unrelated portals, so an explicit staff/self rule is required here.
    """
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        roles = set(current_user.get("roles") or [])
        caller_id = str(current_user.get("id") or "")
        is_self_teacher = "TEACHER" in roles and caller_id == str(teacher_id)
        if not (roles & PRIVILEGED_SCOPE_ROLES) and not is_self_teacher:
            raise HTTPException(status_code=403, detail="Accès non autorisé à cet emploi du temps")

        target_exists = db.query(User.id).filter(
            User.id == teacher_id, User.tenant_id == tenant_id
        ).first()
        if not target_exists:
            raise HTTPException(status_code=404, detail="Enseignant introuvable")

        rows = (
            db.query(ScheduleSlot, Subject, Classroom, Room)
            .outerjoin(Subject, and_(
                Subject.id == ScheduleSlot.subject_id,
                Subject.tenant_id == tenant_id,
            ))
            .outerjoin(Classroom, and_(
                Classroom.id == ScheduleSlot.class_id,
                Classroom.tenant_id == tenant_id,
            ))
            .outerjoin(Room, and_(
                Room.id == ScheduleSlot.room_id,
                Room.tenant_id == tenant_id,
            ))
            .filter(
                ScheduleSlot.teacher_id == teacher_id,
                ScheduleSlot.tenant_id == tenant_id,
                # Périmètre par cycle : créneaux des seules classes du périmètre (compte restreint).
                *([class_scope_clause(ScheduleSlot.class_id, scoped_class_ids(db, tenant_id, current_user))]
                  if is_cycle_restricted(current_user) else []),
            )
            .order_by(ScheduleSlot.day_of_week, ScheduleSlot.start_time, ScheduleSlot.id)
            .all()
        )
        return [{
            "id": str(slot.id),
            "day_of_week": int(slot.day_of_week),
            "start_time": str(slot.start_time),
            "end_time": str(slot.end_time),
            "room_name": room.name if room else None,
            "classrooms": {"id": str(classroom.id), "name": classroom.name} if classroom else None,
            "subjects": {"id": str(subject.id), "name": subject.name} if subject else None,
        } for slot, subject, classroom, room in rows]
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Teacher schedule lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Emploi du temps temporairement indisponible")


def _validate_assignment_fks(db: Session, *, tenant_id: str, teacher_id: Optional[str],
                              class_id: Optional[str], subject_id: Optional[str]) -> None:
    """DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09):
    create_teacher_assignment/update_teacher_assignment inserted/updated
    teacher_id/class_id/subject_id verbatim with no check they belong to
    the caller's tenant — a TENANT_ADMIN could assign a cross-tenant user
    as a teacher, or point the assignment at a cross-tenant classroom/
    subject, corrupting get_teacher_dashboard and downstream schedule/
    grade joins."""
    if teacher_id:
        row = db.execute(text("SELECT id FROM users WHERE id = :id AND tenant_id = :tid"),
                          {"id": teacher_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Enseignant introuvable dans cet établissement")
    if class_id:
        row = db.execute(text("SELECT id FROM classes WHERE id = :id AND tenant_id = :tid"),
                          {"id": class_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Classe introuvable dans cet établissement")
    if subject_id:
        row = db.execute(text("SELECT id FROM subjects WHERE id = :id AND tenant_id = :tid"),
                          {"id": subject_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Matière introuvable dans cet établissement")


def _require_assignment_class_in_scope(db: Session, tenant_id: str, user: dict, class_id) -> None:
    """Périmètre par cycle (compte restreint) : une affectation doit porter sur une classe de son
    périmètre ; sans classe, elle vaut pour tout l'établissement (donc d'autres cycles) : 403."""
    if not is_cycle_restricted(user):
        return
    if not class_id:
        raise HTTPException(status_code=403, detail=(
            "Une affectation sans classe concerne tout l'établissement : choisissez une classe de votre périmètre."))
    require_class_in_scope(db, tenant_id, user, class_id)


def _require_existing_assignment_in_scope(db: Session, tenant_id: str, user: dict, assignment_id) -> None:
    """Affectation existante : sa classe doit être dans le périmètre ; sinon 404 identique à une
    affectation inexistante."""
    if not is_cycle_restricted(user):
        return
    row = db.execute(text(
        "SELECT classroom_id FROM teacher_assignments WHERE id = :aid AND tenant_id = :tid"
    ), {"aid": str(assignment_id), "tid": tenant_id}).first()
    try:
        if row is None or row.classroom_id is None:
            raise HTTPException(status_code=404)
        require_class_in_scope(db, tenant_id, user, row.classroom_id)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Teacher assignment not found") from None


class TeacherAssignmentCreate(BaseModel):
    teacher_id: str
    class_id: Optional[str] = None
    subject_id: Optional[str] = None


class TeacherAssignmentUpdate(BaseModel):
    class_id: Optional[str] = None
    subject_id: Optional[str] = None


@router.get("/")
def list_teachers(
    request: Request,
    search: Optional[str] = None,
    class_id: Optional[str] = None,
    subject_id: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    # TEACHERS-LIST-01 (2026-11-24) : était settings:read, que détiennent aussi élèves et parents —
    # tout compte listait les affectations et les e-mails des enseignants. users:read : tout le
    # personnel (enseignants compris), aucune famille ; aucun écran élève ou parent ne l'appelle.
    current_user: dict = Depends(require_permission("users:read")),
):
    """List teacher assignments with pagination and filters."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "pages": 0}

    where_clauses = ["ta.tenant_id = :tid"]
    params = {"tid": tenant_id}

    if class_id:
        # Périmètre par cycle : une classe hors périmètre demandée explicitement répond 404.
        require_class_in_scope(db, tenant_id, current_user, class_id)
        where_clauses.append("ta.classroom_id = :class_id")
        params["class_id"] = class_id
    if subject_id:
        where_clauses.append("ta.subject_id = :subject_id")
        params["subject_id"] = subject_id
    if search:
        where_clauses.append("(u.first_name ILIKE :s OR u.last_name ILIKE :s OR u.email ILIKE :s)")
        params["s"] = f"%{search}%"

    # Périmètre par cycle : affectations des seules classes du périmètre (sans classe : exclue),
    # avant LIMIT et avant le comptage.
    scope_sql, scope_binds = class_scope_and(db, tenant_id, current_user, "ta.classroom_id", tag="tch")
    where_sql = " AND ".join(where_clauses) + scope_sql

    # Count
    count_result = db.execute(text(f"""
        SELECT COUNT(*) FROM teacher_assignments ta
        JOIN users u ON u.id = ta.user_id
        WHERE {where_sql}
    """).bindparams(*scope_binds), params).scalar()

    offset = (page - 1) * page_size
    params["limit"] = page_size
    params["offset"] = offset

    rows = db.execute(text(f"""
        SELECT ta.*,
               ta.user_id as teacher_id, ta.classroom_id as class_id,
               u.first_name as teacher_first_name, u.last_name as teacher_last_name, u.email as teacher_email,
               c.name as class_name,
               s.name as subject_name
        FROM teacher_assignments ta
        JOIN users u ON u.id = ta.user_id
        LEFT JOIN classes c ON c.id = ta.classroom_id
        LEFT JOIN subjects s ON s.id = ta.subject_id
        WHERE {where_sql}
        ORDER BY u.last_name, u.first_name, ta.id
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds), params).fetchall()

    import math
    total = count_result or 0
    pages = math.ceil(total / page_size) if total > 0 else 0

    items = [{
        **dict(r._mapping),
        "teacher": {"id": r.teacher_id, "first_name": r.teacher_first_name, "last_name": r.teacher_last_name, "email": r.teacher_email},
        "classrooms": {"id": r.class_id, "name": r.class_name} if r.class_id else None,
        "subjects": {"id": r.subject_id, "name": r.subject_name} if r.subject_id else None,
    } for r in rows]

    return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": pages}


@router.post("/", status_code=status.HTTP_201_CREATED)
def create_teacher_assignment(
    request: Request,
    assignment: TeacherAssignmentCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Create a new teacher assignment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    _require_assignment_class_in_scope(db, tenant_id, current_user, assignment.class_id)
    _validate_assignment_fks(db, tenant_id=tenant_id, teacher_id=assignment.teacher_id,
                              class_id=assignment.class_id, subject_id=assignment.subject_id)
    try:
        result = db.execute(text("""
            INSERT INTO teacher_assignments (id, tenant_id, user_id, classroom_id, subject_id, created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :teacher_id, :class_id, :subject_id, NOW(), NOW())
            RETURNING id, tenant_id, user_id AS teacher_id, classroom_id AS class_id, subject_id, created_at, updated_at
        """), {
            "tid": tenant_id,
            "teacher_id": assignment.teacher_id,
            "class_id": assignment.class_id,
            "subject_id": assignment.subject_id,
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_TEACHER_ASSIGNMENT", resource_type="TEACHER_ASSIGNMENT",
                  resource_id=str(result["id"]))
        db.commit()
        return result
    except Exception as e:
        db.rollback()
        logger.error("Error creating teacher assignment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.put("/{assignment_id}/")
def update_teacher_assignment(
    request: Request,
    assignment_id: UUID,
    assignment: TeacherAssignmentUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Update a teacher assignment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    _require_existing_assignment_in_scope(db, tenant_id, current_user, assignment_id)
    if assignment.class_id is not None:
        _require_assignment_class_in_scope(db, tenant_id, current_user, assignment.class_id)
    _validate_assignment_fks(db, tenant_id=tenant_id, teacher_id=None,
                              class_id=assignment.class_id, subject_id=assignment.subject_id)
    try:
        sets = []
        params = {"aid": str(assignment_id), "tid": tenant_id}
        if assignment.class_id is not None:
            sets.append("classroom_id = :class_id")
            params["class_id"] = assignment.class_id
        if assignment.subject_id is not None:
            sets.append("subject_id = :subject_id")
            params["subject_id"] = assignment.subject_id
        if not sets:
            raise HTTPException(status_code=400, detail="No fields to update")
        sets.append("updated_at = NOW()")
        query_str = f"""
            UPDATE teacher_assignments SET {', '.join(sets)}
            WHERE id = :aid AND tenant_id = :tid
            RETURNING id, tenant_id, user_id AS teacher_id, classroom_id AS class_id, subject_id, created_at, updated_at
        """
        result = db.execute(text(query_str), params).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Teacher assignment not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="UPDATE_TEACHER_ASSIGNMENT", resource_type="TEACHER_ASSIGNMENT",
                  resource_id=str(assignment_id))
        db.commit()
        return result
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating teacher assignment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update resource. Please check your input and try again.")


@router.delete("/{assignment_id}/")
def delete_teacher_assignment(
    request: Request,
    assignment_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete a teacher assignment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    _require_existing_assignment_in_scope(db, tenant_id, current_user, assignment_id)
    try:
        result = db.execute(text(
            "DELETE FROM teacher_assignments WHERE id = :aid AND tenant_id = :tid"
        ), {"aid": str(assignment_id), "tid": tenant_id})
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Teacher assignment not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="DELETE_TEACHER_ASSIGNMENT", resource_type="TEACHER_ASSIGNMENT",
                  resource_id=str(assignment_id))
        db.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error deleting teacher assignment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to delete resource. Please try again.")


# --- Teacher Dashboard (existing) ---

@router.get("/dashboard/")
def get_teacher_dashboard(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Retrieve all aggregated metrics for the Teacher Dashboard."""
    teacher_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not teacher_id or not tenant_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # 1. Classes and Subjects (Assignments)
    assignments = [dict(r) for r in db.execute(text("""
        SELECT ta.id, ta.classroom_id AS class_id, ta.subject_id,
               c.id as class_id, c.name as class_name,
               s.id as subject_id, s.name as subject_name
        FROM teacher_assignments ta
        LEFT JOIN classrooms c ON ta.classroom_id = c.id
        LEFT JOIN subjects s ON ta.subject_id = s.id
        WHERE ta.user_id = :teacher_id AND ta.tenant_id = :tenant_id
    """), {"teacher_id": teacher_id, "tenant_id": tenant_id}).mappings().all()]

    formatted_assignments = []
    for a in assignments:
        formatted_assignments.append({
            "id": str(a["id"]),
            "class_id": str(a["class_id"]) if a["class_id"] else None,
            "subject_id": str(a["subject_id"]) if a["subject_id"] else None,
            "classrooms": {"id": str(a["class_id"]), "name": a["class_name"]} if a["class_id"] else None,
            "subjects": {"id": str(a["subject_id"]), "name": a["subject_name"]} if a["subject_id"] else None
        })

    # 2. Schedule
    schedule = [dict(r) for r in db.execute(text("""
        SELECT sh.id, sh.day_of_week, sh.start_time, sh.end_time,
               s.id as subject_id, s.name as subject_name,
               c.id as class_id, c.name as class_name
        FROM schedule sh
        LEFT JOIN subjects s ON sh.subject_id = s.id
        LEFT JOIN classrooms c ON sh.class_id = c.id
        WHERE sh.teacher_id = :teacher_id AND sh.tenant_id = :tenant_id
        ORDER BY sh.day_of_week, sh.start_time
    """), {"teacher_id": teacher_id, "tenant_id": tenant_id}).mappings().all()]

    formatted_schedule = []
    for s in schedule:
        formatted_schedule.append({
            "id": str(s["id"]),
            "day_of_week": int(s["day_of_week"]),
            "start_time": s["start_time"],
            "end_time": s["end_time"],
            "subjects": {"id": str(s["subject_id"]), "name": s["subject_name"]} if s["subject_id"] else None,
            "classrooms": {"id": str(s["class_id"]), "name": s["class_name"]} if s["class_id"] else None,
        })

    # 3. Recent assessments for this teacher's assigned subjects
    assessments = [dict(r) for r in db.execute(text("""
        SELECT DISTINCT a.id, a.name, a.max_score, a.assessment_type, a.date,
               a.created_at, s.name as subject_name
        FROM assessments a
        LEFT JOIN subjects s ON a.subject_id = s.id
        INNER JOIN teacher_assignments ta ON ta.subject_id = a.subject_id
        WHERE ta.user_id = :teacher_id AND a.tenant_id = :tenant_id
        ORDER BY a.created_at DESC LIMIT 5
    """), {"teacher_id": teacher_id, "tenant_id": tenant_id}).mappings().all()]

    formatted_assessments = []
    for a in assessments:
        formatted_assessments.append({
            "id": str(a["id"]),
            "name": a["name"],
            "max_score": float(a["max_score"]) if a["max_score"] else None,
            "type": a["assessment_type"],
            "date": a["date"].isoformat() if a["date"] and isinstance(a["date"], datetime) else a["date"],
            "subjects": {"name": a["subject_name"]} if a["subject_name"] else None
        })

    return {
        "assignments": formatted_assignments,
        "schedule": formatted_schedule,
        "assessments": formatted_assessments,
        **teacher_home(db, tenant_id=tenant_id, teacher_id=str(teacher_id)),
    }
