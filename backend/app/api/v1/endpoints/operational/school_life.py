import logging
import math
import base64
import html as html_mod
import re
import unicodedata
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import bindparam, column, select, table, text
from typing import List, Optional, Dict, Any, Tuple
from uuid import UUID, uuid4
from datetime import datetime, date, time, timezone
from pydantic import BaseModel, Field

from app.models.base import GUID
from app.models.job import Job
from app.models.assessment import Assessment as AssessmentModel
from app.models.grade import Grade as GradeModel
from app.models.student import Student as StudentModel, StudentStatus
from app.models.parent_student import ParentStudent as ParentStudentModel
from app.models.user import User as UserModel
from app.core.cycle_scope import (
    class_scope_sql, is_cycle_restricted, is_student_scope_restricted, require_class_in_scope, require_classes_in_scope,
    require_assessment_in_scope, require_student_in_scope, require_students_in_scope,
    scoped_class_ids, student_scope_clause, student_scope_sql, without_teacher_rule,
)
from app.core.database import get_db
from app.core.jobs import enqueue_job
from app.core.security import get_current_user, require_permission
from app.core.ssrf_protection import get_weasyprint_safe_url_fetcher
from app.core.tenant_resolution import resolve_current_tenant_id
from app.schemas.school_life import (
    Assessment, AssessmentCreate, AssessmentUpdate,
    Grade, GradeCreate, GradeUpdate,
    Attendance, AttendanceCreate, AttendanceUpdate,
    SchoolEvent, SchoolEventCreate, SchoolEventUpdate,
    StudentCheckIn, StudentCheckInCreate
)
from app.crud import school_life as crud_sl
from app.utils.audit import log_audit
from app.services import appointments as appointments_svc
from app.services.academic_rules import (
    effective_rules, grade_color, mention_background, mention_for,
)
from app.core.teacher_scope import is_scoped_teacher, teacher_teaches_class
from app.core.tenant_refs import ensure_refs_in_tenant
from app.schemas.types import UUIDStr

logger = logging.getLogger(__name__)
router = APIRouter()
logger = logging.getLogger(__name__)

# --- Assessments ---

@router.get("/assessments/", response_model=List[Assessment])
def read_assessments(
    request: Request,
    db: Session = Depends(get_db),
    # Était get_current_user : tout compte listait les évaluations de
    # l'établissement. Aligné sur la canonique GET /assessments/ (2026-11-18) ;
    # le front n'appelle pas cette route.
    current_user: dict = Depends(require_permission("settings:read")),
):
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2c-2) : seules les évaluations des classes du compte.
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
    try:
        return crud_sl.get_assessments(db, tenant_id=tenant_id, scope_class_ids=scope_class_ids)
    except Exception as e:
        db.rollback()
        logger.error("Error reading assessments: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Operation failed. Please try again.")

@router.post("/assessments/", response_model=Assessment)
def create_assessment(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: AssessmentCreate,
    # SECURITY FIX (institutional-readiness audit, 2026-09): this endpoint
    # had NO permission check at all (get_current_user only) — any
    # authenticated user of any role, including STUDENT/PARENT/ALUMNI,
    # could create assessments for any tenant. delete_assessment() below
    # already requires settings:write, matching the sibling
    # academic/assessments.py router's own convention for assessment CRUD
    # — this just closes the gap on create/update to match.
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    # Périmètre par cycle (B2c-2) : ce schéma ne porte pas de classe, l'évaluation créée n'en
    # a donc pas ; une évaluation sans classe n'appartient à aucun cycle (compte restreint : 404,
    # utiliser POST /assessments/ qui exige une classe du périmètre).
    require_classes_in_scope(db, tenant_id, current_user, [getattr(obj_in, "class_id", None)])
    ensure_refs_in_tenant(db, tenant_id, ("subjects", obj_in.subject_id),
                          ("academic_years", obj_in.academic_year_id), ("terms", obj_in.term_id))
    try:
        return crud_sl.create_assessment(db, obj_in=obj_in, tenant_id=tenant_id)
    except Exception as e:
        db.rollback()
        logger.error("Error creating assessment: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create resource. Please check your input and try again.")

@router.put("/assessments/{assessment_id}/", response_model=Assessment)
def update_assessment(
    request: Request,
    assessment_id: UUID,
    *,
    db: Session = Depends(get_db),
    obj_in: AssessmentUpdate,
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Update a school life assessment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_assessment_in_scope(db, tenant_id, current_user, assessment_id)  # périmètre par cycle (B2c-2)
    result = crud_sl.update_assessment(db, assessment_id=assessment_id, obj_in=obj_in, tenant_id=tenant_id)
    if not result:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return result

@router.delete("/assessments/{assessment_id}/")
def delete_assessment(
    request: Request,
    assessment_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete a school life assessment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_assessment_in_scope(db, tenant_id, current_user, assessment_id)  # périmètre par cycle (B2c-2)
    assessment = db.query(AssessmentModel).filter(
        AssessmentModel.id == assessment_id,
        AssessmentModel.tenant_id == tenant_id,
    ).with_for_update().first()
    if not assessment:
        db.rollback()
        raise HTTPException(status_code=404, detail="Assessment not found")
    if db.query(GradeModel.id).filter(GradeModel.assessment_id == assessment_id).first():
        db.rollback()
        raise HTTPException(status_code=409, detail="Assessment has recorded grades; deletion is not allowed")
    db.delete(assessment)
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="DELETE_SCHOOL_LIFE_ASSESSMENT", resource_type="ASSESSMENT",
              resource_id=str(assessment_id))
    db.commit()
    return {"status": "success"}

# --- Grades ---

def _allowed_student_ids_for_caller(db: Session, *, current_user: dict, tenant_id: str) -> Optional[set]:
    """Ownership scoping (institutional-readiness audit, 2026-09): mirrors
    the filter academic/grades.py::list_grades and academic/attendance.py's
    own helper of the same name already apply. Without this, a STUDENT,
    PARENT or ALUMNI calling this school-life-scoped mirror route with no
    student_id filter got every grade/attendance record in the tenant.
    ALUMNI is included alongside STUDENT (an alumnus's historical record
    stays in the same `students` row, status GRADUATED — see StudentStatus
    — matched the same way via user_id/email) since the frontend grants
    ALUMNI grades:read for their own report card, never for the tenant's
    current students. Returns None for a privileged caller (no
    restriction), or the set of student ids the caller may see (possibly
    empty)."""
    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
                          "DEPARTMENT_HEAD", "SECRETARY", "STAFF"}
    if privileged or not (roles & {"STUDENT", "PARENT", "ALUMNI"}):
        return None
    user_id = current_user.get("id")
    allowed_ids = set()
    if roles & {"STUDENT", "ALUMNI"}:
        rows = db.execute(text(
            "SELECT id FROM students WHERE tenant_id = :tid AND (user_id = :uid "
            "OR email = (SELECT email FROM users WHERE id = :uid))"
        ), {"tid": tenant_id, "uid": user_id}).fetchall()
        allowed_ids.update(str(r[0]) for r in rows)
    if "PARENT" in roles:
        rows = db.execute(text(
            "SELECT student_id FROM parent_students WHERE tenant_id = :tid AND parent_id = :uid"
        ), {"tid": tenant_id, "uid": user_id}).fetchall()
        allowed_ids.update(str(r[0]) for r in rows)
    return allowed_ids


@router.get("/grades/", response_model=List[Grade])
def read_grades(
    request: Request,
    student_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): this endpoint
    # had NO permission check at all (get_current_user only) — any
    # authenticated user of any role could omit student_id and receive
    # every grade in the tenant. grades:read matches this file's own
    # create/update/delete handlers' grades:write convention and academic/
    # grades.py's canonical route.
    current_user: dict = Depends(require_permission("grades:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2c-2) : la note suit l'élève (filtre avant tout retour).
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
    allowed_ids = _allowed_student_ids_for_caller(db, current_user=current_user, tenant_id=tenant_id)
    if allowed_ids is not None:
        if student_id is not None:
            if str(student_id) not in allowed_ids:
                return []
        elif len(allowed_ids) == 1:
            student_id = UUID(next(iter(allowed_ids)))
        elif not allowed_ids:
            return []
        else:
            # PARENT of several children with no explicit filter: aggregate.
            results = []
            for sid in allowed_ids:
                results.extend(crud_sl.get_grades(db, tenant_id=tenant_id, student_id=UUID(sid),
                                                  scope_class_ids=scope_class_ids))
            return results
    try:
        return crud_sl.get_grades(db, tenant_id=tenant_id, student_id=student_id,
                                  scope_class_ids=scope_class_ids)
    except Exception as e:
        db.rollback()
        logger.error("Error reading grades: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Operation failed. Please try again.")

@router.post("/grades/", response_model=Grade)
def create_grade(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: GradeCreate,
    # SECURITY FIX (institutional-readiness audit, 2026-09): NO permission
    # check at all previously — any authenticated user, including STUDENT
    # or PARENT, could create/edit grades for any student in the tenant
    # (e.g. a STUDENT giving themselves a grade). grades:write matches
    # both TEACHER's actual ROLE_PERMISSIONS grant and the canonical
    # academic/grades.py router's own convention for grade CRUD — the
    # frontend never calls this school-life-scoped route for writes
    # (grep confirms zero POST/PUT callers), so this closes a real gap
    # with no legitimate workflow depending on the old open access.
    current_user: dict = Depends(require_permission("grades:write")),
):
    # 2026-11-11 (CRAWL-W) : ni FK ni périmètre enseignant n'étaient vérifiés
    # ici, contrairement à POST /grades/ — mêmes contrôles que la route canonique.
    from app.api.v1.endpoints.academic.grades import (
        _ensure_assessment_session_writable, _require_grade_write_in_scope,
        _require_teacher_grade_write_scope,
    )
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2c-2), avant toute écriture : l'élève ET l'évaluation (donc sa classe).
    _require_grade_write_in_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[obj_in.student_id], assessment_ids=[obj_in.assessment_id],
    )
    ensure_refs_in_tenant(db, tenant_id, ("students", obj_in.student_id),
                          ("assessments", obj_in.assessment_id), ("subjects", obj_in.subject_id))
    _ensure_assessment_session_writable(db, tenant_id=tenant_id, assessment_id=obj_in.assessment_id)
    _require_teacher_grade_write_scope(db, tenant_id=tenant_id, current_user=current_user,
                                       student_id=obj_in.student_id, assessment_id=obj_in.assessment_id)
    try:
        return crud_sl.create_grade(db, obj_in=obj_in, tenant_id=tenant_id)
    except Exception as e:
        db.rollback()
        logger.error("Error creating grade: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create resource. Please check your input and try again.")

@router.put("/grades/{grade_id}/", response_model=Grade)
def update_grade(
    request: Request,
    grade_id: UUID,
    *,
    db: Session = Depends(get_db),
    obj_in: GradeUpdate,
    current_user: dict = Depends(require_permission("grades:write")),
):
    """Update a school life grade."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    from app.api.v1.endpoints.academic.grades import (
        _ensure_assessment_session_writable, _require_grade_write_in_scope,
        _require_teacher_grade_write_scope,
    )
    from app.crud import grade as crud_grade
    from app.schemas.grade import GradeUpdate as AcademicGradeUpdate

    current = db.query(GradeModel).filter(
        GradeModel.id == grade_id, GradeModel.tenant_id == tenant_id,
    ).with_for_update().first()
    if not current:
        raise HTTPException(status_code=404, detail="Grade not found")
    # Périmètre par cycle (B2c-2) : élève et évaluation actuels (le schéma de mise à jour ne
    # permet pas de les changer) ; même 404 qu'une note inexistante.
    _require_grade_write_in_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[current.student_id], assessment_ids=[current.assessment_id],
        not_found="Grade not found",
    )
    _require_teacher_grade_write_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_id=current.student_id, assessment_id=current.assessment_id,
    )
    _ensure_assessment_session_writable(db, tenant_id=tenant_id, assessment_id=current.assessment_id)

    patch = obj_in.model_dump(exclude_unset=True)
    for field in ("score", "max_score", "coefficient"):
        if field in patch and (patch[field] is None or not math.isfinite(patch[field])):
            raise HTTPException(status_code=422, detail=f"Valeur numérique finie requise pour {field}")
    try:
        update = AcademicGradeUpdate.model_validate(patch)
        result = crud_grade.update_grade(db, grade_id, update, tenant_id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail="Valeur de note ou de barème invalide") from exc
    if not result:
        raise HTTPException(status_code=404, detail="Grade not found")
    return result

@router.delete("/grades/{grade_id}/")
def delete_grade(
    request: Request,
    grade_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete a school life grade."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    from app.models import Grade as GradeModel
    grade_obj = db.query(GradeModel).filter(GradeModel.id == grade_id, GradeModel.tenant_id == tenant_id).first()
    if not grade_obj:
        raise HTTPException(status_code=404, detail="Grade not found")
    from app.api.v1.endpoints.academic.grades import (
        _ensure_assessment_session_writable, _require_grade_write_in_scope,
    )
    _require_grade_write_in_scope(  # périmètre par cycle (B2c-2)
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[grade_obj.student_id], assessment_ids=[grade_obj.assessment_id],
        not_found="Grade not found",
    )
    _ensure_assessment_session_writable(db, tenant_id=tenant_id, assessment_id=grade_obj.assessment_id)
    db.delete(grade_obj)
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="DELETE_SCHOOL_LIFE_GRADE", resource_type="GRADE",
              resource_id=str(grade_id))
    db.commit()
    return {"status": "success"}

# --- Attendance ---

def _require_attendance_record_in_scope(db: Session, *, current_user: dict, tenant_id: str, att) -> None:
    """Périmètre par cycle (B2c-2) : l'élève ET la classe de la présence existante doivent être
    dans le périmètre (une présence sans classe n'appartient à aucun cycle). Même 404 qu'une
    présence inexistante : aucun oracle d'existence."""
    if not is_cycle_restricted(current_user):
        return
    try:
        require_students_in_scope(db, tenant_id, current_user, [att.student_id])
        require_classes_in_scope(db, tenant_id, current_user, [att.classroom_id])
    except HTTPException:
        raise HTTPException(status_code=404, detail="Attendance record not found") from None


def _teacher_may_modify(db: Session, *, current_user: dict, tenant_id: str, classroom_id: Optional[str]) -> bool:
    """Ownership scoping (institutional-readiness audit, 2026-09): mirrors
    academic/attendance.py's helper of the same name — see there for the
    full rationale. Duplicated per-file per this codebase's existing
    convention (e.g. _allowed_student_ids_for_caller above)."""
    # 2026-10-12 : affectation OU emploi du temps (app/core/teacher_scope.py) —
    # avant, l'emploi du temps seul : un enseignant affecté mais non planifié
    # saisissait une présence puis ne pouvait plus la corriger.
    if not is_scoped_teacher(current_user):
        return True
    if not classroom_id:
        return True
    return teacher_teaches_class(db, tenant_id=tenant_id, user_id=current_user.get("id"),
                                 class_id=classroom_id)


@router.get("/attendance/", response_model=List[Attendance])
def read_attendance(
    request: Request,
    student_ids: List[UUID] = Query(None),
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): this endpoint
    # had NO permission check at all (get_current_user only) — any
    # authenticated user of any role could omit student_ids and receive
    # every attendance record (including absence reasons) in the tenant.
    current_user: dict = Depends(require_permission("attendance:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)  # périmètre par cycle (B2c-2)
    allowed_ids = _allowed_student_ids_for_caller(db, current_user=current_user, tenant_id=tenant_id)
    if allowed_ids is not None:
        if student_ids:
            requested = {str(sid) for sid in student_ids}
            if not requested <= allowed_ids:
                return []
        elif not allowed_ids:
            return []
        else:
            student_ids = [UUID(sid) for sid in allowed_ids]
    try:
        return crud_sl.get_attendance(db, tenant_id=tenant_id, student_ids=student_ids,
                                      scope_class_ids=scope_class_ids)
    except Exception as e:
        db.rollback()
        logger.error("Error reading attendance: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Operation failed. Please try again.")

@router.post("/attendance/", response_model=Attendance)
def create_attendance(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: AttendanceCreate,
    # SECURITY FIX (institutional-readiness audit, 2026-09): NO permission
    # check at all previously — any authenticated user, including STUDENT
    # or PARENT, could mark attendance for any student in the tenant (e.g.
    # a STUDENT marking themselves present). attendance:write matches
    # TEACHER's actual ROLE_PERMISSIONS grant and academic/attendance.py's
    # own convention — frontend never calls this route for writes (grep
    # confirms zero POST/PUT callers), so no legitimate workflow depends
    # on the old open access.
    current_user: dict = Depends(require_permission("attendance:write")),
):
    # 2026-11-11 (CRAWL-W) : mêmes contrôles que POST /attendance/ (FK du
    # tenant, enseignant limité à ses classes).
    from app.api.v1.endpoints.academic.attendance import (
        _require_attendance_write_in_scope, _teacher_may_create,
    )
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2c-2), avant toute écriture : l'élève ET la classe.
    _require_attendance_write_in_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[obj_in.student_id], classroom_ids=[obj_in.classroom_id],
    )
    ensure_refs_in_tenant(db, tenant_id, ("students", obj_in.student_id),
                          ("subjects", obj_in.subject_id), ("classes", obj_in.classroom_id))
    if not _teacher_may_create(db, current_user=current_user, tenant_id=tenant_id,
                               classroom_id=str(obj_in.classroom_id) if obj_in.classroom_id else None):
        raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")
    try:
        return crud_sl.create_attendance(db, obj_in=obj_in, tenant_id=tenant_id)
    except Exception as e:
        db.rollback()
        logger.error("Error creating attendance: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create resource. Please check your input and try again.")

@router.put("/attendance/{attendance_id}/", response_model=Attendance)
def update_attendance(
    request: Request,
    attendance_id: UUID,
    *,
    db: Session = Depends(get_db),
    obj_in: AttendanceUpdate,
    current_user: dict = Depends(require_permission("attendance:write")),
):
    """Update an attendance record."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        from app.models import Attendance as AttendanceModel
        att = db.query(AttendanceModel).filter(
            AttendanceModel.id == attendance_id,
            AttendanceModel.tenant_id == tenant_id
        ).first()
        if not att:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        _require_attendance_record_in_scope(db, current_user=current_user, tenant_id=tenant_id, att=att)
        # SECURITY FIX (institutional-readiness audit, 2026-09): mirrors
        # academic/attendance.py::_teacher_may_modify — a TEACHER holds
        # attendance:write tenant-wide, so without this any teacher could
        # edit another teacher's class's attendance via this route too.
        if not _teacher_may_modify(
            db, current_user=current_user, tenant_id=tenant_id,
            classroom_id=str(att.classroom_id) if att.classroom_id else None,
        ):
            raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")
        update_data = obj_in.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(att, field, value)
        db.add(att)
        db.commit()
        db.refresh(att)
        return att
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")

@router.delete("/attendance/{attendance_id}/")
def delete_attendance(
    request: Request,
    attendance_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete an attendance record."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        from app.models import Attendance as AttendanceModel
        att = db.query(AttendanceModel).filter(
            AttendanceModel.id == attendance_id,
            AttendanceModel.tenant_id == tenant_id
        ).first()
        if not att:
            raise HTTPException(status_code=404, detail="Attendance record not found")
        _require_attendance_record_in_scope(db, current_user=current_user, tenant_id=tenant_id, att=att)
        db.delete(att)
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="DELETE_ATTENDANCE", resource_type="ATTENDANCE",
                  resource_id=str(attendance_id))
        db.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")

# --- Events ---

@router.get("/events/", response_model=List[SchoolEvent])
def read_events(
    request: Request,
    start_after: Optional[datetime] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        return crud_sl.get_events(db, tenant_id=resolve_current_tenant_id(request, current_user, db), start_after=start_after)
    except Exception as e:
        db.rollback()
        logger.error("Error reading events: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/events/", response_model=SchoolEvent)
def create_event(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: SchoolEventCreate,
    # SECURITY FIX (institutional-readiness audit, 2026-09): NO permission
    # check at all previously — any authenticated user of any role could
    # create school-wide calendar events. update_event()/delete_event()
    # below already require settings:write; this closes the gap on
    # create to match its own siblings (real caller: SchoolCalendar.tsx,
    # an admin-only page).
    current_user: dict = Depends(require_permission("settings:write")),
):
    try:
        return crud_sl.create_event(db, obj_in=obj_in, tenant_id=resolve_current_tenant_id(request, current_user, db))
    except Exception as e:
        db.rollback()
        logger.error("Error creating event: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.put("/events/{event_id}/", response_model=SchoolEvent)
def update_event(
    request: Request,
    event_id: UUID,
    *,
    db: Session = Depends(get_db),
    obj_in: SchoolEventUpdate,
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Update a school event."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        event = crud_sl.update_event(db, event_id=event_id, obj_in=obj_in, tenant_id=tenant_id)
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="UPDATE_SCHOOL_EVENT", resource_type="SCHOOL_EVENT",
                  resource_id=str(event_id))
        db.commit()
        db.refresh(event)
        return event
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating school event: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")

@router.delete("/events/{event_id}/")
def delete_event(
    request: Request,
    event_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Delete a school event."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        success = crud_sl.delete_event(db, event_id=event_id, tenant_id=tenant_id)
        if not success:
            raise HTTPException(status_code=404, detail="Event not found")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="DELETE_SCHOOL_EVENT", resource_type="SCHOOL_EVENT",
                  resource_id=str(event_id))
        db.commit()
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error deleting school event: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")


def _ics_escape(value: str) -> str:
    """Escape a text value per RFC 5545 §3.3.11: backslash, comma,
    semicolon and embedded newlines must be escaped, in that order
    (escaping the backslash first, so it doesn't double-escape the
    backslashes just introduced for the other characters)."""
    return (
        value.replace("\\", "\\\\")
        .replace(",", "\\,")
        .replace(";", "\\;")
        .replace("\n", "\\n")
    )


def _ics_datetime(dt: datetime) -> str:
    """Floating local time (no Z suffix, no VTIMEZONE) — school events are
    naive datetimes in this schema (SchoolEvent.start_date/end_date have
    no timezone column), so the honest RFC 5545 representation is a
    floating time, not a fabricated UTC/timezone claim."""
    return dt.strftime("%Y%m%dT%H%M%S")


def _ics_date(dt: datetime) -> str:
    """All-day event date, per RFC 5545 §3.8.5.4 (DTSTART;VALUE=DATE)."""
    return dt.strftime("%Y%m%d")


@router.get("/events/export.ics")
def export_events_ics(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    GET /school-life/events/export.ics

    Feuille de route stratégique, Horizon 1 : export du calendrier
    scolaire au format iCalendar standard (RFC 5545) — un parent ou un
    enseignant peut s'abonner à cette URL depuis Google Calendar, Outlook
    ou Apple Calendar, ou l'importer une fois, sans intégration
    propriétaire par fournisseur. Mêmes événements et même permission que
    GET /events/ (lecture simple, tous les utilisateurs authentifiés du
    tenant) — cet endpoint ne fait qu'un mise en forme différente des
    mêmes données, aucune nouvelle donnée exposée.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")

    events = crud_sl.get_events(db, tenant_id=tenant_id)

    tenant_stmt = text("SELECT name FROM tenants WHERE id = :tid").bindparams(bindparam("tid", type_=GUID()))
    tenant_row = db.execute(tenant_stmt, {"tid": tenant_id}).mappings().first()
    calendar_name = tenant_row["name"] if tenant_row else "Academy Guinéenne"

    # DTSTAMP is genuinely a UTC instant (per RFC 5545 §3.8.7.2, "the date
    # and time that the information was created"), unlike DTSTART/DTEND
    # above which are deliberately floating local time — so it gets the
    # "Z" suffix _ics_datetime() intentionally omits for those.
    now_stamp = _ics_datetime(datetime.now(timezone.utc)) + "Z"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Academy Guineenne//School Calendar//FR",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_ics_escape(calendar_name)}",
    ]

    for event in events:
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{event.id}@academy-guineenne")
        lines.append(f"DTSTAMP:{now_stamp}")
        lines.append(f"SUMMARY:{_ics_escape(event.title)}")

        if event.is_all_day:
            lines.append(f"DTSTART;VALUE=DATE:{_ics_date(event.start_date)}")
            end = event.end_date or event.start_date
            lines.append(f"DTEND;VALUE=DATE:{_ics_date(end)}")
        else:
            lines.append(f"DTSTART:{_ics_datetime(event.start_date)}")
            if event.end_date:
                lines.append(f"DTEND:{_ics_datetime(event.end_date)}")

        if event.location:
            lines.append(f"LOCATION:{_ics_escape(event.location)}")
        if event.description:
            lines.append(f"DESCRIPTION:{_ics_escape(event.description)}")
        if event.event_type:
            lines.append(f"CATEGORIES:{_ics_escape(event.event_type)}")

        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")

    # RFC 5545 §3.1 requires CRLF line endings.
    ics_content = "\r\n".join(lines) + "\r\n"

    return Response(
        content=ics_content,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="calendrier-scolaire.ics"'},
    )

# --- Appointment Slots (rendez-vous parents-enseignants, côté enseignant) ---
# Logique métier : app/services/appointments.py. Ici : contrôles d'accès.
# Un enseignant ne gère que SES créneaux et SES rendez-vous ; un titulaire de
# settings:write (direction / administration) gère ceux de tout enseignant de
# l'établissement.

class AppointmentSlotCreate(BaseModel):
    teacher_id: Optional[UUID] = None
    date: date
    start_time: time
    end_time: time
    max_appointments: int = Field(1, ge=1, le=20)
    # Lieu ou lien de visioconférence (pas de colonne dédiée).
    location: Optional[str] = Field(None, max_length=255)
    is_active: bool = True


class AppointmentSlotBulkCreate(BaseModel):
    slots: List[AppointmentSlotCreate] = Field(..., min_length=1, max_length=appointments_svc.MAX_BULK_SLOTS)


class AppointmentStatusUpdate(BaseModel):
    status: str = Field(..., min_length=1, max_length=20)


def _manages_all_teachers(current_user: dict) -> bool:
    from app.core.security import user_has_permission
    return user_has_permission(current_user, "settings:write")


def _require_own_slot_in_scope(current_user: dict, teacher_id) -> None:
    """Périmètre par cycle (B2c-2) : un compte restreint ne gère que SES créneaux
    (``teacher_id`` == lui-même) ; pour un autre enseignant, 404 identique à un créneau
    inexistant, avant toute écriture. Sans effet pour un compte non restreint."""
    if is_cycle_restricted(current_user) and str(teacher_id) != str(current_user.get("id")):
        raise HTTPException(status_code=404, detail="Créneau introuvable")


def _slot_owner(current_user: dict, requested: Optional[UUID]) -> str:
    """Enseignant propriétaire d'un créneau à créer : soi-même, sauf pour
    l'administration qui peut créer pour un autre enseignant."""
    own = str(current_user.get("id"))
    if requested is None or str(requested) == own:
        return own
    if not _manages_all_teachers(current_user):
        raise HTTPException(status_code=403, detail="Vous ne pouvez créer un créneau que pour vous-même")
    return str(requested)


def _check_teacher_in_tenant(db: Session, tenant_id: str, teacher_id: str) -> None:
    row = db.execute(
        text("SELECT 1 FROM users WHERE id = :uid AND tenant_id = :tid").bindparams(
            bindparam("uid", type_=GUID()), bindparam("tid", type_=GUID()),
        ),
        {"uid": teacher_id, "tid": tenant_id},
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Enseignant introuvable dans l'établissement")


def _insert_slot(db: Session, tenant_id: str, teacher_id: str, slot: AppointmentSlotCreate) -> Optional[str]:
    """Insère un créneau ; None si l'enseignant a déjà un créneau à la même
    date et heure de début (génération de semaine rejouée)."""
    if slot.end_time <= slot.start_time:
        raise HTTPException(status_code=422, detail="L'heure de fin doit suivre l'heure de début")
    exists = db.execute(
        text(
            "SELECT 1 FROM appointment_slots WHERE tenant_id = :tid AND teacher_id = :teacher_id "
            "AND date = :d AND start_time = :st"
        ).bindparams(bindparam("tid", type_=GUID()), bindparam("teacher_id", type_=GUID())),
        {"tid": tenant_id, "teacher_id": teacher_id, "d": slot.date, "st": slot.start_time},
    ).first()
    if exists:
        return None
    return str(db.execute(
        text(
            "INSERT INTO appointment_slots (id, tenant_id, teacher_id, date, start_time, end_time, "
            "max_appointments, location, is_active, created_at) "
            "VALUES (gen_random_uuid(), :tid, :teacher_id, :d, :st, :et, :maxa, :loc, :active, now()) RETURNING id"
        ).bindparams(bindparam("tid", type_=GUID()), bindparam("teacher_id", type_=GUID())),
        {
            "tid": tenant_id, "teacher_id": teacher_id, "d": slot.date, "st": slot.start_time,
            "et": slot.end_time, "maxa": slot.max_appointments, "loc": slot.location, "active": slot.is_active,
        },
    ).scalar())


@router.get("/appointment-slots/appointments/")
def list_teacher_appointments(
    request: Request,
    teacher_id: Optional[UUID] = None,
    status: Optional[str] = None,
    from_date: Optional[date] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """Rendez-vous des créneaux d'un enseignant. Un enseignant ne voit que les
    siens (avant : `teacher_id` facultatif, donc tous ceux de l'établissement) ;
    l'administration peut filtrer sur un enseignant ou tout voir."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not _manages_all_teachers(current_user):
        teacher_id = UUID(str(current_user.get("id")))
    items, _total = appointments_svc.list_appointments(
        db, tenant_id,
        teacher_id=str(teacher_id) if teacher_id else None,
        statuses=status.split(",") if status else None,
        date_from=from_date.isoformat() if from_date else None,
        limit=page_size, offset=(page - 1) * page_size,
        # Périmètre par cycle (B2c-2) : un rendez-vous d'élève hors périmètre n'est pas listé.
        # Enseignant : déjà limité à ses propres rendez-vous (``teacher_id`` ci-dessus).
        scope_class_ids=scoped_class_ids(db, tenant_id, without_teacher_rule(current_user)),
    )
    return items


@router.patch("/appointment-slots/appointments/{appointment_id}/")
def update_teacher_appointment_status(
    request: Request,
    appointment_id: UUID,
    body: AppointmentStatusUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Confirmer, clore, marquer absent ou annuler un rendez-vous (route
    appelée par AppointmentSlots.tsx mais absente jusqu'ici : 404)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    appointment = appointments_svc.get_appointment(db, tenant_id, str(appointment_id))
    # Périmètre par cycle (B2c-2) : un rendez-vous rattaché à un élève hors périmètre répond
    # comme un rendez-vous inexistant, avant le contrôle de propriété et toute écriture.
    if (appointment.get("student") or {}).get("id") is not None:
        try:
            require_student_in_scope(db, tenant_id, without_teacher_rule(current_user), appointment["student"]["id"])
        except HTTPException:
            raise HTTPException(status_code=404, detail="Rendez-vous introuvable") from None
    owner = (appointment["teacher"] or {}).get("id")
    if owner != str(current_user.get("id")) and not _manages_all_teachers(current_user):
        raise HTTPException(status_code=403, detail="Ce rendez-vous concerne un autre enseignant")
    new_status = body.status.upper()
    appointments_svc.change_status(db, tenant_id, str(appointment_id), appointment["status"], new_status)
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="UPDATE_APPOINTMENT_STATUS", resource_type="APPOINTMENT", resource_id=str(appointment_id),
        details={"from": appointment["status"], "to": new_status},
    )
    db.commit()
    return appointments_svc.get_appointment(db, tenant_id, str(appointment_id))


@router.get("/appointment-slots/")
def list_appointment_slots(
    request: Request,
    teacher_id: Optional[UUID] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    is_active: Optional[bool] = True,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """Créneaux de l'établissement, avec `booked_count` et `is_available`
    (calculés à partir des rendez-vous non annulés)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    items, total = appointments_svc.list_slots(
        db, tenant_id,
        teacher_id=str(teacher_id) if teacher_id else None,
        date_from=date_from.isoformat() if date_from else None,
        date_to=date_to.isoformat() if date_to else None,
        only_active=bool(is_active),
        limit=page_size, offset=(page - 1) * page_size,
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.post("/appointment-slots/", status_code=201)
def create_appointment_slot(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: AppointmentSlotCreate,
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Crée un créneau. Avant : tout titulaire de school_life:write pouvait le
    créer au nom d'un autre enseignant."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    teacher_id = _slot_owner(current_user, obj_in.teacher_id)
    _require_own_slot_in_scope(current_user, teacher_id)
    _check_teacher_in_tenant(db, tenant_id, teacher_id)
    slot_id = _insert_slot(db, tenant_id, teacher_id, obj_in)
    if slot_id is None:
        raise HTTPException(status_code=409, detail="Un créneau existe déjà à cette date et heure")
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="CREATE_APPOINTMENT_SLOT", resource_type="APPOINTMENT_SLOT", resource_id=slot_id,
    )
    db.commit()
    items, _ = appointments_svc.list_slots(db, tenant_id, teacher_id=teacher_id, only_active=False, limit=500)
    return next((s for s in items if s["id"] == slot_id), {"id": slot_id})


@router.post("/appointment-slots/bulk/", status_code=201)
def bulk_create_appointment_slots(
    *,
    request: Request,
    db: Session = Depends(get_db),
    body: AppointmentSlotBulkCreate,
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Génération d'une série de créneaux (« Générer la semaine »), en une
    seule transaction. Les créneaux déjà existants (même enseignant, date et
    heure de début) sont ignorés, pas dupliqués."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    created, skipped = [], 0
    checked: set[str] = set()
    # Périmètre par cycle : tout le lot est vérifié avant la première insertion (tout ou rien).
    for slot in body.slots:
        _require_own_slot_in_scope(current_user, _slot_owner(current_user, slot.teacher_id))
    for slot in body.slots:
        teacher_id = _slot_owner(current_user, slot.teacher_id)
        if teacher_id not in checked:
            _check_teacher_in_tenant(db, tenant_id, teacher_id)
            checked.add(teacher_id)
        slot_id = _insert_slot(db, tenant_id, teacher_id, slot)
        if slot_id is None:
            skipped += 1
        else:
            created.append(slot_id)
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="BULK_CREATE_APPOINTMENT_SLOTS", resource_type="APPOINTMENT_SLOT",
        details={"created": len(created), "skipped": skipped},
    )
    db.commit()
    return {"created": len(created), "skipped": skipped, "ids": created}


def _require_slot_without_out_of_scope_appointment(db: Session, tenant_id: str, current_user: dict, slot_id: str) -> None:
    if not is_cycle_restricted(current_user):
        return
    sql, binds = student_scope_sql(
        "a.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="slt",
    )
    hidden = db.execute(
        text(
            "SELECT 1 FROM appointments a WHERE a.slot_id = :sid AND a.tenant_id = :tid "
            f"AND a.student_id IS NOT NULL AND NOT ({sql}) LIMIT 1"
        ).bindparams(bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID()), *binds),
        {"sid": slot_id, "tid": tenant_id},
    ).first()
    if hidden:
        raise HTTPException(status_code=404, detail="Créneau introuvable")


@router.delete("/appointment-slots/{slot_id}/")
def delete_appointment_slot(
    request: Request,
    slot_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Supprime un créneau sans rendez-vous en cours (sinon 409 : annuler
    d'abord les rendez-vous). Un enseignant ne supprime que les siens."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    row = db.execute(
        text("SELECT teacher_id FROM appointment_slots WHERE id = :id AND tenant_id = :tid").bindparams(
            bindparam("id", type_=GUID()), bindparam("tid", type_=GUID()),
        ),
        {"id": str(slot_id), "tid": tenant_id},
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Créneau introuvable")
    _require_own_slot_in_scope(current_user, row[0])
    # Périmètre par cycle (B2c-2) : un créneau qui porte un rendez-vous (quel que soit son
    # statut) d'un élève hors périmètre répond comme un créneau inexistant : ni suppression,
    # ni message « rendez-vous en cours » qui révélerait ce rendez-vous.
    _require_slot_without_out_of_scope_appointment(db, tenant_id, current_user, str(slot_id))
    if str(row[0]) != str(current_user.get("id")) and not _manages_all_teachers(current_user):
        raise HTTPException(status_code=403, detail="Ce créneau appartient à un autre enseignant")
    if appointments_svc.active_appointment_count(db, tenant_id, str(slot_id)):
        raise HTTPException(status_code=409, detail="Ce créneau a des rendez-vous en cours : annulez-les d'abord")
    db.execute(
        text("DELETE FROM appointment_slots WHERE id = :id AND tenant_id = :tid").bindparams(
            bindparam("id", type_=GUID()), bindparam("tid", type_=GUID()),
        ),
        {"id": str(slot_id), "tid": tenant_id},
    )
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="DELETE_APPOINTMENT_SLOT", resource_type="APPOINTMENT_SLOT", resource_id=str(slot_id),
    )
    db.commit()
    return {"status": "success"}


# --- Bookable Resources & Bookings (src/pages/admin/Bookings.tsx) ---
# No SQLAlchemy ORM model (raw-SQL operational tables, see
# app/core/operational_tables.py), same pattern as appointment-slots above.
# Gated on school_life:read/write, matching the frontend nav item's own
# "rooms:read" permission (src/lib/permissions.ts grants it to
# TENANT_ADMIN/DIRECTOR/DEPARTMENT_HEAD/TEACHER/SECRETARY — same set now
# granted school_life:read/write in backend/app/core/security.py).

class BookableResourceIn(BaseModel):
    name: str
    description: Optional[str] = None
    resource_type: str = "room"
    location: Optional[str] = None
    capacity: Optional[int] = None
    requires_approval: bool = False
    available_start_time: str = "08:00"
    available_end_time: str = "18:00"
    min_duration_minutes: int = 30
    max_duration_minutes: int = 480


class BookableResourcePatch(BaseModel):
    is_active: Optional[bool] = None


class BookingIn(BaseModel):
    resource_id: UUID
    title: str
    description: Optional[str] = None
    start_time: datetime
    end_time: datetime


class BookingStatusUpdate(BaseModel):
    status: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None


def _serialize_resource(row) -> dict:
    return {
        "id": str(row.id), "tenant_id": str(row.tenant_id), "name": row.name,
        "description": row.description, "resource_type": row.resource_type,
        "location": row.location, "capacity": row.capacity,
        "requires_approval": row.requires_approval, "is_active": row.is_active,
        "available_days": list(row.available_days) if row.available_days else [],
        "available_start_time": str(row.available_start_time)[:5],
        "available_end_time": str(row.available_end_time)[:5],
        "min_duration_minutes": row.min_duration_minutes,
        "max_duration_minutes": row.max_duration_minutes,
    }


@router.get("/bookable-resources/")
def list_bookable_resources(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text("""
        SELECT * FROM bookable_resources WHERE tenant_id = :tid AND is_active = true
        ORDER BY name
    """), {"tid": tenant_id}).fetchall()
    return [_serialize_resource(r) for r in rows]


@router.post("/bookable-resources/", status_code=201)
def create_bookable_resource(
    resource: BookableResourceIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        row = db.execute(text("""
            INSERT INTO bookable_resources
                (tenant_id, name, description, resource_type, location, capacity,
                 requires_approval, available_start_time, available_end_time,
                 min_duration_minutes, max_duration_minutes)
            VALUES (:tid, :name, :description, :rtype, :location, :capacity,
                    :requires_approval, :start_time, :end_time, :min_dur, :max_dur)
            RETURNING *
        """), {
            "tid": tenant_id, "name": resource.name, "description": resource.description,
            "rtype": resource.resource_type, "location": resource.location,
            "capacity": resource.capacity, "requires_approval": resource.requires_approval,
            "start_time": resource.available_start_time, "end_time": resource.available_end_time,
            "min_dur": resource.min_duration_minutes, "max_dur": resource.max_duration_minutes,
        }).first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_BOOKABLE_RESOURCE", resource_type="BOOKABLE_RESOURCE",
                  resource_id=str(row.id))
        db.commit()
        return _serialize_resource(row)
    except Exception as e:
        db.rollback()
        logger.error("Error creating bookable resource: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.put("/bookable-resources/{resource_id}/")
def update_bookable_resource(
    resource_id: UUID,
    resource: BookableResourceIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    row = db.execute(text("""
        UPDATE bookable_resources SET name=:name, description=:description,
            resource_type=:rtype, location=:location, capacity=:capacity,
            requires_approval=:requires_approval, available_start_time=:start_time,
            available_end_time=:end_time, min_duration_minutes=:min_dur,
            max_duration_minutes=:max_dur, updated_at=NOW()
        WHERE id=:id AND tenant_id=:tid
        RETURNING *
    """), {
        "id": str(resource_id), "tid": tenant_id, "name": resource.name,
        "description": resource.description, "rtype": resource.resource_type,
        "location": resource.location, "capacity": resource.capacity,
        "requires_approval": resource.requires_approval,
        "start_time": resource.available_start_time, "end_time": resource.available_end_time,
        "min_dur": resource.min_duration_minutes, "max_dur": resource.max_duration_minutes,
    }).first()
    if not row:
        raise HTTPException(status_code=404, detail="Resource not found")
    db.commit()
    return _serialize_resource(row)


@router.patch("/bookable-resources/{resource_id}/")
def patch_bookable_resource(
    resource_id: UUID,
    patch: BookableResourcePatch,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Used by the frontend as a soft-delete (is_active=false)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    if patch.is_active is None:
        raise HTTPException(status_code=422, detail="No updatable fields provided")
    row = db.execute(text("""
        UPDATE bookable_resources SET is_active=:is_active, updated_at=NOW()
        WHERE id=:id AND tenant_id=:tid
        RETURNING *
    """), {"id": str(resource_id), "tid": tenant_id, "is_active": patch.is_active}).first()
    if not row:
        raise HTTPException(status_code=404, detail="Resource not found")
    db.commit()
    return _serialize_resource(row)


def _serialize_booking(row) -> dict:
    return {
        "id": str(row.id), "tenant_id": str(row.tenant_id), "resource_id": str(row.resource_id),
        "user_id": str(row.user_id), "title": row.title, "description": row.description,
        "start_time": row.start_time.isoformat(), "end_time": row.end_time.isoformat(),
        "status": row.status,
        "approved_by": str(row.approved_by) if row.approved_by else None,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "rejection_reason": row.rejection_reason,
        "resource": {"id": str(row.resource_id), "name": row.resource_name} if row.resource_name else None,
        "user": {
            "first_name": row.user_first_name, "last_name": row.user_last_name, "email": row.user_email,
        } if row.user_first_name is not None else None,
    }


_BOOKING_SELECT = """
    SELECT b.*, r.name AS resource_name,
           u.first_name AS user_first_name, u.last_name AS user_last_name, u.email AS user_email
    FROM bookings b
    LEFT JOIN bookable_resources r ON r.id = b.resource_id
    LEFT JOIN users u ON u.id = b.user_id
"""

# Bookings with these statuses hold a slot; a cancelled/rejected one doesn't
# block a new booking for the same time range.
_ACTIVE_BOOKING_STATUSES = ("pending", "approved")


@router.get("/bookings/")
def list_bookings(
    request: Request,
    resource_id: Optional[UUID] = None,
    status: Optional[str] = None,
    start_after: Optional[datetime] = None,
    start_before: Optional[datetime] = None,
    end_after: Optional[datetime] = None,
    check_conflicts: Optional[bool] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    filters = ["b.tenant_id = :tid"]
    params: Dict[str, Any] = {"tid": tenant_id}
    if resource_id:
        filters.append("b.resource_id = :resource_id")
        params["resource_id"] = str(resource_id)
    if status:
        filters.append("b.status = :status")
        params["status"] = status
    if start_after:
        filters.append("b.start_time >= :start_after")
        params["start_after"] = start_after
    if start_before:
        filters.append("b.start_time < :start_before")
        params["start_before"] = start_before
    if end_after:
        filters.append("b.end_time > :end_after")
        params["end_after"] = end_after

    if check_conflicts:
        # The frontend pre-checks for an overlap before booking (start_before
        # = the candidate slot's end, end_after = the candidate slot's
        # start) and expects a 409 when one already exists. This is
        # advisory only — create_booking() re-checks authoritatively so a
        # client that skips this call can never bypass the conflict rule.
        filters.append("b.status = ANY(:active_statuses)")
        params["active_statuses"] = list(_ACTIVE_BOOKING_STATUSES)
        conflict = db.execute(text(f"SELECT 1 FROM bookings b WHERE {' AND '.join(filters)} LIMIT 1"), params).first()
        if conflict:
            raise HTTPException(status_code=409, detail="This time slot is already booked")
        return []

    rows = db.execute(text(f"{_BOOKING_SELECT} WHERE {' AND '.join(filters)} ORDER BY b.start_time"), params).fetchall()
    return [_serialize_booking(r) for r in rows]


@router.post("/bookings/", status_code=201)
def create_booking(
    booking: BookingIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    if booking.end_time <= booking.start_time:
        raise HTTPException(status_code=422, detail="end_time must be after start_time")

    resource = db.execute(text(
        "SELECT id, requires_approval FROM bookable_resources WHERE id = :id AND tenant_id = :tid AND is_active = true"
    ), {"id": str(booking.resource_id), "tid": tenant_id}).first()
    if not resource:
        raise HTTPException(status_code=404, detail="Resource not found")

    # Authoritative conflict check — never trust the client's own
    # check_conflicts pre-check above.
    conflict = db.execute(text("""
        SELECT 1 FROM bookings
        WHERE resource_id = :resource_id AND tenant_id = :tid
          AND status = ANY(:active_statuses)
          AND start_time < :end_time AND end_time > :start_time
        LIMIT 1
    """), {
        "resource_id": str(booking.resource_id), "tid": tenant_id,
        "active_statuses": list(_ACTIVE_BOOKING_STATUSES),
        "start_time": booking.start_time, "end_time": booking.end_time,
    }).first()
    if conflict:
        raise HTTPException(status_code=409, detail="This time slot is already booked")

    try:
        status = "pending" if resource.requires_approval else "approved"
        inserted = db.execute(text("""
            INSERT INTO bookings
                (tenant_id, resource_id, user_id, title, description, start_time, end_time, status)
            VALUES (:tid, :resource_id, :user_id, :title, :description, :start_time, :end_time, :status)
            RETURNING id
        """), {
            "tid": tenant_id, "resource_id": str(booking.resource_id),
            "user_id": current_user.get("id"), "title": booking.title,
            "description": booking.description, "start_time": booking.start_time,
            "end_time": booking.end_time, "status": status,
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_BOOKING", resource_type="BOOKING", resource_id=str(inserted["id"]))
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Error creating booking: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")

    row = db.execute(text(f"{_BOOKING_SELECT} WHERE b.id = :id"), {"id": str(inserted["id"])}).first()
    return _serialize_booking(row)


@router.put("/bookings/{booking_id}/")
def update_booking_status(
    booking_id: UUID,
    update: BookingStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    fields = update.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=422, detail="No updatable fields provided")
    set_clause = ", ".join(f"{col}=:{col}" for col in fields)
    row = db.execute(text(f"""
        UPDATE bookings SET {set_clause}, updated_at=NOW()
        WHERE id=:id AND tenant_id=:tid
        RETURNING id
    """), {**fields, "id": str(booking_id), "tid": tenant_id}).first()
    if not row:
        raise HTTPException(status_code=404, detail="Booking not found")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="UPDATE_BOOKING_STATUS", resource_type="BOOKING", resource_id=str(booking_id))
    db.commit()
    result = db.execute(text(f"{_BOOKING_SELECT} WHERE b.id = :id"), {"id": str(booking_id)}).first()
    return _serialize_booking(result)


# --- Check-Ins ---

def _check_session_class(db: Session, *, tenant_id: str, current_user: dict,
                         class_id: Optional[UUID], subject_id: Optional[UUID] = None) -> None:
    """Séance de pointage : classe et matière de l'établissement courant, et
    un enseignant ne pointe que ses propres classes.

    2026-11-11 (CRAWL-W) : classroom_id/class_id/subject_id étaient insérés
    tels quels — une séance pouvait viser la classe d'un autre établissement
    (la contrainte de clé étrangère ne passe pas par la RLS) ou une classe
    que l'enseignant n'a pas."""
    ensure_refs_in_tenant(db, tenant_id, ("classes", class_id), ("subjects", subject_id))
    if is_scoped_teacher(current_user) and not (
        class_id and teacher_teaches_class(db, tenant_id=tenant_id, user_id=current_user.get("id"),
                                           class_id=str(class_id))
    ):
        raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")


class CheckInSessionCreate(BaseModel):
    classroom_id: Optional[UUID] = None
    notes: Optional[str] = None


# Permissions audit (2026-09): the TEACHER "Badges" QR check-in page
# (ClassSessionAttendance.tsx) filters/reads sessions by `class_id`, but the
# table column is `classroom_id` — aliased in every SELECT below so the
# response shape matches what the frontend has always expected.
_SESSION_SELECT_COLUMNS = (
    "id, tenant_id, teacher_id, classroom_id AS class_id, subject_id, "
    "session_date, start_time, end_time, status, notes, created_at, updated_at"
)


@router.get("/check-ins/sessions/")
def list_check_in_sessions(
    request: Request,
    teacher_id: Optional[str] = None,
    class_id: Optional[str] = None,
    subject_id: Optional[str] = None,
    session_date: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """List check-in sessions with pagination and filters."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        # SECURITY: WHERE clauses built from developer-controlled literals, not user-supplied SQL.
        # All filter values are passed as bound parameters (safe from injection).
        conditions = ["tenant_id = :tid"]
        params: Dict[str, Any] = {"tid": tenant_id}
        scope_binds: list = []
        if is_cycle_restricted(current_user):
            # Périmètre par cycle (B2c-2) : séances des seules classes du compte (une séance sans
            # classe n'appartient à aucun cycle) ; filtre avant comptage et pagination.
            scope_sql, scope_binds = class_scope_sql(
                "classroom_id", scoped_class_ids(db, tenant_id, current_user), tag="cis",
            )
            conditions.append(scope_sql)
        elif is_scoped_teacher(current_user):
            # Un enseignant voit les séances de ses classes et celles qu'il a lui-même ouvertes.
            scope_sql, scope_binds = class_scope_sql(
                "classroom_id", scoped_class_ids(db, tenant_id, current_user), tag="cis",
            )
            conditions.append(f"({scope_sql} OR teacher_id = :own_teacher_id)")
            params["own_teacher_id"] = str(current_user["id"])
        if teacher_id:
            conditions.append("teacher_id = :teacher_id")
            params["teacher_id"] = teacher_id
        if class_id:
            conditions.append("classroom_id = :class_id")
            params["class_id"] = class_id
        if subject_id:
            conditions.append("subject_id = :subject_id")
            params["subject_id"] = subject_id
        if session_date:
            conditions.append("session_date = :session_date")
            params["session_date"] = session_date
        if status:
            conditions.append("UPPER(status) = UPPER(:status)")
            params["status"] = status

        where = " AND ".join(conditions)
        offset = (page - 1) * page_size

        count_row = db.execute(
            text(f"SELECT COUNT(*) FROM check_in_sessions WHERE {where}").bindparams(*scope_binds), params
        ).scalar()

        rows = db.execute(
            text(f"SELECT {_SESSION_SELECT_COLUMNS} FROM check_in_sessions WHERE {where} ORDER BY session_date DESC, created_at DESC, id DESC LIMIT :lim OFFSET :off").bindparams(*scope_binds),
            {**params, "lim": page_size, "off": offset},
        ).fetchall()

        return {
            "items": [dict(r._mapping) for r in rows],
            "total": count_row,
            "page": page,
            "page_size": page_size,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error listing check-in sessions: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/check-ins/sessions/")
def create_check_in_session(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: CheckInSessionCreate,
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Start a new check-in session."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    # Périmètre par cycle (B2c-2), avant toute écriture : la classe doit être dans le périmètre.
    require_classes_in_scope(db, tenant_id, current_user, [obj_in.classroom_id])
    _check_session_class(db, tenant_id=tenant_id, current_user=current_user,
                         class_id=obj_in.classroom_id)
    try:
        session_id = str(uuid4())
        db.execute(
            text("""
                INSERT INTO check_in_sessions (id, tenant_id, teacher_id, classroom_id, status, notes)
                VALUES (:id, :tid, :teacher_id, :classroom_id, 'ACTIVE', :notes)
            """),
            {
                "id": session_id,
                "tid": tenant_id,
                "teacher_id": current_user.get("id"),
                "classroom_id": obj_in.classroom_id,
                "notes": obj_in.notes,
            },
        )
        log_audit(
            db, user_id=current_user.get("id"), tenant_id=tenant_id,
            action="CREATE_CHECK_IN_SESSION", resource_type="CHECK_IN_SESSION",
            resource_id=session_id,
        )
        db.commit()
        row = db.execute(
            text(f"SELECT {_SESSION_SELECT_COLUMNS} FROM check_in_sessions WHERE id = :id"), {"id": session_id}
        ).first()
        return dict(row._mapping) if row else {"id": session_id}
    except Exception as e:
        db.rollback()
        logger.error("Error creating check-in session: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


class CheckInSessionStart(BaseModel):
    class_id: UUID
    subject_id: Optional[UUID] = None
    session_date: Optional[date] = None
    start_time: Optional[time] = None


@router.post("/check-ins/sessions/start/")
def start_check_in_session(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: CheckInSessionStart,
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Start a live QR check-in session for a class/subject — the TEACHER
    "Badges" page's real entry point (permissions audit, 2026-09: this
    route never existed, so every session start 404'd). `teacher_id` is
    always the caller, never a client-supplied value."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    require_class_in_scope(db, tenant_id, current_user, obj_in.class_id)  # périmètre par cycle (B2c-2)
    _check_session_class(db, tenant_id=tenant_id, current_user=current_user,
                         class_id=obj_in.class_id, subject_id=obj_in.subject_id)
    try:
        session_id = str(uuid4())
        db.execute(
            text("""
                INSERT INTO check_in_sessions
                    (id, tenant_id, teacher_id, classroom_id, subject_id, session_date, start_time, status)
                VALUES (:id, :tid, :teacher_id, :class_id, :subject_id, :session_date, :start_time, 'ACTIVE')
            """),
            {
                "id": session_id,
                "tid": tenant_id,
                "teacher_id": current_user.get("id"),
                "class_id": str(obj_in.class_id),
                "subject_id": str(obj_in.subject_id) if obj_in.subject_id else None,
                "session_date": obj_in.session_date or date.today(),
                "start_time": obj_in.start_time or datetime.now().time(),
            },
        )
        log_audit(
            db, user_id=current_user.get("id"), tenant_id=tenant_id,
            action="START_CHECK_IN_SESSION", resource_type="CHECK_IN_SESSION",
            resource_id=session_id,
        )
        db.commit()
        row = db.execute(
            text(f"SELECT {_SESSION_SELECT_COLUMNS} FROM check_in_sessions WHERE id = :id"), {"id": session_id}
        ).first()
        return dict(row._mapping) if row else {"id": session_id}
    except Exception as e:
        db.rollback()
        logger.error("Error starting check-in session: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


class CheckInSessionEnd(BaseModel):
    end_time: Optional[time] = None


def _require_check_in_session_in_scope(db: Session, tenant_id: str, current_user: dict, session_id) -> None:
    """Périmètre par cycle (B2c-2) : la classe de la séance doit être dans le périmètre (une
    séance sans classe n'appartient à aucun cycle). Même 404 qu'une séance inexistante. Sans
    effet pour un compte non restreint."""
    if not is_cycle_restricted(current_user):
        return
    try:
        parsed = UUID(str(session_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Session introuvable") from None
    row = db.execute(
        text("SELECT classroom_id FROM check_in_sessions WHERE id = :id AND tenant_id = :tid"),
        {"id": str(parsed), "tid": tenant_id},
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Session introuvable")
    require_classes_in_scope(db, tenant_id, current_user, [row[0]], detail="Session introuvable")


@router.patch("/check-ins/sessions/{session_id}/end/")
def end_check_in_session(
    *,
    request: Request,
    session_id: UUID,
    db: Session = Depends(get_db),
    obj_in: CheckInSessionEnd = CheckInSessionEnd(),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """End a live QR check-in session (permissions audit, 2026-09: this
    route never existed either, so a started session could never be
    closed)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    _require_check_in_session_in_scope(db, tenant_id, current_user, session_id)  # périmètre par cycle (B2c-2)
    try:
        result = db.execute(
            text("""
                UPDATE check_in_sessions
                SET status = 'COMPLETED', end_time = :end_time, updated_at = now()
                WHERE id = :id AND tenant_id = :tid
            """),
            {"id": str(session_id), "tid": tenant_id, "end_time": obj_in.end_time or datetime.now().time()},
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Session introuvable")
        log_audit(
            db, user_id=current_user.get("id"), tenant_id=tenant_id,
            action="END_CHECK_IN_SESSION", resource_type="CHECK_IN_SESSION",
            resource_id=str(session_id),
        )
        db.commit()
        row = db.execute(
            text(f"SELECT {_SESSION_SELECT_COLUMNS} FROM check_in_sessions WHERE id = :id"), {"id": str(session_id)}
        ).first()
        return dict(row._mapping) if row else {"id": str(session_id)}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error ending check-in session: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/check-ins/assignments/")
def list_check_in_assignments(
    request: Request,
    session_id: Optional[str] = None,
    student_id: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:read")),
):
    """List check-in assignments with pagination and filters."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        # SECURITY: Filter values are whitelisted to prevent SQL injection.
        # All column literals are developer-controlled; user values use bound params.
        ALLOWED_ASSIGNMENT_STATUSES = {"PENDING", "COMPLETED", "SKIPPED", "ABSENT"}
        conditions = ["ca.tenant_id = :tid"]
        params: Dict[str, Any] = {"tid": tenant_id}
        scope_binds: list = []
        if is_student_scope_restricted(current_user):
            # Périmètre par cycle (B2c-2) : les affectations des seuls élèves du périmètre.
            scope_sql, scope_binds = student_scope_sql(
                "ca.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="cia",
            )
            conditions.append(scope_sql)
        if session_id:
            conditions.append("ca.session_id = :session_id")
            params["session_id"] = session_id
        if student_id:
            conditions.append("ca.student_id = :student_id")
            params["student_id"] = student_id
        if status:
            # SECURITY: Validate status against whitelist to prevent invalid values
            if status not in ALLOWED_ASSIGNMENT_STATUSES:
                raise HTTPException(400, detail=f"Invalid filter value: {status}")
            conditions.append("ca.status = :status")
            params["status"] = status

        where = " AND ".join(conditions)
        offset = (page - 1) * page_size

        count_row = db.execute(
            text(f"SELECT COUNT(*) FROM check_in_assignments ca WHERE {where}").bindparams(*scope_binds), params
        ).scalar()

        rows = db.execute(
            text(f"""
                SELECT ca.*, s.first_name, s.last_name, s.registration_number
                FROM check_in_assignments ca
                LEFT JOIN students s ON s.id = ca.student_id
                WHERE {where}
                ORDER BY ca.created_at DESC, ca.id DESC
                LIMIT :lim OFFSET :off
            """).bindparams(*scope_binds),
            {**params, "lim": page_size, "off": offset},
        ).fetchall()

        items = []
        for r in rows:
            item = dict(r._mapping)
            item["student"] = {
                "id": r.student_id,
                "first_name": r.first_name,
                "last_name": r.last_name,
                "registration_number": r.registration_number,
            } if r.student_id else None
            items.append(item)

        return {
            "items": items,
            "total": count_row,
            "page": page,
            "page_size": page_size,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error listing check-in assignments: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


def _is_self_or_parent_of_student(db: Session, *, current_user: dict, student_id, tenant_id) -> bool:
    """Whether current_user IS the given student, or a parent linked to them."""
    student = db.query(StudentModel).filter(
        StudentModel.id == student_id, StudentModel.tenant_id == tenant_id,
    ).first()
    if not student:
        return False
    user_id = current_user.get("id")
    if student.user_id and str(student.user_id) == str(user_id):
        return True
    return db.query(ParentStudentModel).filter(
        ParentStudentModel.tenant_id == tenant_id,
        ParentStudentModel.parent_id == user_id,
        ParentStudentModel.student_id == student.id,
    ).first() is not None


def _can_access_checkin_for_student(db: Session, *, current_user: dict, student_id, tenant_id, write: bool) -> bool:
    """Whether current_user may read/write check-ins for the given student.

    SECURITY FIX (institutional-readiness audit, 2026-09): both endpoints
    below took student_id/student_ids straight from the caller with only
    get_current_user() — no permission check, no ownership check, and no
    verification that student_id even belonged to the caller's tenant. Any
    authenticated user (including a STUDENT or PARENT, who hold neither
    school_life:read nor school_life:write) could read or forge check-in/
    attendance-badge records for an arbitrary student, in or outside their
    own tenant. Same self/parent/permission-holder rule as
    homework.py's _can_submit_for_student().
    """
    from app.core.security import user_has_permission
    perm = "school_life:write" if write else "school_life:read"
    if user_has_permission(current_user, perm):
        return True
    return _is_self_or_parent_of_student(db, current_user=current_user, student_id=student_id, tenant_id=tenant_id)


def _teacher_student_ids(db: Session, *, tenant_id: str, user_id: str) -> set[str]:
    """Élèves inscrits (actifs) dans une classe que l'enseignant enseigne
    (affectation OU emploi du temps, comme teacher_teaches_class)."""
    stmt = text("""
        SELECT DISTINCT e.student_id
        FROM enrollments e
        WHERE e.tenant_id = :tid AND e.status = 'ACTIVE'
          AND e.class_id IN (
              SELECT classroom_id FROM teacher_assignments
              WHERE tenant_id = :tid AND user_id = :uid
              UNION
              SELECT class_id FROM schedule
              WHERE tenant_id = :tid AND teacher_id = :uid
          )
    """).bindparams(bindparam("tid", type_=GUID()), bindparam("uid", type_=GUID()))
    rows = db.execute(stmt, {"tid": tenant_id, "uid": str(user_id)}).all()
    return {str(UUID(str(r[0]))) for r in rows}


def _teacher_session_query(tenant_id, user_id):
    sessions = table("check_in_sessions", column("id", GUID()), column("tenant_id", GUID()),
                     column("teacher_id", GUID()))
    return select(sessions.c.id).where(sessions.c.tenant_id == tenant_id, sessions.c.teacher_id == user_id)


def _teacher_session_ids(db: Session, *, tenant_id: str, user_id: str, session_ids: set) -> set[str]:
    """Parmi les séances demandées, celles ouvertes par l'enseignant."""
    if not session_ids:
        return set()
    owned = _teacher_session_query(tenant_id, user_id)
    return {str(sid) for sid in db.scalars(owned.where(owned.selected_columns.id.in_(session_ids)))}


@router.get("/check-ins/", response_model=List[StudentCheckIn])
def read_check_ins(
    request: Request,
    student_ids: List[UUID] = Query(None),
    session_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        tenant_id = resolve_current_tenant_id(request, current_user, db)
        # Périmètre par cycle (B2c-2) ; la règle enseignant est appliquée plus bas.
        scope_class_ids = scoped_class_ids(db, tenant_id, without_teacher_rule(current_user))
        from app.core.security import user_has_permission
        if not user_has_permission(current_user, "school_life:read"):
            if not student_ids:
                raise HTTPException(status_code=403, detail="student_ids is required for this role.")
            for sid in student_ids:
                if not _can_access_checkin_for_student(db, current_user=current_user, student_id=sid, tenant_id=tenant_id, write=False):
                    raise HTTPException(status_code=403, detail="Not authorized to view this student's check-ins.")
        # Périmètre par cycle (B2c-2) appliqué dans la requête, puis règle enseignant (#570).
        check_ins = crud_sl.get_check_ins(db, tenant_id=tenant_id, student_ids=student_ids, session_id=session_id,
                                          scope_class_ids=scope_class_ids)
        # Enseignant non privilégié : uniquement les élèves de ses classes
        # (même règle que les présences, app/core/teacher_scope.py).
        if is_scoped_teacher(current_user):
            allowed = _teacher_student_ids(db, tenant_id=str(tenant_id), user_id=current_user.get("id"))
            own_sessions = _teacher_session_ids(
                db, tenant_id=str(tenant_id), user_id=current_user.get("id"),
                session_ids={c.session_id for c in check_ins if c.session_id},
            )
            # Ses propres séances de pointage restent visibles en entier
            # (compteur du scanner), même pour un élève hors de ses classes.
            check_ins = [
                c for c in check_ins
                if str(c.student_id) in allowed or (c.session_id and str(c.session_id) in own_sessions)
            ]
        return check_ins
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error reading check-ins: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/check-ins/", response_model=StudentCheckIn)
def create_check_in(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: StudentCheckInCreate,
    # CHECKINS-SELF-01 (décision du 2026-11-23) : un pointage est enregistré par le personnel
    # (badges, scan QR, séance de l'enseignant) ou par une borne (/kiosk/scan/, jeton d'appareil).
    # Élève et parent n'ont pas school_life:write : ils ne peuvent plus se déclarer présents à
    # distance (le pointage apparaît dans la présence en direct du professeur et du secrétariat).
    current_user: dict = Depends(require_permission("school_life:write")),
):
    try:
        tenant_id = resolve_current_tenant_id(request, current_user, db)
        # Périmètre par cycle (B2c-2), avant toute écriture : l'élève ET la séance (donc sa classe).
        # Un enseignant pointe ses élèves, et tout élève présent dans une séance qu'il a ouverte.
        own_session = obj_in.session_id is not None and is_scoped_teacher(current_user) and _teacher_session_ids(
            db, tenant_id=str(tenant_id), user_id=current_user.get("id"), session_ids={obj_in.session_id})
        require_student_in_scope(
            db, tenant_id, without_teacher_rule(current_user) if own_session else current_user, obj_in.student_id)
        if obj_in.session_id is not None:
            _require_check_in_session_in_scope(db, str(tenant_id), current_user, obj_in.session_id)
        ensure_refs_in_tenant(db, tenant_id, ("students", obj_in.student_id),
                              ("check_in_sessions", obj_in.session_id))
        if not _can_access_checkin_for_student(db, current_user=current_user, student_id=obj_in.student_id, tenant_id=tenant_id, write=True):
            raise HTTPException(status_code=403, detail="Not authorized to check in this student.")
        return crud_sl.create_check_in(db, obj_in=obj_in, tenant_id=tenant_id)
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating check-in: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


class CheckInCorrectionBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=200)
    direction: Optional[str] = Field(None, pattern="^(IN|OUT)$")
    checked_at: Optional[datetime] = None


class CheckInCancelBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=200)


def _check_in_to_correct(db: Session, tenant_id: str, check_in_id: UUID):
    from app.models import StudentCheckIn as CheckInModel
    row = db.query(CheckInModel).filter(CheckInModel.tenant_id == tenant_id, CheckInModel.id == str(check_in_id)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Pointage introuvable")
    return row


def _check_in_snapshot(row) -> dict:
    return {"student_id": str(row.student_id), "direction": row.direction, "source": row.source,
            "checked_at": row.checked_at.isoformat()}


@router.patch("/check-ins/{check_in_id}/", response_model=StudentCheckIn)
def correct_check_in(
    request: Request,
    check_in_id: UUID,
    body: CheckInCorrectionBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Corrige le sens ou l'heure d'un pointage. Motif obligatoire ; ancienne et nouvelle valeurs au journal.

    La présence en cours éventuellement marquée par la borne n'est pas modifiée : elle se corrige
    dans la feuille de présence.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    row = _check_in_to_correct(db, tenant_id, check_in_id)
    # Périmètre par cycle : même 404 qu'un pointage inexistant.
    require_student_in_scope(db, tenant_id, current_user, row.student_id, detail="Pointage introuvable")
    before = _check_in_snapshot(row)
    if body.checked_at is not None:
        wanted = body.checked_at
        if wanted.tzinfo is not None:
            wanted = wanted.astimezone(timezone.utc).replace(tzinfo=None)
        if wanted > datetime.now(timezone.utc).replace(tzinfo=None):
            raise HTTPException(status_code=422, detail="L'heure corrigée ne peut pas être dans le futur")
        if abs((wanted - row.checked_at).total_seconds()) > 24 * 3600:
            raise HTTPException(status_code=422, detail="La correction ne peut pas dépasser 24 heures")
        row.checked_at = wanted
    if body.direction is not None:
        row.direction = body.direction
    after = _check_in_snapshot(row)
    if after == before:
        raise HTTPException(status_code=422, detail="Aucune modification demandée")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="CHECK_IN_CORRECTED",
              resource_type="STUDENT_CHECK_IN", resource_id=str(check_in_id),
              details={"before": before, "after": after, "reason": body.reason.strip()})
    db.commit()
    db.refresh(row)
    return row


@router.post("/check-ins/{check_in_id}/cancel/")
def cancel_check_in(
    request: Request,
    check_in_id: UUID,
    body: CheckInCancelBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Annule un pointage enregistré par erreur. La ligne est retirée ; son contenu reste au journal."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    row = _check_in_to_correct(db, tenant_id, check_in_id)
    # Périmètre par cycle : même 404 qu'un pointage inexistant.
    require_student_in_scope(db, tenant_id, current_user, row.student_id, detail="Pointage introuvable")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="CHECK_IN_CANCELLED",
              resource_type="STUDENT_CHECK_IN", resource_id=str(check_in_id),
              details={"before": _check_in_snapshot(row), "reason": body.reason.strip()}, severity="WARNING")
    db.delete(row)
    db.commit()
    return {"status": "cancelled"}


@router.get("/check-ins/badges/")
def lookup_check_in_badge(
    request: Request,
    qr_code_data: str = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """Resolve a scanned QR/NFC card to the student it identifies, for the
    TEACHER "Badges" live check-in scanner.

    Permissions audit (2026-09): ClassSessionAttendance.tsx has always
    called this exact path, but it never existed — GET /school-life/badges/
    (below) is a different, unrelated endpoint listing gamification
    achievement badges, not a card/QR lookup. The student's actual scannable
    identifier is `students.card_uid` (see kiosk.py::kiosk_scan, which reads
    the same field for the kiosk device flow this page duplicates for
    teacher-run sessions). Returns null (200) rather than 404 on no match,
    since the frontend distinguishes "invalid QR" from a request error.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    lookup = db.query(StudentModel).filter(
        StudentModel.tenant_id == tenant_id,
        StudentModel.card_uid == qr_code_data,
    )
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-2) : une carte d'un élève hors périmètre se comporte comme un
        # code inconnu (null), jamais comme une erreur qui confirmerait son existence.
        lookup = lookup.filter(student_scope_clause(
            StudentModel.id, scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id))
    student = lookup.first()
    if not student:
        return None
    return {
        "student_id": str(student.id),
        "first_name": student.first_name,
        "last_name": student.last_name,
        "registration_number": student.registration_number,
    }


# --- Badges ---

@router.get("/badges/")
def list_badges(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    # Était get_current_user : tout élève ou parent listait les badges de tous
    # les élèves de l'établissement (nom, matricule, photo) — 2026-11-04.
    current_user: dict = Depends(require_permission("students:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        from sqlalchemy import text
        scope_sql, scope_binds = "1 = 1", []
        if is_cycle_restricted(current_user):
            # Périmètre par cycle (B2c-2) : les badges des seuls élèves du périmètre, avant LIMIT.
            scope_sql, scope_binds = student_scope_sql(
                "b.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="bdg",
            )
        rows = db.execute(text(f"""
            SELECT b.*, s.first_name, s.last_name, s.registration_number, s.photo_url
            FROM student_badges b
            JOIN students s ON s.id = b.student_id
            WHERE b.tenant_id = :tid AND {scope_sql}
            ORDER BY b.issued_at DESC, b.id DESC
            LIMIT :limit OFFSET :offset
        """).bindparams(*scope_binds), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).fetchall()
        return [{
            **dict(r._mapping),
            "student": {"id": r.student_id, "first_name": r.first_name, "last_name": r.last_name, "registration_number": r.registration_number, "photo_url": r.photo_url}
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error listing badges: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/students-without-badges/")
def students_without_badges(request: Request, db: Session = Depends(get_db),
                            current_user: dict = Depends(require_permission("students:write"))):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        from sqlalchemy import text
        scope_sql, scope_binds = "1 = 1", []
        if is_cycle_restricted(current_user):
            # Périmètre par cycle (B2c-2) : seuls les élèves du périmètre.
            scope_sql, scope_binds = student_scope_sql(
                "students.id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="swb",
            )
        rows = db.execute(text(f"""
            SELECT id, first_name, last_name, registration_number
            FROM students
            WHERE tenant_id = :tid
              AND status = 'ACTIVE'
              AND {scope_sql}
              AND id NOT IN (SELECT student_id FROM student_badges WHERE tenant_id = :tid AND status = 'ACTIVE')
            ORDER BY last_name, first_name
        """).bindparams(*scope_binds), {"tid": tenant_id}).mappings().all()
        return rows
    except Exception as e:
        db.rollback()
        logger.error("Error listing students without badges: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/event-registrations/")
def list_event_registrations(
    request: Request,
    student_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    SECURITY FIX (institutional-readiness audit, 2026-09): no permission
    check at all — any authenticated user could omit student_id and list
    every career-event registration (names, event_id) in the tenant, or
    pass an arbitrary student_id to see someone else's registrations.
    Staff (hr:read/settings:write) keep full tenant access; anyone else is
    restricted to their own registrations (self student, own alumni_id).
    settings:read is deliberately NOT used as the staff gate here — STUDENT
    and PARENT both already hold settings:read for unrelated reasons (their
    own settings:read-gated views elsewhere), which would have made this
    check trivially true for exactly the roles it's meant to restrict.
    """
    from app.core.security import user_has_permission
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        is_staff = user_has_permission(current_user, "hr:read") or user_has_permission(current_user, "settings:write")
        user_id = current_user.get("id")
        params: dict = {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}
        where = "WHERE tenant_id = :tid"
        if not is_staff:
            if student_id:
                if not _is_self_or_parent_of_student(db, current_user=current_user, student_id=student_id, tenant_id=tenant_id):
                    raise HTTPException(status_code=403, detail="Not authorized to view this student's registrations.")
                where += " AND student_id = :student_id"
                params["student_id"] = student_id
            else:
                # No student_id given by a non-staff caller: restrict to
                # their own registrations (as student or as alumni) rather
                # than defaulting to the whole tenant. student_id here is a
                # Student row id, not the caller's user id — resolve their
                # own student row plus any linked children (PARENT).
                own_ids = [str(r[0]) for r in db.query(StudentModel.id).filter(
                    StudentModel.tenant_id == tenant_id, StudentModel.user_id == user_id,
                ).all()]
                own_ids += [str(r[0]) for r in db.query(ParentStudentModel.student_id).filter(
                    ParentStudentModel.tenant_id == tenant_id, ParentStudentModel.parent_id == user_id,
                ).all()]
                params["self_alumni_id"] = user_id
                if own_ids:
                    params["allowed_student_ids"] = own_ids
                    where += " AND (student_id IN :allowed_student_ids OR alumni_id = :self_alumni_id)"
                else:
                    # Aucune fiche élève liée (enseignant, chef de département…) :
                    # une liste IN vide était typée INTEGER par SQLAlchemy et
                    # comparée à un UUID → 500 sur PostgreSQL (2026-11-11).
                    where += " AND alumni_id = :self_alumni_id"
        elif student_id:
            where += " AND student_id = :student_id"
            params["student_id"] = student_id
        scope_binds: list = []
        if is_student_scope_restricted(current_user):
            # Périmètre par cycle (B2c-2) : seules les inscriptions d'élèves du périmètre (une
            # inscription sans élève, d'ancien élève, n'appartient à aucun cycle) ; avant LIMIT.
            scope_sql, scope_binds = student_scope_sql(
                "r.student_id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="evr",
            )
            where += f" AND {scope_sql}"
        stmt = text(
            f"SELECT event_id, id, student_id, registered_at FROM career_event_registrations r {where} "
            "ORDER BY registered_at DESC, id DESC LIMIT :limit OFFSET :offset"
        ).bindparams(*scope_binds)
        if "allowed_student_ids" in params:
            stmt = stmt.bindparams(bindparam("allowed_student_ids", expanding=True, type_=GUID()))
        rows = db.execute(stmt, params).mappings().all()
        return [dict(r) for r in rows]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error listing event registrations: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


class EventRegistrationCreate(BaseModel):
    event_id: UUIDStr
    student_id: Optional[UUIDStr] = None
    alumni_id: Optional[UUIDStr] = None


@router.post("/event-registrations/", status_code=201)
def create_event_registration(
    request: Request,
    payload: EventRegistrationCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    SECURITY FIX (institutional-readiness audit, 2026-09): no permission or
    ownership check at all, and event_id/student_id/alumni_id were never
    verified to belong to the caller's tenant (cross-tenant FK injection —
    same class of bug already fixed elsewhere, e.g. clubs/e-learning). A
    STUDENT/PARENT could register an arbitrary student_id/alumni_id
    (possibly from another tenant) for an event_id from another tenant
    entirely. Staff (hr:write/settings:write) can register anyone; anyone
    else may only register themselves (self student/parent's own child,
    or their own alumni_id, which IS their user id — see alumni.py), for
    an event that actually exists in their own tenant.
    """
    from app.core.security import user_has_permission
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            raise HTTPException(status_code=400, detail="tenant_id required")
        if not payload.student_id and not payload.alumni_id:
            raise HTTPException(status_code=400, detail="student_id or alumni_id is required")
        if is_cycle_restricted(current_user):
            # Périmètre par cycle (B2c-2), avant toute écriture : l'élève doit être dans le
            # périmètre ; une inscription d'ancien élève (sans élève) n'appartient à aucun cycle.
            if payload.alumni_id or not payload.student_id:
                raise HTTPException(status_code=404, detail="Élève introuvable")
            require_student_in_scope(db, tenant_id, current_user, payload.student_id)

        is_staff = user_has_permission(current_user, "hr:write") or user_has_permission(current_user, "settings:write")
        user_id = current_user.get("id")
        if not is_staff:
            if payload.alumni_id and str(payload.alumni_id) != str(user_id):
                raise HTTPException(status_code=403, detail="Not authorized to register this alumnus.")
            if payload.student_id and not _is_self_or_parent_of_student(
                db, current_user=current_user, student_id=payload.student_id, tenant_id=tenant_id,
            ):
                raise HTTPException(status_code=403, detail="Not authorized to register this student.")

        event_row = db.execute(text(
            "SELECT id FROM career_events WHERE id = :id AND tenant_id = :tid"
        ), {"id": payload.event_id, "tid": tenant_id}).first()
        if not event_row:
            raise HTTPException(status_code=404, detail="Event not found")

        new_id = str(uuid4())
        db.execute(text("""
            INSERT INTO career_event_registrations
                (id, tenant_id, event_id, student_id, alumni_id)
            VALUES (:id, :tenant_id, :event_id, :student_id, :alumni_id)
            ON CONFLICT DO NOTHING
        """), {
            "id": new_id,
            "tenant_id": tenant_id,
            "event_id": payload.event_id,
            "student_id": payload.student_id,
            "alumni_id": payload.alumni_id,
        })
        db.commit()
        return {"id": new_id, "event_id": payload.event_id, "student_id": payload.student_id}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating event registration: %s", e)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/gamification/stats/")
def get_gamification_stats(
    request: Request,
    db: Session = Depends(get_db),
    # Était get_current_user : agrégat d'établissement lisible par tout compte
    # (élève, parent…). Réservé au personnel (2026-11-18) ; l'écran admin
    # Gamification est la seule utilisation.
    current_user: dict = Depends(require_permission("school_life:read")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return {"totalPoints": 0, "totalAchievements": 0, "totalStudents": 0}
        from sqlalchemy import text
        row = db.execute(text("""
            SELECT 
                COUNT(*) as total_badges,
                COUNT(*) FILTER (WHERE status = 'ACTIVE') as active_badges,
                COUNT(DISTINCT badge_type) as types,
                COUNT(DISTINCT student_id) as students
            FROM student_badges
            WHERE tenant_id = :tid
        """), {"tid": tenant_id}).mappings().first()
        return {
            # ANALYTICS-MOCK-01 : aucun système de points n'existe (null = non mesuré, jamais 0
            # inventé) ; nombre d'élèves = élèves ayant au moins un badge (auparavant 0 en dur).
            "totalPoints": None,
            "totalAchievements": row["total_badges"],
            "totalStudents": row["students"],
        }
    except Exception as e:
        db.rollback()
        logger.error("Error getting gamification stats: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Bulletin de notes — Format officiel Guinée ───────────────────────────────

# ── Pydantic models for smart v2 endpoint ─────────────────────────────────────

class SmartReportCardRequest(BaseModel):
    """Single student bulletin — all data fetched from DB."""
    student_id: UUIDStr
    term_id: UUIDStr
    classroom_id: UUIDStr
    director_comment: Optional[str] = None
    decision: Optional[str] = None          # "Passage", "Redoublement", "Félicitations"
    show_guinea_header: bool = True          # République de Guinée header

class SmartBatchRequest(BaseModel):
    """Batch bulletin for all students in a class."""
    classroom_id: UUIDStr
    term_id: UUIDStr
    director_comment: Optional[str] = None
    decision: Optional[str] = None
    show_guinea_header: bool = True


class CertificateRequest(BaseModel):
    """Enrollment/attendance/level certificate for one student — see
    generate_certificate_pdf below (national-readiness audit, 2026-09,
    priority: second server-side PDF document)."""
    student_id: UUIDStr
    certificate_type: str = "enrollment"  # "enrollment" | "attendance" | "level"


# ── Helpers ────────────────────────────────────────────────────────────────────





def _fetch_student_data(db, student_id: str, tenant_id: str) -> dict:
    """Fetch all data needed for one bulletin from the DB."""
    esc = html_mod.escape

    # Student
    s_row = db.execute(text("""
        SELECT first_name, last_name, registration_number,
               date_of_birth, gender, level, class_name, academic_year
        FROM students WHERE id = :sid AND tenant_id = :tid
    """), {"sid": student_id, "tid": tenant_id}).mappings().first()

    # Tenant
    t_row = db.execute(text("""
        SELECT name, address, phone, email, settings, city,
               director_name, director_signature_url,
               secretary_name, secretary_signature_url
        FROM tenants WHERE id = :tid
    """), {"tid": tenant_id}).mappings().first()

    return {"student": s_row, "tenant": t_row}


def _fetch_grades_for_term(db, student_id: str, term_id: str, tenant_id: str, classroom_id: Optional[str] = None) -> list:
    """Return list of {subject_name, coefficient, score, max_score, comments}.

    Fix (2026-08-22, found alongside the batch-endpoint N+1/rank fixes):
    student_id/tenant_id/term_id were bound as plain strings — silently
    matches zero rows on SQLite (dashed UUID vs the GUID TypeDecorator's
    dash-less storage there, see app/models/base.py). Never affected
    real PostgreSQL production; always silently returned an empty
    grade list in local/SQLite dev and test.
    """
    stmt = text("""
        SELECT
            a.subject_id AS subject_id,
            COALESCE(subj.name, 'Matière inconnue') AS subject_name,
            COALESCE(subj.coefficient, g.coefficient, 1.0) AS coefficient,
            g.score,
            g.max_score,
            g.comments
        FROM grades g
        JOIN assessments a ON g.assessment_id = a.id
          AND a.tenant_id = g.tenant_id
        JOIN terms t ON t.id = a.term_id
          AND t.tenant_id = a.tenant_id
          AND (a.academic_year_id IS NULL OR a.academic_year_id = t.academic_year_id)
        JOIN students s ON s.id = g.student_id AND s.tenant_id = g.tenant_id
        LEFT JOIN subjects subj ON a.subject_id = subj.id AND subj.tenant_id = a.tenant_id
        WHERE g.student_id    = :sid
          AND g.tenant_id     = :tid
          AND a.term_id       = :term_id
          AND (:cid IS NULL OR a.class_id IS NULL OR a.class_id = :cid)
        ORDER BY subj.name
    """).bindparams(bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID()), bindparam("term_id", type_=GUID()), bindparam("cid", type_=GUID()))
    rows = db.execute(stmt, {"sid": student_id, "tid": tenant_id, "term_id": term_id, "cid": classroom_id}).mappings().all()
    return [dict(r) for r in rows]


def _fetch_absences(db, student_id: str, start_date, end_date, tenant_id: str) -> dict:
    """Return {excused, absent, late} counts for the term.

    Fix (2026-08-22): same SQLite GUID-bind issue as _fetch_grades_for_term
    above — see its docstring.
    """
    stmt = text("""
        SELECT
            COUNT(*) FILTER (WHERE status = 'EXCUSED') AS excused,
            COUNT(*) FILTER (WHERE status = 'ABSENT')  AS absent,
            COUNT(*) FILTER (WHERE status = 'LATE')    AS late
        FROM attendance
        WHERE student_id = :sid
          AND tenant_id  = :tid
          AND date BETWEEN :sd AND :ed
    """).bindparams(bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID()))
    row = db.execute(stmt, {"sid": student_id, "tid": tenant_id, "sd": start_date, "ed": end_date}).mappings().first()
    if not row:
        return {"excused": 0, "absent": 0, "late": 0}
    return {"excused": int(row["excused"] or 0), "absent": int(row["absent"] or 0), "late": int(row["late"] or 0)}


def _compute_average(grades: list) -> float:
    """Weighted average /20 across subjects (group by subject, then weight
    by coeff). Delegates to the shared, single-source-of-truth algorithm
    in app/services/grading.py (audit finding: this used to be duplicated
    verbatim in three places, one of which — crud/grade.py — had drifted
    into an unweighted flat average) — behavior here is unchanged, -1.0
    still means "no computable average", same sentinel as before."""
    from app.services.grading import compute_weighted_average
    result = compute_weighted_average(grades)
    return result if result is not None else -1.0


def _active_class_student_ids(db, classroom_id: str, tenant_id: str) -> list[str]:
    """Canonical roster of a class for bulletins and ranks: distinct active
    enrollments of the class's own academic year, as dashed UUID strings
    (SQLite hex and PostgreSQL UUID normalized the same way)."""
    stmt = text("""
        SELECT DISTINCT e.student_id
        FROM enrollments e
        JOIN classes c ON c.id = e.class_id AND c.tenant_id = e.tenant_id
        JOIN students s ON s.id = e.student_id AND s.tenant_id = e.tenant_id
        WHERE e.class_id = :cid AND e.tenant_id = :tid
          AND e.academic_year_id = c.academic_year_id
          AND e.status = 'ACTIVE'
        ORDER BY e.student_id
    """).bindparams(bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()))
    rows = db.execute(stmt, {"cid": classroom_id, "tid": tenant_id}).mappings().all()
    return [str(UUID(str(row["student_id"]))) for row in rows]


def _compute_class_rank(db, classroom_id: str, term_id: str, tenant_id: str, student_id: str) -> Tuple[int, int]:
    """Use the same period-filtered grades, weighted average, and tie rules
    as the classroom batch bulletin, so individual and batch ranks agree.
    Missing grades produce rank 0, not a fabricated position.
    """
    student_ids = _active_class_student_ids(db, classroom_id, tenant_id)
    target_id = str(UUID(str(student_id)))
    if target_id not in student_ids:
        return 0, len(student_ids)

    grades_by_student = _fetch_grades_for_term_batch(db, classroom_id, term_id, tenant_id)
    # Normalize UUIDs for SQLite (32-char hex) and PostgreSQL (UUID objects).
    normalized_grades = {
        str(UUID(str(sid))): grades for sid, grades in grades_by_student.items()
    }
    return _rank_batch_from_bulletin_grades(student_ids, normalized_grades)[target_id]


def _rank_batch_from_bulletin_grades(student_ids: list[str], grades_by_student: dict) -> dict:
    """Rank by the very same per-subject weighted averages shown on the bulletin.

    A student with no computable grades has rank 0, not an artificial last
    place. Equal displayed averages share a rank (competition ranking).
    The class total includes every active enrolled student.
    """
    total = len(student_ids)
    scores = {}
    for student_id in student_ids:
        average = _compute_average(grades_by_student.get(student_id, []))
        if average >= 0:
            scores[student_id] = round(average, 2)
    higher_counts = {average: sum(other > average for other in scores.values())
                     for average in set(scores.values())}
    return {
        student_id: (higher_counts[scores[student_id]] + 1, total)
        if student_id in scores else (0, total)
        for student_id in student_ids
    }


def _fetch_grades_for_term_batch(db, classroom_id: str, term_id: str, tenant_id: str) -> dict:
    """Same shape/filtering as _fetch_grades_for_term (one INNER JOIN to
    assessments, so a grade without one is excluded exactly like the
    single-student path), batched across every actively enrolled student
    in one classroom in a single query. A DISTINCT enrollment roster avoids\n    multiplying grade rows when duplicate active enrollment records exist. Returns
    {student_id: [ {subject_name, coefficient, score, max_score, comments}, ... ]}.
    """
    try:
        stmt = text("""
            SELECT
                e.student_id AS student_id,
                a.subject_id AS subject_id,
                COALESCE(subj.name, 'Matière inconnue') AS subject_name,
                COALESCE(subj.coefficient, g.coefficient, 1.0) AS coefficient,
                g.score,
                g.max_score,
                g.comments
            FROM (
                SELECT DISTINCT student_id, tenant_id, class_id, academic_year_id, status
                FROM enrollments
                WHERE class_id = :cid AND tenant_id = :tid AND status = 'ACTIVE'
            ) e
            JOIN classes c ON c.id = e.class_id AND c.tenant_id = e.tenant_id
            JOIN students s ON s.id = e.student_id AND s.tenant_id = e.tenant_id
            JOIN grades g ON g.student_id = e.student_id AND g.tenant_id = e.tenant_id
            JOIN assessments a ON g.assessment_id = a.id AND a.tenant_id = e.tenant_id
            JOIN terms t ON t.id = a.term_id AND t.tenant_id = e.tenant_id
                AND t.academic_year_id = e.academic_year_id
                AND (a.academic_year_id IS NULL OR a.academic_year_id = t.academic_year_id)
            LEFT JOIN subjects subj ON a.subject_id = subj.id AND subj.tenant_id = e.tenant_id
            WHERE e.class_id   = :cid
              AND e.tenant_id  = :tid
              AND e.academic_year_id = c.academic_year_id
              AND e.status     = 'ACTIVE'
              AND a.term_id    = :term_id
              AND (a.class_id IS NULL OR a.class_id = e.class_id)
            ORDER BY e.student_id, subj.name
        """).bindparams(
            bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()), bindparam("term_id", type_=GUID()),
        )
        rows = db.execute(stmt, {"cid": classroom_id, "tid": tenant_id, "term_id": term_id}).mappings().all()

        by_student: dict = {}
        for r in rows:
            by_student.setdefault(str(r["student_id"]), []).append(dict(r))
        return by_student
    except Exception as exc:
        # Returning an empty mapping silently prints every report card as
        # "no grades", even when the database query actually failed.
        # Fail closed so no incomplete bulletins are issued.
        logger.error("Batch grades fetch failed: %s", exc, exc_info=True)
        raise


def _fetch_absences_batch(db, classroom_id: str, start_date, end_date, tenant_id: str) -> dict:
    """Same shape/filtering as _fetch_absences, batched across every
    actively enrolled student in one classroom in a single query. Uses
    EXISTS rather than joining enrollments to avoid counting an absence
    multiple times if duplicate enrollment rows exist. Returns
    {student_id: {excused, absent, late}}; a student with no row (no
    absences at all) is NOT present here — callers must fall back to the
    zero dict, matching _fetch_absences' own default."""
    try:
        stmt = text("""
            SELECT
                att.student_id,
                COUNT(*) FILTER (WHERE att.status = 'EXCUSED') AS excused,
                COUNT(*) FILTER (WHERE att.status = 'ABSENT')  AS absent,
                COUNT(*) FILTER (WHERE att.status = 'LATE')    AS late
            FROM attendance att
            WHERE att.tenant_id = :tid
              AND att.date BETWEEN :sd AND :ed
              AND EXISTS (
                  SELECT 1
                  FROM enrollments e
                  JOIN classes c ON c.id = e.class_id
                     AND c.tenant_id = e.tenant_id
                  JOIN students s ON s.id = e.student_id
                     AND s.tenant_id = e.tenant_id
                  WHERE e.student_id = att.student_id
                    AND e.tenant_id = att.tenant_id
                    AND e.class_id = :cid
                    AND e.academic_year_id = c.academic_year_id
                    AND e.status = 'ACTIVE'
              )
            GROUP BY att.student_id
        """).bindparams(bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()))
        rows = db.execute(stmt, {"cid": classroom_id, "tid": tenant_id, "sd": start_date, "ed": end_date}).mappings().all()

        return {
            str(r["student_id"]): {
                "excused": int(r["excused"] or 0), "absent": int(r["absent"] or 0), "late": int(r["late"] or 0),
            }
            for r in rows
        }
    except Exception as exc:
        # An SQL failure is not evidence that every pupil has zero absences.
        # Propagate the failure so batch reports cannot publish false data.
        logger.error("Batch absences fetch failed: %s", exc, exc_info=True)
        raise


# ── HTML template v2 — Format officiel Guinée ──────────────────────────────────

def _build_bulletin_v2(
    *,
    # Règles académiques de l'établissement / du niveau (services/academic_rules.py).
    rules: Optional[dict] = None,
    # Tenant
    school_name: str,
    school_address: str = "",
    school_phone: str = "",
    school_email: str = "",
    school_logo_url: str = "",
    # Student
    student_name: str,
    registration_number: str = "",
    date_of_birth: str = "",
    gender: str = "",
    # Academic context
    classroom: str = "",
    level: str = "",
    term: str = "",
    academic_year: str = "",
    # Grades
    grades: list = None,
    # Computed stats
    general_average: float = -1.0,
    class_rank: int = 0,
    class_total: int = 0,
    # Absences
    absences_excused: int = 0,
    absences_absent: int = 0,
    absences_late: int = 0,
    # Council decision
    director_comment: str = "",
    decision: str = "",
    show_guinea_header: bool = True,
) -> str:
    """Generate a professional A4 bulletin in the official Guinea MEN format."""

    esc = html_mod.escape
    grades = grades or []
    now_str = datetime.now().strftime("%d/%m/%Y")

    # ── Subject rows ──────────────────────────────────────────────────────────
    # Match the shared weighted-average algorithm: subject_id is the stable
    # identity. Distinct subjects may share a displayed name and must not
    # silently merge into one row with a misleading coefficient.
    by_subject: Dict[tuple[str, str], Dict] = {}
    for g in grades:
        name = esc(str(g.get("subject_name") or "Matière inconnue"))
        key = (("id", str(g["subject_id"])) if g.get("subject_id")
               else ("name", name))
        from app.services.grading import _validated_coefficient, _validated_score_scale
        score, max_s = _validated_score_scale(g)
        coeff = _validated_coefficient(g)
        if key not in by_subject:
            by_subject[key] = {"name": name, "scores": [], "coefficient": coeff, "max_score": max_s}
        if score is not None:
            by_subject[key]["scores"].append((score, max_s))

    subject_rows_html = ""
    for data in by_subject.values():
        subj_name = data["name"]
        scores = data["scores"]
        coeff = data["coefficient"]
        max_s = data["max_score"]
        if scores:
            subj_avg = sum(s / m * 20 for s, m in scores) / len(scores)
            avg_str = f"{subj_avg:.2f}"
            color = grade_color(subj_avg, rules)
            appre = mention_for(subj_avg, rules)
        else:
            subj_avg = -1
            avg_str = "—"
            color = "#9ca3af"
            appre = "—"
        subject_rows_html += f"""
        <tr>
          <td class="td-left">{subj_name}</td>
          <td class="td-center">{coeff:.0f}</td>
          <td class="td-center bold" style="color:{color};">{avg_str}<span style="color:#6b7280;font-weight:400;">/20</span></td>
          <td class="td-center small" style="color:{color};">{appre}</td>
        </tr>"""

    if not subject_rows_html:
        subject_rows_html = '<tr><td colspan="4" class="td-center" style="color:#9ca3af;padding:16px;">Aucune note disponible pour cette période</td></tr>'

    # ── Average & mention ──────────────────────────────────────────────────────
    if general_average >= 0:
        avg_display = f"{general_average:.2f}/20"
        mention = mention_for(general_average, rules)
        avg_color = grade_color(general_average, rules)
        mention_bg = mention_background(general_average, rules)
        avg_color_text = "#fff" if general_average < 10 or general_average >= 14 else "#1e3a8a"
        avg_box_bg = avg_color
    else:
        avg_display = "—"
        mention = "—"
        avg_color = "#6b7280"
        mention_bg = "#f3f4f6"
        avg_box_bg = "#6b7280"

    # ── Rank display ──────────────────────────────────────────────────────────
    rank_html = f"{class_rank}<sup>e</sup>/{class_total}" if class_rank > 0 and class_total > 0 else "—"

    # ── Absences display ──────────────────────────────────────────────────────
    total_absences = absences_absent + absences_excused
    absences_html = f"{absences_absent} abs. injust. · {absences_excused} abs. just. · {absences_late} retard(s)" \
                    if total_absences > 0 or absences_late > 0 else "Aucune absence enregistrée"

    # ── Guinea republic header ────────────────────────────────────────────────
    guinea_header_html = ""
    if show_guinea_header:
        guinea_header_html = """
        <div class="guinea-header">
          <div class="guinea-left">
            <div class="guinea-title">RÉPUBLIQUE DE GUINÉE</div>
            <div class="guinea-subtitle">Travail · Justice · Solidarité</div>
          </div>
          <div class="guinea-center">
            <div class="guinea-ministry">Ministère de l'Éducation Nationale</div>
            <div class="guinea-ministry-sub">de l'Enseignement Technique et de la Formation Professionnelle</div>
          </div>
          <div class="guinea-right">
            <div class="guinea-title">ANNÉE SCOLAIRE</div>
            <div class="guinea-subtitle" style="font-size:13px;font-weight:700;">{year}</div>
          </div>
        </div>""".format(year=esc(academic_year) if academic_year else "——")

    # ── Logo ──────────────────────────────────────────────────────────────────
    logo_html = f'<img src="{esc(school_logo_url)}" alt="Logo" class="logo-img" />' \
                if school_logo_url else \
                '<div class="logo-placeholder">🏫</div>'

    # ── School info ───────────────────────────────────────────────────────────
    school_info_lines = []
    if school_address: school_info_lines.append(esc(school_address))
    if school_phone:   school_info_lines.append(f"Tél : {esc(school_phone)}")
    if school_email:   school_info_lines.append(esc(school_email))
    school_contact_html = " &nbsp;|&nbsp; ".join(school_info_lines)

    # ── Gender display ────────────────────────────────────────────────────────
    gender_display = {"M": "Masculin", "F": "Féminin", "MALE": "Masculin", "FEMALE": "Féminin"}.get(
        str(gender).upper(), esc(gender) if gender else "—"
    )

    # ── Decision ──────────────────────────────────────────────────────────────
    decision_display = esc(decision) if decision else "À déterminer par le conseil de classe"
    decision_color = {
        "Passage": "#166534",
        "Redoublement": "#991b1b",
        "Félicitations": "#1d4ed8",
        "Encouragements": "#0369a1",
        "Avertissement": "#92400e",
    }.get(decision, "#374151")

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>Bulletin — {esc(student_name)} — {esc(term or "Période")}</title>
<style>
  /* ── Reset & base ───────────────────────────────────────────────── */
  @page {{ size: A4 portrait; margin: 12mm 14mm; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: "Arial", "Helvetica", sans-serif; font-size: 12px;
          color: #111; background: #fff; }}
  .page {{ max-width: 794px; margin: 0 auto; }}

  /* ── Guinea republic header ─────────────────────────────────────── */
  .guinea-header {{
    display: flex; align-items: flex-start; justify-content: space-between;
    background: #f0f9ff; border: 1px solid #bae6fd;
    padding: 6px 12px; border-radius: 6px; margin-bottom: 10px;
    gap: 8px;
  }}
  .guinea-left, .guinea-right {{ min-width: 130px; }}
  .guinea-center {{ flex: 1; text-align: center; }}
  .guinea-title {{ font-size: 11px; font-weight: 800; text-transform: uppercase;
                   color: #0c4a6e; letter-spacing: 0.5px; }}
  .guinea-subtitle {{ font-size: 10px; color: #075985; margin-top: 2px; font-style: italic; }}
  .guinea-ministry {{ font-size: 11px; font-weight: 700; color: #0c4a6e; }}
  .guinea-ministry-sub {{ font-size: 9px; color: #0369a1; margin-top: 2px; }}
  .guinea-right {{ text-align: right; }}

  /* ── School header ──────────────────────────────────────────────── */
  .school-header {{
    display: flex; align-items: center; gap: 14px;
    padding: 10px 0 10px; border-bottom: 3px solid #1e40af;
    margin-bottom: 10px;
  }}
  .logo-img {{ height: 64px; width: auto; object-fit: contain; }}
  .logo-placeholder {{ font-size: 40px; line-height: 1; }}
  .school-info {{ flex: 1; }}
  .school-name {{ font-size: 17px; font-weight: 900; color: #1e3a8a;
                  text-transform: uppercase; letter-spacing: 0.5px; }}
  .school-contact {{ font-size: 10px; color: #6b7280; margin-top: 3px; }}

  /* ── Document title ─────────────────────────────────────────────── */
  .doc-title {{
    text-align: center; margin: 10px 0;
    padding: 7px 0;
    background: #1e3a8a; color: #fff; border-radius: 6px;
  }}
  .doc-title h2 {{ font-size: 14px; font-weight: 900; letter-spacing: 2px; text-transform: uppercase; }}
  .doc-title p  {{ font-size: 11px; margin-top: 2px; opacity: .85; }}

  /* ── Student info grid ──────────────────────────────────────────── */
  .info-grid {{
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px;
    margin-bottom: 10px;
    background: #f0f7ff; border: 1px solid #bfdbfe; border-radius: 8px;
    padding: 10px;
  }}
  .info-item {{ display: flex; flex-direction: column; gap: 2px; }}
  .info-label {{ font-size: 9px; font-weight: 700; color: #3b82f6;
                 text-transform: uppercase; letter-spacing: 0.4px; }}
  .info-value {{ font-size: 12px; font-weight: 600; color: #111; }}

  /* ── Grades table ───────────────────────────────────────────────── */
  .grades-table {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; font-size: 12px; }}
  .grades-table thead tr {{ background: #1e3a8a; color: #fff; }}
  .grades-table thead th {{ padding: 8px 10px; font-size: 11px; font-weight: 700; }}
  .grades-table tbody tr:nth-child(even) {{ background: #f8fafc; }}
  .grades-table tbody tr:hover {{ background: #eff6ff; }}
  .td-left   {{ padding: 7px 10px; border-bottom: 1px solid #e5e7eb; text-align: left; }}
  .td-center {{ padding: 7px 10px; border-bottom: 1px solid #e5e7eb; text-align: center; }}
  .bold {{ font-weight: 700; }}
  .small {{ font-size: 11px; }}

  /* ── Stats row ──────────────────────────────────────────────────── */
  .stats-row {{
    display: grid; grid-template-columns: 2fr 1fr 1fr;
    gap: 8px; margin-bottom: 10px;
  }}
  .stat-box {{
    border-radius: 8px; padding: 10px 14px;
    display: flex; flex-direction: column; align-items: center;
    gap: 4px;
  }}
  .stat-label {{ font-size: 10px; font-weight: 700; text-transform: uppercase;
                 letter-spacing: 0.5px; }}
  .stat-value {{ font-size: 22px; font-weight: 900; line-height: 1; }}
  .stat-sub   {{ font-size: 11px; font-weight: 600; opacity: .85; }}

  /* ── Absences banner ────────────────────────────────────────────── */
  .absences-box {{
    background: #fff7ed; border: 1px solid #fed7aa;
    border-radius: 6px; padding: 8px 14px;
    margin-bottom: 10px; display: flex; align-items: center; gap: 10px;
  }}
  .absences-icon {{ font-size: 16px; }}
  .absences-label {{ font-size: 10px; font-weight: 700; color: #9a3412;
                     text-transform: uppercase; }}
  .absences-value {{ font-size: 12px; color: #7c2d12; }}

  /* ── Decision & appreciation ────────────────────────────────────── */
  .council-grid {{
    display: grid; grid-template-columns: 1fr 1fr;
    gap: 8px; margin-bottom: 10px;
  }}
  .council-box {{
    border: 1px solid #d1d5db; border-radius: 6px; padding: 10px;
    min-height: 70px;
  }}
  .council-title {{ font-size: 10px; font-weight: 700; color: #6b7280;
                    text-transform: uppercase; margin-bottom: 6px; }}
  .council-content {{ font-size: 12px; color: #111; font-weight: 600; }}

  /* ── Signature zone ─────────────────────────────────────────────── */
  .sig-grid {{
    display: grid; grid-template-columns: 1fr 1fr 1fr;
    gap: 10px; margin-bottom: 14px;
  }}
  .sig-box {{
    border: 1px solid #d1d5db; border-radius: 6px;
    padding: 10px; min-height: 80px; text-align: center;
  }}
  .sig-title {{ font-size: 10px; font-weight: 700; color: #6b7280;
                text-transform: uppercase; margin-bottom: 4px; }}
  .sig-hint {{ font-size: 9px; color: #9ca3af; margin-top: 6px; }}

  /* ── Footer ─────────────────────────────────────────────────────── */
  .footer {{
    border-top: 1px solid #e5e7eb; padding-top: 6px;
    font-size: 9px; color: #9ca3af; text-align: center;
  }}

  /* ── Print button ───────────────────────────────────────────────── */
  .print-bar {{
    position: fixed; bottom: 0; left: 0; right: 0;
    background: #1e40af; padding: 10px;
    text-align: center; z-index: 9999;
  }}
  .print-btn {{
    background: #fff; color: #1e40af; border: none;
    padding: 8px 28px; border-radius: 6px; font-size: 14px;
    font-weight: 700; cursor: pointer; margin: 0 6px;
  }}
  .download-btn {{
    background: transparent; color: #fff; border: 1px solid #93c5fd;
    padding: 8px 20px; border-radius: 6px; font-size: 13px;
    font-weight: 600; cursor: pointer; margin: 0 6px;
  }}

  @media print {{
    body {{ print-color-adjust: exact; -webkit-print-color-adjust: exact; }}
    .no-print {{ display: none !important; }}
    .print-bar {{ display: none !important; }}
    .page {{ margin-bottom: 0; }}
  }}
</style>
</head>
<body>
<div class="page">

  {guinea_header_html}

  <!-- School header -->
  <div class="school-header">
    <div>{logo_html}</div>
    <div class="school-info">
      <div class="school-name">{esc(school_name)}</div>
      <div class="school-contact">{school_contact_html}</div>
    </div>
  </div>

  <!-- Document title -->
  <div class="doc-title">
    <h2>Bulletin Officiel de Notes</h2>
    <p>{esc(term or "Période")} &nbsp;·&nbsp; Année scolaire {esc(academic_year or "——")}</p>
  </div>

  <!-- Student info -->
  <div class="info-grid">
    <div class="info-item">
      <span class="info-label">Nom &amp; Prénom</span>
      <span class="info-value">{esc(student_name)}</span>
    </div>
    <div class="info-item">
      <span class="info-label">Matricule</span>
      <span class="info-value">{esc(registration_number or "—")}</span>
    </div>
    <div class="info-item">
      <span class="info-label">Date de naissance</span>
      <span class="info-value">{esc(date_of_birth or "—")}</span>
    </div>
    <div class="info-item">
      <span class="info-label">Sexe</span>
      <span class="info-value">{gender_display}</span>
    </div>
    <div class="info-item">
      <span class="info-label">Classe</span>
      <span class="info-value">{esc(classroom or "—")}</span>
    </div>
    <div class="info-item">
      <span class="info-label">Niveau</span>
      <span class="info-value">{esc(level or "—")}</span>
    </div>
  </div>

  <!-- Grades table -->
  <table class="grades-table">
    <thead>
      <tr>
        <th style="text-align:left;width:45%;">Matière</th>
        <th style="width:15%;">Coeff.</th>
        <th style="width:20%;">Moyenne</th>
        <th style="width:20%;">Appréciation</th>
      </tr>
    </thead>
    <tbody>
      {subject_rows_html}
    </tbody>
  </table>

  <!-- Stats: average, rank, mention -->
  <div class="stats-row">
    <div class="stat-box" style="background:{avg_box_bg};color:#fff;">
      <span class="stat-label" style="color:rgba(255,255,255,.8);">Moyenne Générale</span>
      <span class="stat-value">{avg_display}</span>
      <span class="stat-sub">{esc(mention)}</span>
    </div>
    <div class="stat-box" style="background:#f0f9ff;border:1px solid #bae6fd;">
      <span class="stat-label" style="color:#0369a1;">Rang dans la classe</span>
      <span class="stat-value" style="color:#0c4a6e;font-size:18px;">{rank_html}</span>
      <span class="stat-sub" style="color:#0369a1;">élèves</span>
    </div>
    <div class="stat-box" style="background:{mention_bg};border:1px solid #d1d5db;">
      <span class="stat-label" style="color:#374151;">Mention</span>
      <span class="stat-value" style="color:{avg_color};font-size:13px;text-align:center;">{esc(mention)}</span>
    </div>
  </div>

  <!-- Absences -->
  <div class="absences-box">
    <span class="absences-icon">📋</span>
    <div>
      <div class="absences-label">Absences &amp; Retards — {esc(term or "Période")}</div>
      <div class="absences-value">{absences_html}</div>
    </div>
  </div>

  <!-- Decision & appreciation -->
  <div class="council-grid">
    <div class="council-box">
      <div class="council-title">Appréciation du professeur principal</div>
      <div class="council-content" style="color:#374151;font-weight:400;">
        {esc(director_comment) if director_comment else '<span style="color:#9ca3af;font-style:italic;">—</span>'}
      </div>
    </div>
    <div class="council-box" style="border-color:{decision_color};">
      <div class="council-title">Décision du conseil de classe</div>
      <div class="council-content" style="color:{decision_color};font-size:14px;">
        {decision_display}
      </div>
    </div>
  </div>

  <!-- Signatures -->
  <div class="sig-grid">
    <div class="sig-box">
      <div class="sig-title">Cachet &amp; Signature du Directeur</div>
      <div class="sig-hint">À apposer avant remise aux parents</div>
    </div>
    <div class="sig-box">
      <div class="sig-title">Professeur Principal</div>
      <div class="sig-hint">Date et signature</div>
    </div>
    <div class="sig-box">
      <div class="sig-title">Signature des Parents / Tuteurs</div>
      <div class="sig-hint">Lu et pris connaissance</div>
    </div>
  </div>

  <div class="footer">
    Bulletin généré le {now_str} &nbsp;·&nbsp; {esc(school_name)}
    &nbsp;·&nbsp; <strong>Confidentiel</strong> — Réservé aux parents et tuteurs légaux
    &nbsp;·&nbsp; Academy Guinéenne
  </div>

</div>

<!-- Print bar (hidden on print) -->
<div class="print-bar no-print">
  <button class="print-btn" onclick="window.print()">🖨️ Imprimer / Enregistrer en PDF</button>
  <button class="download-btn" onclick="downloadHtml()">⬇️ Télécharger .html</button>
</div>

<script>
function downloadHtml() {{
  const a = document.createElement('a');
  a.href = 'data:text/html;charset=utf-8,' + encodeURIComponent(document.documentElement.outerHTML);
  a.download = 'bulletin_{{safe_name}}_{{safe_term}}.html';
  a.click();
}}
</script>

</body>
</html>""".replace(
    "{safe_name}", student_name.replace(" ", "_")[:30],
).replace(
    "{safe_term}", (term or "trimestre").replace(" ", "_")[:20],
)


# ── Smart endpoint v2 ──────────────────────────────────────────────────────────

def _authorize_report_card_access(
    current_user: dict, db: Session, tenant_id: str, student_id: str,
    classroom_id: Optional[str] = None,
) -> None:
    """Raises 403 unless the caller may see this student's report card.
    Shared by the HTML (v2) and PDF endpoints so both enforce the exact
    same ownership rule (institutional-readiness audit, 2026-09)."""
    # A grades:read grant alone must not expose other classes' bulletins.
    # The separate certificate flow calls this helper without classroom_id.
    if classroom_id is not None and is_scoped_teacher(current_user):
        if not teacher_teaches_class(
            db, tenant_id=tenant_id, user_id=current_user.get("id"),
            class_id=classroom_id,
        ):
            raise HTTPException(status_code=403, detail="Bulletin hors du périmètre de cet enseignant")

    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
                          "DEPARTMENT_HEAD", "SECRETARY", "STAFF"}
    if not privileged:
        # ALUMNI has grades:read but must never access another pupil's
        # bulletin. Unknown future roles granted grades:read also fail
        # closed unless explicitly mapped to a student/parent relationship.
        if not (roles & {"STUDENT", "PARENT", "ALUMNI"}):
            raise HTTPException(status_code=403, detail="Accès refusé à ce bulletin")
        # ORM queries (not raw text() SQL) so the GUID TypeDecorator handles
        # the SQLite-hex-vs-Postgres-native-UUID storage difference
        # transparently on both bind and result — a raw text() query
        # bypasses that coercion entirely and silently never matches on
        # SQLite, even for a legitimate owner.
        user_id = current_user.get("id")
        allowed_ids: set[str] = set()
        if roles & {"STUDENT", "ALUMNI"}:
            own_email = db.query(UserModel.email).filter(UserModel.id == user_id).scalar()
            # A user without an email must NOT match every student whose
            # email is NULL (common for newly enrolled minors). Null-equality
            # used to turn an unlinked STUDENT account into tenant-wide access.
            from sqlalchemy import or_
            ownership = StudentModel.user_id == user_id
            if own_email:
                ownership = or_(ownership, StudentModel.email == own_email)
            rows = db.query(StudentModel.id).filter(
                StudentModel.tenant_id == tenant_id, ownership,
            ).all()
            allowed_ids.update(str(r[0]) for r in rows)
        if "PARENT" in roles:
            rows = db.query(ParentStudentModel.student_id).filter(
                ParentStudentModel.tenant_id == tenant_id,
                ParentStudentModel.parent_id == user_id,
            ).all()
            allowed_ids.update(str(r[0]) for r in rows)
        # GUID storage differs between SQLite (hex) and PostgreSQL (UUID).
        # Canonicalize both the requested ID and the authorized ID list.
        allowed_ids = {str(UUID(str(value))) for value in allowed_ids}
        if str(UUID(str(student_id))) not in allowed_ids:
            raise HTTPException(status_code=403, detail="Accès refusé à ce bulletin")


def _require_report_card_in_scope(db: Session, tenant_id: str, current_user: dict, student_id, classroom_id) -> None:
    """Périmètre par cycle (B2c-2), AVANT la mise en forme (et avant toute mise en file) : un
    bulletin contient les notes de l'élève ET le rang / les statistiques de sa classe ; l'élève et
    la classe doivent donc être dans le périmètre. Même 404 qu'un bulletin dont l'inscription,
    la classe ou la période n'existent pas. Sans effet pour un compte non restreint."""
    if not is_cycle_restricted(current_user):
        return
    try:
        require_student_in_scope(db, tenant_id, current_user, student_id)
        require_class_in_scope(db, tenant_id, current_user, classroom_id)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Inscription, classe ou période introuvable") from None


def _validate_report_card_academic_context(
    db: Session, *, tenant_id: str, student_id: str,
    classroom_id: str, term_id: str,
) -> None:
    """Do not issue a document for an invented student/class/period pairing.

    Historical enrollments remain eligible, including withdrawn/graduated
    records: a past bulletin must not disappear after a student's transfer.
    The enrollment year, class year (if set), and term year must agree.
    """
    stmt = text("""
        SELECT 1
          FROM enrollments e
          JOIN classes c
            ON c.id = e.class_id AND c.tenant_id = e.tenant_id
          JOIN terms t
            ON t.id = :term_id AND t.tenant_id = e.tenant_id
           AND t.academic_year_id = e.academic_year_id
         WHERE e.tenant_id = :tenant_id
           AND e.student_id = :student_id
           AND e.class_id = :classroom_id
           AND (c.academic_year_id IS NULL OR c.academic_year_id = e.academic_year_id)
         LIMIT 1
    """).bindparams(
        bindparam("tenant_id", type_=GUID()),
        bindparam("student_id", type_=GUID()),
        bindparam("classroom_id", type_=GUID()),
        bindparam("term_id", type_=GUID()),
    )
    valid = db.execute(stmt, {
        "tenant_id": tenant_id, "student_id": student_id,
        "classroom_id": classroom_id, "term_id": term_id,
    }).first()
    if not valid:
        raise HTTPException(status_code=404, detail="Inscription, classe ou période introuvable")


def _build_report_card_html(db: Session, body: SmartReportCardRequest, tenant_id: str) -> tuple[str, dict]:
    """Fetch all data and build the bulletin HTML for one student. Shared by
    the HTML (v2) and PDF endpoints so a PDF is never anything other than
    this exact same server-computed document rendered to a file, rather
    than a second, divergent code path (institutional-readiness audit,
    2026-09, P1-1 — server-side PDF generation for official documents).
    Returns (html_content, meta) where meta = {student_name, average, rank,
    class_total}."""
    _validate_report_card_academic_context(
        db, tenant_id=tenant_id, student_id=body.student_id,
        classroom_id=body.classroom_id, term_id=body.term_id,
    )
    info = _fetch_student_data(db, body.student_id, tenant_id)
    s = info["student"]
    t = info["tenant"]
    if not s:
        raise HTTPException(status_code=404, detail="Élève introuvable")

    # Classroom + level
    cls_row = db.execute(text("""
        SELECT c.name AS class_name, l.name AS level_name, l.id AS level_id, ay.name AS year_name
        FROM classes c
        LEFT JOIN levels l ON c.level_id = l.id
        LEFT JOIN academic_years ay ON c.academic_year_id = ay.id
        WHERE c.id = :cid AND c.tenant_id = :tid
    """), {"cid": body.classroom_id, "tid": tenant_id}).mappings().first()

    # Term
    term_row = db.execute(text("""
        SELECT name, start_date, end_date FROM terms
        WHERE id = :tid_term AND tenant_id = :tid
    """), {"tid_term": body.term_id, "tid": tenant_id}).mappings().first()

    # Grades
    grades = _fetch_grades_for_term(db, body.student_id, body.term_id, tenant_id, body.classroom_id)
    general_avg = _compute_average(grades)

    # Absences
    absences = {"excused": 0, "absent": 0, "late": 0}
    if term_row and term_row["start_date"] and term_row["end_date"]:
        absences = _fetch_absences(
            db, body.student_id,
            term_row["start_date"], term_row["end_date"], tenant_id
        )

    # Class rank
    rank, total = _compute_class_rank(db, body.classroom_id, body.term_id, tenant_id, body.student_id)

    # Tenant settings (logo URL, show_guinea_header)
    settings: dict = {}
    if t and t.get("settings"):
        raw = t["settings"]
        settings = raw if isinstance(raw, dict) else {}

    # Format DOB
    dob = s.get("date_of_birth")
    dob_str = dob.strftime("%d/%m/%Y") if dob and hasattr(dob, "strftime") else (str(dob) if dob else "")

    html_content = _build_bulletin_v2(
        rules=effective_rules(db, tenant_id, cls_row["level_id"] if cls_row else None),
        school_name=t["name"] if t else "École",
        school_address=t.get("address") or "" if t else "",
        school_phone=t.get("phone") or "" if t else "",
        school_email=t.get("email") or "" if t else "",
        school_logo_url=settings.get("logoUrl", ""),
        student_name=f"{s.get('first_name', '')} {s.get('last_name', '')}".strip(),
        registration_number=s.get("registration_number") or "",
        date_of_birth=dob_str,
        gender=s.get("gender") or "",
        classroom=cls_row["class_name"] if cls_row else "",
        level=cls_row["level_name"] if cls_row else "",
        academic_year=cls_row["year_name"] if cls_row else "",
        term=term_row["name"] if term_row else "",
        grades=grades,
        general_average=general_avg,
        class_rank=rank,
        class_total=total,
        absences_excused=absences["excused"],
        absences_absent=absences["absent"],
        absences_late=absences["late"],
        director_comment=body.director_comment or "",
        decision=body.decision or "",
        show_guinea_header=body.show_guinea_header,
    )

    student_name = f"{s.get('first_name', '')} {s.get('last_name', '')}".strip()
    return html_content, {
        "student_name": student_name,
        "average": f"{general_avg:.2f}" if general_avg >= 0 else None,
        "rank": rank,
        "class_total": total,
    }


@router.post("/generate-report-card/v2/")
def generate_smart_report_card(
    request: Request,
    body: SmartReportCardRequest,
    db: Session = Depends(get_db),
    # SECURITY (institutional-readiness audit, 2026-09): previously
    # get_current_user() only — this endpoint fetches a student's real
    # grades/rank/absences server-side by student_id, so any authenticated
    # STUDENT or PARENT could pass a classmate's (or unrelated child's)
    # student_id and download their full report card. require_permission
    # keeps the same broad grant grades:read already has (STUDENT/PARENT
    # included, matching every other grades endpoint); the ownership check
    # below narrows it to "your own" for those two roles specifically —
    # same pattern already established in academic/grades.py::list_grades.
    current_user: dict = Depends(require_permission("grades:read")),
):
    """
    POST /school-life/generate-report-card/v2/
    Fully DB-driven bulletin: provide only IDs, all data fetched server-side.
    Returns base64-encoded A4 HTML ready for print-to-PDF.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Tenant context required")

    _require_report_card_in_scope(db, tenant_id, current_user, body.student_id, body.classroom_id)
    _authorize_report_card_access(current_user, db, tenant_id, body.student_id, body.classroom_id)

    try:
        html_content, meta = _build_report_card_html(db, body, tenant_id)
        encoded = base64.b64encode(html_content.encode("utf-8")).decode("ascii")
        return {
            "html": encoded,
            "format": "html",
            "count": 1,
            **meta,
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("generate-report-card/v2 error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Erreur lors de la génération du bulletin")


def _pdf_attachment_disposition(prefix: str, person_name: Optional[str], fallback: str) -> str:
    """En-tête Content-Disposition sûr pour un document nominatif.

    Un en-tête HTTP doit rester en ASCII : « Fodé » ou « Aïssatou »
    produisaient un octet latin-1 brut (\\w accepte l'Unicode), illisible
    pour les clients stricts. Nom ASCII translittéré dans `filename`, nom
    exact encodé en UTF-8 dans `filename*` (RFC 6266 / RFC 5987).
    """
    raw = (person_name or "").strip() or fallback
    unicode_name = re.sub(r"[^\w\-]+", "_", raw).strip("_") or fallback
    ascii_raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_raw).strip("_") or fallback
    return (
        f'attachment; filename="{prefix}_{ascii_name}.pdf"; '
        f"filename*=UTF-8''{quote(f'{prefix}_{unicode_name}.pdf')}"
    )


@router.post("/generate-report-card/pdf/")
def generate_report_card_pdf(
    request: Request,
    body: SmartReportCardRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("grades:read")),
):
    """
    POST /school-life/generate-report-card/pdf/

    SECURITY/COMPLIANCE (national-readiness audit, 2026-09, P1-1): the only
    official-document path before this was generate-report-card/v2/, which
    hands the browser HTML to print — a bulletin issued that way is never a
    real file: nothing is produced that can be archived server-side, hashed,
    or handed to a batch/export job unattended (no browser to drive). This
    renders the EXACT SAME server-computed bulletin (_build_report_card_html,
    shared with v2 — not a second, divergent template) to real PDF bytes via
    WeasyPrint, so the document a school issues is something the platform
    can actually keep a copy of.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Tenant context required")

    _require_report_card_in_scope(db, tenant_id, current_user, body.student_id, body.classroom_id)
    _authorize_report_card_access(current_user, db, tenant_id, body.student_id, body.classroom_id)

    try:
        html_content, meta = _build_report_card_html(db, body, tenant_id)

        from weasyprint import HTML
        # SECURITY (10th audit sweep, 2026-09-28): the HTML embeds
        # tenant-admin-controlled logoUrl (settings JSON) as an <img src>.
        # WeasyPrint fetches it server-side during rendering — without
        # url_fetcher, a malicious logoUrl (e.g. pointing at cloud metadata
        # or an internal service) would be a blind SSRF. See
        # ssrf_protection.py for the full writeup.
        pdf_bytes = HTML(string=html_content, url_fetcher=get_weasyprint_safe_url_fetcher()).write_pdf()

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": _pdf_attachment_disposition("Bulletin", meta["student_name"], "bulletin")},
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("generate-report-card/pdf error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Erreur lors de la génération du PDF")


def _class_subject_statistics(student_ids: list[str], grades_by_student: dict) -> list[dict]:
    """Statistiques de classe par matière pour la période, à partir des MÊMES
    lignes de notes que le bulletin : moyenne de chaque élève dans la matière
    (moyenne simple de ses notes ramenées sur /20, étape 1 de
    compute_weighted_average), puis moyenne de classe et meilleure moyenne
    sur les élèves notés. Matières identifiées par leur identifiant : deux
    matières de même nom restent distinctes."""
    from app.services.grading import _validated_coefficient, _validated_score_scale

    subjects: dict[str, dict] = {}
    for sid in student_ids:
        per_subject: dict[str, list[float]] = {}
        for g in grades_by_student.get(sid, []):
            # UUID canonique (SQLite renvoie de l'hexadécimal sans tirets).
            subject_id = str(UUID(str(g["subject_id"]))) if g.get("subject_id") else None
            key = subject_id or f"name:{g.get('subject_name')}"
            score, max_s = _validated_score_scale(g)
            subjects.setdefault(key, {
                "subject_id": subject_id,
                "subject_name": g.get("subject_name") or "Matière inconnue",
                "coefficient": _validated_coefficient(g),
                "student_averages": [],
            })
            if score is not None:
                per_subject.setdefault(key, []).append(score / max_s * 20)
        for key, values in per_subject.items():
            subjects[key]["student_averages"].append(sum(values) / len(values))

    result = []
    for data in subjects.values():
        averages = data.pop("student_averages")
        result.append({
            **data,
            "class_average": round(sum(averages) / len(averages), 2) if averages else None,
            "best_average": round(max(averages), 2) if averages else None,
            "graded_students": len(averages),
        })
    result.sort(key=lambda r: (r["subject_name"], r["subject_id"] or ""))
    return result


@router.get("/report-cards/class-summary/")
def get_report_card_class_summary(
    request: Request,
    classroom_id: UUID = Query(...),
    term_id: UUID = Query(...),
    db: Session = Depends(get_db),
    # Même garde que l'export groupé : une synthèse de classe expose les
    # moyennes et rangs de tous les élèves. STUDENT/PARENT n'ont que
    # grades:read ; un enseignant à périmètre limité est refusé plus bas.
    current_user: dict = Depends(require_permission("grades:write")),
):
    """
    GET /school-life/report-cards/class-summary/?classroom_id=&term_id=

    Moyenne et rang officiels de chaque élève actif de la classe pour la
    période, calculés par les mêmes fonctions que le bulletin HTML/PDF
    (_fetch_grades_for_term_batch, _compute_average,
    _rank_batch_from_bulletin_grades). Remplace l'estimation que la page
    admin Bulletins recalculait dans le navigateur sur toutes les périodes.
    `average` vaut None et `rank` 0 pour un élève sans note calculable,
    exactement comme les métadonnées de /generate-report-card/v2/.

    Champs ajoutés pour l'onglet « Analyse des résultats » : `passing_grade`
    (seuil de réussite effectif du niveau de la classe, comme le bulletin)
    et `subjects` (statistiques de classe par matière pour la période).
    `items[].color` : couleur de la moyenne selon les règles du niveau
    (`grade_color`, celle du bulletin PDF), None sans moyenne.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Tenant context required")
    if is_scoped_teacher(current_user):
        raise HTTPException(status_code=403, detail="Synthèse de classe réservée à l'administration")
    # Périmètre par cycle (B2c-2) : donnée de classe (moyennes et rangs de ses élèves).
    require_class_in_scope(db, tenant_id, current_user, classroom_id)

    _validate_batch_report_card_period(
        db, tenant_id=tenant_id, classroom_id=str(classroom_id), term_id=str(term_id),
    )
    student_ids = _active_class_student_ids(db, str(classroom_id), tenant_id)
    grades_by_student = _normalize_batch_grade_keys(
        _fetch_grades_for_term_batch(db, str(classroom_id), str(term_id), tenant_id)
    )
    ranks = _rank_batch_from_bulletin_grades(student_ids, grades_by_student)

    level_row = db.execute(
        text("SELECT level_id FROM classes WHERE id = :cid AND tenant_id = :tid").bindparams(
            bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()),
        ),
        {"cid": str(classroom_id), "tid": tenant_id},
    ).first()
    level_id = str(level_row[0]) if level_row and level_row[0] else None
    rules = effective_rules(db, tenant_id, level_id)

    items = []
    for sid in student_ids:
        average = _compute_average(grades_by_student.get(sid, []))
        rank, _total = ranks[sid]
        items.append({
            "student_id": sid,
            "average": f"{average:.2f}" if average >= 0 else None,
            "rank": rank,
            # Même couleur que la moyenne générale du bulletin PDF (règles du
            # niveau) : la page Bulletins ne recalcule plus avec 10/14 en dur.
            "color": grade_color(average, rules) if average >= 0 else None,
        })

    return {
        "classroom_id": str(classroom_id),
        "term_id": str(term_id),
        "class_total": len(student_ids),
        "passing_grade": float(rules["passing_grade"]),
        "items": items,
        "subjects": _class_subject_statistics(student_ids, grades_by_student),
    }


# ── Certificates (enrollment / attendance / level) ─────────────────────────────
#
# national-readiness audit, 2026-09: the only certificate generator in the
# product was Certificates.tsx (admin UI) — pure client-side HTML handed to
# window.print(), the same "not a real file" problem the bulletin had
# before generate-report-card/pdf/ (P1-1). This is the second official
# document moved to a real, server-generated PDF (WeasyPrint), so it can be
# archived/hashed/handed to a batch job the same way. The wording below
# mirrors Certificates.tsx's three certificate types verbatim so switching
# a school over doesn't change what the document says.

_CERTIFICATE_TITLES = {
    "enrollment": "Attestation de scolarité",
    "attendance": "Attestation de fréquentation",
    "level": "Attestation de niveau",
}


def _fetch_current_enrollment(db: Session, student_id: str, tenant_id: str) -> Optional[dict]:
    """Current-year classroom/level for one student, same "current academic
    year" notion Certificates.tsx uses client-side (academic_years.is_current).\n    Bind UUIDs with GUID so SQLite CHAR(32) and PostgreSQL UUID both match."""
    row = db.execute(text("""
        SELECT c.name AS class_name, l.name AS level_name, ay.name AS year_name
        FROM enrollments e
        JOIN classes c ON e.class_id = c.id
           AND c.tenant_id = e.tenant_id
           AND (c.academic_year_id IS NULL OR c.academic_year_id = e.academic_year_id)
        LEFT JOIN levels l ON c.level_id = l.id AND l.tenant_id = e.tenant_id
        JOIN academic_years ay ON e.academic_year_id = ay.id
           AND ay.tenant_id = e.tenant_id
        WHERE e.student_id = :sid AND e.tenant_id = :tid
          AND ay.is_current = true AND e.status = 'ACTIVE'
        ORDER BY e.enrollment_date DESC NULLS LAST, e.created_at DESC
        LIMIT 1
    """).bindparams(
        bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID()),
    ), {"sid": student_id, "tid": tenant_id}).mappings().first()
    return dict(row) if row else None


_FRENCH_MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
                  "septembre", "octobre", "novembre", "décembre")


def _french_date(day: date) -> str:
    """« 21 décembre 2026 » sans dépendre de la locale du serveur (%B donnait « December »)."""
    return f"{day.day} {_FRENCH_MONTHS[day.month - 1]} {day.year}"


def _build_certificate_html(
    *,
    certificate_type: str,
    school_name: str,
    school_address: str = "",
    school_phone: str = "",
    school_email: str = "",
    school_logo_url: str = "",
    school_city: str = "",
    director_name: str = "",
    director_signature_url: str = "",
    secretary_name: str = "",
    secretary_signature_url: str = "",
    student_name: str,
    registration_number: str = "",
    date_of_birth: str = "",
    class_name: str = "",
    level_name: str = "",
    academic_year: str = "",
) -> str:
    """Same document Certificates.tsx renders client-side for
    window.print() — ported here so it can also be produced as a real PDF
    server-side. Every interpolated value is escaped: tenant/director/
    secretary fields and student names are user-editable data, not
    trusted markup."""
    esc = html_mod.escape
    title = _CERTIFICATE_TITLES.get(certificate_type, _CERTIFICATE_TITLES["enrollment"])
    today = _french_date(datetime.now().date())

    class_display = f"{class_name} ({level_name})" if class_name and level_name else (class_name or level_name or "")

    content_by_type = {
        "enrollment": f"est régulièrement inscrit(e) dans notre établissement pour l'année académique {esc(academic_year)} en classe de {esc(class_display)}.",
        "attendance": f"est régulièrement scolarisé(e) dans notre établissement au titre de l'année académique {esc(academic_year)}. Il/Elle est actuellement en classe de {esc(class_display)}.",
        "level": f"a atteint le niveau {esc(level_name or class_name)} au cours de l'année académique {esc(academic_year)} dans notre établissement.",
    }
    body_text = content_by_type.get(certificate_type, content_by_type["enrollment"])

    logo_html = f'<img src="{esc(school_logo_url)}" alt="Logo" style="width:60px;height:60px;margin:0 auto 8px;display:block;" />' if school_logo_url else ""

    school_info_parts = [p for p in [
        esc(school_address) if school_address else "",
        f"Tél : {esc(school_phone)}" if school_phone else "",
        esc(school_email) if school_email else "",
    ] if p]
    school_info_html = " &nbsp;|&nbsp; ".join(school_info_parts)

    director_sig_html = (
        f'<img src="{esc(director_signature_url)}" alt="Signature" style="height:50px;max-width:150px;object-fit:contain;margin:5px auto;display:block;" />'
        if director_signature_url else
        '<div style="height:50px;border-bottom:1px solid #333;margin:5px auto;width:120px;"></div>'
    )
    secretary_sig_html = (
        f'<img src="{esc(secretary_signature_url)}" alt="Signature" style="height:50px;max-width:150px;object-fit:contain;margin:5px auto;display:block;" />'
        if secretary_signature_url else
        '<div style="height:50px;border-bottom:1px solid #333;margin:5px auto;width:120px;"></div>'
    )

    return f"""
    <!DOCTYPE html>
    <html lang="fr">
    <head>
    <meta charset="UTF-8">
    <title>{esc(title)}</title>
    <style>
      @page {{ size: A4; margin: 15mm; }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      body {{ font-family: 'Times New Roman', Times, serif; font-size: 12pt; line-height: 1.5; color: #333; }}
      .header {{ text-align: center; border-bottom: 2px double #1a365d; padding-bottom: 12px; margin-bottom: 15px; }}
      .school-name {{ font-size: 18pt; font-weight: bold; color: #1a365d; margin-bottom: 4px; }}
      .school-info {{ font-size: 9pt; color: #666; line-height: 1.3; }}
      .title {{ text-align: center; font-size: 16pt; font-weight: bold; text-transform: uppercase; letter-spacing: 3px; margin: 20px 0; color: #1a365d; text-decoration: underline; text-underline-offset: 6px; }}
      .content {{ text-align: justify; padding: 0 15px; }}
      .content p {{ margin-bottom: 12px; }}
      .student-info {{ text-align: center; margin: 15px 0; padding: 10px; background: linear-gradient(180deg, transparent 40%, #fef3c7 40%); }}
      .student-name {{ font-weight: bold; font-size: 14pt; text-transform: uppercase; color: #1a365d; }}
      .details {{ margin: 10px 0; padding: 8px 15px; background: #f8f9fa; border-radius: 4px; font-size: 11pt; }}
      .purpose {{ font-style: italic; margin-top: 15px; padding-top: 10px; border-top: 1px dashed #ccc; }}
      .footer {{ margin-top: 40px; }}
      .date-location {{ text-align: right; margin-bottom: 20px; font-size: 11pt; }}
      .signatures {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; }}
      .signature-block {{ text-align: center; min-width: 180px; }}
      .signature-title {{ font-weight: bold; font-size: 10pt; margin-bottom: 5px; color: #1a365d; }}
      .signature-name {{ font-size: 10pt; font-weight: 500; }}
      .stamp-area {{ border: 1.5px dashed #999; width: 80px; height: 80px; display: flex; align-items: center; justify-content: center; color: #999; font-size: 8pt; border-radius: 50%; margin: 0 auto; }}
      .ref-number {{ font-size: 8pt; color: #888; text-align: center; margin-top: 10px; padding-top: 8px; border-top: 1px solid #eee; }}
    </style>
    </head>
    <body>
      <div class="header">
        {logo_html}
        <div class="school-name">{esc(school_name)}</div>
        <div class="school-info">{school_info_html}</div>
      </div>

      <div class="title">{esc(title)}</div>

      <div class="content">
        <p>Je soussigné(e), <strong>{esc(director_name or "Le/La Directeur(trice)")}</strong>, Directeur/Directrice de l'établissement <strong>{esc(school_name)}</strong>, atteste par la présente que :</p>

        <div class="student-info"><span class="student-name">{esc(student_name)}</span></div>

        <div class="details">
          <strong>Date de naissance :</strong> {esc(date_of_birth or "Non renseignée")}<br>
          {f"<strong>N° Enregistrement :</strong> {esc(registration_number)}" if registration_number else ""}
        </div>

        <p>{body_text}</p>

        <p class="purpose">En foi de quoi, la présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.</p>
      </div>

      <div class="footer">
        <div class="date-location">Fait à {esc(school_city or "_______________")}, le {esc(today)}</div>

        <div class="signatures">
          <div class="signature-block">
            <div class="signature-title">Le/La Secrétaire Général(e)</div>
            {secretary_sig_html}
            <div class="signature-name">{esc(secretary_name)}</div>
          </div>
          <div class="stamp-area">Cachet</div>
          <div class="signature-block">
            <div class="signature-title">Le/La Directeur(trice)</div>
            {director_sig_html}
            <div class="signature-name">{esc(director_name)}</div>
          </div>
        </div>

        <div class="ref-number">Document généré électroniquement — validité vérifiable auprès de l'établissement</div>
      </div>
    </body>
    </html>
    """


def _authorize_certificate_teacher_scope(
    current_user: dict, db: Session, tenant_id: str, student_id: str,
) -> None:
    """A teacher may issue a certificate only for a student on their roster.

    Use ORM GUID columns instead of raw SQL to work on SQLite and PostgreSQL.
    Only active enrollments in the current academic year count: a past
    teacher must not issue a present-day certificate after a pupil transfers.
    This guard does not alter family or administrative ownership permissions.
    """
    if not is_scoped_teacher(current_user):
        return

    from sqlalchemy import and_
    from app.models.enrollment import Enrollment
    from app.models.classroom import Classroom
    from app.models.academic_year import AcademicYear

    # An official current-year certificate must be authorized against the
    # pupil's CURRENT class. An old enrollment in a teacher's former class
    # must not grant access after the pupil transfers to another class.
    assigned_classes = (
        db.query(Enrollment.class_id)
        .join(Classroom, and_(
            Classroom.id == Enrollment.class_id,
            Classroom.tenant_id == Enrollment.tenant_id,
            Classroom.academic_year_id == Enrollment.academic_year_id,
        ))
        .join(AcademicYear, and_(
            AcademicYear.id == Enrollment.academic_year_id,
            AcademicYear.tenant_id == Enrollment.tenant_id,
        ))
        .filter(
            Enrollment.tenant_id == tenant_id,
            Enrollment.student_id == student_id,
            Enrollment.status == "ACTIVE",
            AcademicYear.is_current.is_(True),
        )
        .distinct()
        .all()
    )
    if not any(
        teacher_teaches_class(
            db, tenant_id=tenant_id, user_id=current_user.get("id"),
            class_id=str(class_id),
        )
        for (class_id,) in assigned_classes
    ):
        raise HTTPException(
            status_code=403, detail="Attestation hors du périmètre de cet enseignant"
        )


@router.post("/generate-certificate/pdf/")
def generate_certificate_pdf(
    request: Request,
    body: CertificateRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:read")),
):
    """
    POST /school-life/generate-certificate/pdf/

    Server-side PDF for the enrollment/attendance/level certificate
    (national-readiness audit, 2026-09) — second official document moved
    off the client-only window.print() path, same WeasyPrint approach as
    generate-report-card/pdf/ above.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Tenant context required")

    if body.certificate_type not in _CERTIFICATE_TITLES:
        raise HTTPException(status_code=400, detail="Type d'attestation invalide")

    # SECURITY: "students:read" is also granted to PARENT/ALUMNI — without
    # this, any parent could pull ANY student's certificate in the tenant
    # by guessing/enumerating student_id, not just their own child's. Same
    # ownership rule already proven for the report card endpoints above
    # (the function's name predates this second use; the check itself is
    # generic to "does this caller own this student record").
    require_student_in_scope(db, tenant_id, current_user, body.student_id)  # périmètre par cycle (B2c-2)
    _authorize_report_card_access(current_user, db, tenant_id, body.student_id)
    _authorize_certificate_teacher_scope(current_user, db, tenant_id, body.student_id)

    try:
        info = _fetch_student_data(db, body.student_id, tenant_id)
        s, t = info["student"], info["tenant"]
        if not s:
            raise HTTPException(status_code=404, detail="Élève introuvable")

        enrollment = _fetch_current_enrollment(db, body.student_id, tenant_id)
        # An official attestation must not certify current schooling for a
        # student who has no active enrollment in the current academic year.
        # Historical proof requires a separate, explicitly dated workflow.
        if not enrollment:
            raise HTTPException(
                status_code=404, detail="Aucune inscription active pour l'année scolaire en cours"
            )

        dob = s.get("date_of_birth")
        dob_str = dob.strftime("%d/%m/%Y") if dob and hasattr(dob, "strftime") else (str(dob) if dob else "")
        student_name = f"{s.get('last_name', '')} {s.get('first_name', '')}".strip()

        settings: dict = {}
        if t and t.get("settings"):
            raw = t["settings"]
            settings = raw if isinstance(raw, dict) else {}

        html_content = _build_certificate_html(
            certificate_type=body.certificate_type,
            school_name=t["name"] if t else "École",
            school_address=(t.get("address") or "") if t else "",
            school_phone=(t.get("phone") or "") if t else "",
            school_email=(t.get("email") or "") if t else "",
            school_logo_url=settings.get("logoUrl", ""),
            school_city=(t.get("city") or "") if t else "",
            director_name=(t.get("director_name") or "") if t else "",
            director_signature_url=(t.get("director_signature_url") or "") if t else "",
            secretary_name=(t.get("secretary_name") or "") if t else "",
            secretary_signature_url=(t.get("secretary_signature_url") or "") if t else "",
            student_name=student_name,
            registration_number=s.get("registration_number") or "",
            date_of_birth=dob_str,
            class_name=enrollment.get("class_name") or s.get("class_name") or "",
            level_name=enrollment.get("level_name") or s.get("level") or "",
            academic_year=enrollment.get("year_name") or s.get("academic_year") or "",
        )

        from weasyprint import HTML
        # SECURITY (10th audit sweep, 2026-09-28): same SSRF concern as
        # generate-report-card/pdf/ above — logoUrl AND the two signature
        # URLs here are all tenant-admin-controlled and embedded as <img
        # src>. See ssrf_protection.py.
        pdf_bytes = HTML(string=html_content, url_fetcher=get_weasyprint_safe_url_fetcher()).write_pdf()

        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": _pdf_attachment_disposition("Attestation", student_name, "attestation")},
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.error("generate-certificate/pdf error: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Erreur lors de la génération du PDF")


def _validate_batch_report_card_period(
    db: Session, *, tenant_id: str, classroom_id: str, term_id: str,
) -> None:
    """Reject a class/term pairing from different academic years or tenants.

    Called inside the worker as well as by the synchronous fallback,
    before fetching grades or generating any official batch document.
    """
    stmt = text("""
        SELECT 1
          FROM classes c
          JOIN academic_years ay
            ON ay.id = c.academic_year_id AND ay.tenant_id = c.tenant_id
          JOIN terms t
            ON t.academic_year_id = ay.id AND t.tenant_id = c.tenant_id
         WHERE c.id = :cid AND c.tenant_id = :tid
           AND t.id = :term_id
         LIMIT 1
    """).bindparams(
        bindparam("cid", type_=GUID()),
        bindparam("tid", type_=GUID()),
        bindparam("term_id", type_=GUID()),
    )
    if not db.execute(stmt, {
        "cid": classroom_id, "tid": tenant_id, "term_id": term_id,
    }).first():
        raise HTTPException(
            status_code=404, detail="Classe ou période scolaire incompatible"
        )


def _normalize_batch_grade_keys(grades_by_student: dict) -> dict:
    """Use the same canonical UUID representation for every student's grades."""
    return {
        str(UUID(str(student_id))): grades
        for student_id, grades in grades_by_student.items()
    }


def _generate_batch_report_cards(
    db: Session, tenant_id: str, *,
    classroom_id: str, term_id: str,
    director_comment: str = "", decision: str = "", show_guinea_header: bool = True,
) -> dict:
    """Build the combined multi-student bulletin HTML for a classroom.
    Extracted from generate_batch_report_cards (national-readiness audit,
    2026-09) so the exact same logic runs either synchronously (Redis
    down) or from the Arq worker (generate_report_cards_batch_job) — never
    two divergent copies. Raises HTTPException for the same 404 cases the
    endpoint always raised. Returns {html, count} — html is the raw
    (not yet base64-encoded) combined document."""
    _validate_batch_report_card_period(
        db, tenant_id=tenant_id, classroom_id=classroom_id, term_id=term_id,
    )

    # All active students in the class
    student_stmt = text("""
        SELECT DISTINCT e.student_id, s.first_name, s.last_name, s.registration_number,
               s.date_of_birth, s.gender
        FROM enrollments e
        JOIN students s ON s.id = e.student_id AND s.tenant_id = e.tenant_id
        JOIN classes c ON c.id = e.class_id AND c.tenant_id = e.tenant_id
        WHERE e.class_id  = :cid
          AND e.tenant_id = :tid
          AND e.academic_year_id = c.academic_year_id
          AND e.status    = 'ACTIVE'
        ORDER BY s.last_name
    """).bindparams(bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()))
    student_rows = db.execute(student_stmt, {"cid": classroom_id, "tid": tenant_id}).mappings().all()

    if not student_rows:
        raise HTTPException(status_code=404, detail="Aucun élève inscrit dans cette classe")

    # Tenant + class/term data (shared across all bulletins)
    t_stmt = text(
        "SELECT name, address, phone, email, settings FROM tenants WHERE id = :tid"
    ).bindparams(bindparam("tid", type_=GUID()))
    t_row = db.execute(t_stmt, {"tid": tenant_id}).mappings().first()

    cls_stmt = text("""
        SELECT c.name AS class_name, l.name AS level_name, l.id AS level_id, ay.name AS year_name
        FROM classes c
        LEFT JOIN levels l ON c.level_id = l.id
        LEFT JOIN academic_years ay ON c.academic_year_id = ay.id
        WHERE c.id = :cid AND c.tenant_id = :tid
    """).bindparams(bindparam("cid", type_=GUID()), bindparam("tid", type_=GUID()))
    cls_row = db.execute(cls_stmt, {"cid": classroom_id, "tid": tenant_id}).mappings().first()
    # Règles de notation du niveau de la classe — une fois pour tout le lot.
    class_rules = effective_rules(db, tenant_id, cls_row["level_id"] if cls_row else None)

    term_stmt = text("""
        SELECT name, start_date, end_date FROM terms
        WHERE id = :tid_term AND tenant_id = :tid
    """).bindparams(bindparam("tid_term", type_=GUID()), bindparam("tid", type_=GUID()))
    term_row = db.execute(term_stmt, {"tid_term": term_id, "tid": tenant_id}).mappings().first()

    settings: dict = {}
    if t_row and t_row.get("settings"):
        raw = t_row["settings"]
        settings = raw if isinstance(raw, dict) else {}

    # Batched once for the whole class instead of once per student
    # (dette technique — audit stratégique 2026-08-16): each of these
    # used to be a separate per-student query/loop iteration
    # (_fetch_grades_for_term, _fetch_absences, _compute_class_rank),
    # for a 500-élève établissement that's ~1500 redundant round
    # trips at end-of-term. Single-student callers elsewhere
    # (generate-report-card/v2/) are untouched — they still use the
    # original functions, no behavior change there.
    raw_grades_by_student = _fetch_grades_for_term_batch(db, classroom_id, term_id, tenant_id)
    # SQLite stores GUIDs as 32-character hex while PostgreSQL returns UUID
    # objects / dashed strings. Normalize both sides before computing ranks
    # AND before displaying subject grades: otherwise batch bulletins can
    # silently show no grades and an incorrect rank 0 on SQLite.
    grades_by_student = _normalize_batch_grade_keys(raw_grades_by_student)
    student_ids = [str(UUID(str(row["student_id"]))) for row in student_rows]
    # Rank from the same subject-weighted averages and term-filtered grades
    # printed on the report cards, not a second query with different maths.
    ranks_by_student = _rank_batch_from_bulletin_grades(
        student_ids, grades_by_student,
    )
    absences_by_student: dict = {}
    if term_row and term_row["start_date"] and term_row["end_date"]:
        absences_by_student = _fetch_absences_batch(
            db, classroom_id, term_row["start_date"], term_row["end_date"], tenant_id,
        )

    html_parts: list[str] = []

    for s in student_rows:
        sid = str(UUID(str(s["student_id"])))

        grades = grades_by_student.get(sid, [])
        general_avg = _compute_average(grades)

        absences = absences_by_student.get(sid, {"excused": 0, "absent": 0, "late": 0})

        rank, total = ranks_by_student.get(sid, (0, 0))

        dob = s.get("date_of_birth")
        dob_str = dob.strftime("%d/%m/%Y") if dob and hasattr(dob, "strftime") else (str(dob) if dob else "")

        bulletin_html = _build_bulletin_v2(
            rules=class_rules,
            school_name=t_row["name"] if t_row else "École",
            school_address=t_row.get("address") or "" if t_row else "",
            school_phone=t_row.get("phone") or "" if t_row else "",
            school_email=t_row.get("email") or "" if t_row else "",
            school_logo_url=settings.get("logoUrl", ""),
            student_name=f"{s.get('first_name', '')} {s.get('last_name', '')}".strip(),
            registration_number=s.get("registration_number") or "",
            date_of_birth=dob_str,
            gender=s.get("gender") or "",
            classroom=cls_row["class_name"] if cls_row else "",
            level=cls_row["level_name"] if cls_row else "",
            academic_year=cls_row["year_name"] if cls_row else "",
            term=term_row["name"] if term_row else "",
            grades=grades,
            general_average=general_avg,
            class_rank=rank,
            class_total=total,
            absences_excused=absences["excused"],
            absences_absent=absences["absent"],
            absences_late=absences["late"],
            director_comment=director_comment or "",
            decision=decision or "",
            show_guinea_header=show_guinea_header,
        )

        # Extract body content for merging (strip full HTML wrapper)
        b_start = bulletin_html.find("<body>") + len("<body>")
        b_end = bulletin_html.rfind("</body>")
        body_content = bulletin_html[b_start:b_end]
        html_parts.append(f'<div style="page-break-after:always;">{body_content}</div>')

    if not html_parts:
        raise HTTPException(status_code=404, detail="Aucun bulletin généré")

    # Build combined document (reuse CSS from first bulletin)
    first_full = _build_bulletin_v2(
        school_name=t_row["name"] if t_row else "École",
        show_guinea_header=show_guinea_header,
        student_name="", grades=[],
    )
    css_start = first_full.find("<style>")
    css_end = first_full.find("</style>") + len("</style>")
    shared_css = first_full[css_start:css_end]

    n = len(html_parts)
    combined = f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>Bulletins — {html_mod.escape(cls_row["class_name"] if cls_row else "")} — {html_mod.escape(term_row["name"] if term_row else "")} ({n} élèves)</title>
{shared_css}
</head>
<body>
{"".join(html_parts)}
<div class="print-bar no-print">
  <button class="print-btn" onclick="window.print()">🖨️ Imprimer tous les bulletins ({n} élèves)</button>
</div>
</body>
</html>"""

    encoded = base64.b64encode(combined.encode("utf-8")).decode("ascii")
    return {"html": encoded, "format": "html", "count": n}


@router.post("/generate-report-cards/batch/")
async def generate_batch_report_cards(
    request: Request,
    body: SmartBatchRequest,
    db: Session = Depends(get_db),
    # SECURITY (institutional-readiness audit, 2026-09): previously
    # get_current_user() only — generates every active student's grades/
    # rank/absences for an entire classroom in one call. Any authenticated
    # user (STUDENT, PARENT included) could dump a whole class's grades by
    # passing any classroom_id. grades:write (not grades:read) is
    # deliberate: STUDENT/PARENT only ever have grades:read, so this
    # naturally restricts batch generation to roles that can also edit
    # grades (TEACHER and above) without a separate role allowlist.
    current_user: dict = Depends(require_permission("grades:write")),
):
    """
    POST /school-life/generate-report-cards/batch/

    national-readiness audit, 2026-09: last remaining synchronous batch
    endpoint (P0-2) — moved off the request path the same way
    confirm_student_import was (docs/ASYNC_JOBS_GUIDE.md's "pattern
    polling"): enqueues generate_report_cards_batch_job and returns
    {"job_id": ...} immediately, falling back to running inline if Redis
    is unreachable. Poll GET /school-life/jobs/{job_id}/ for the result
    (same shape this endpoint always returned: {html, format, count}).
    """
    from app.workers.tasks import _job_finished, _job_started

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Tenant context required")

    # A full-class official bulletin contains grades from all subjects,
    # not only the subject(s) assigned to a teacher. Do not allow an
    # unprivileged TEACHER with generic grades:write to export the class.
    if is_scoped_teacher(current_user):
        raise HTTPException(status_code=403, detail="Génération groupée réservée à l'administration")

    # Périmètre par cycle (B2c-2), AVANT la mise en file : le worker ARQ n'a pas d'utilisateur
    # et ne filtre rien ; la classe doit être dans le périmètre, sinon 404 et aucune tâche créée.
    require_class_in_scope(db, tenant_id, current_user, body.classroom_id)

    job_id = _job_started(
        "generate_report_cards_batch", tenant_id,
        {"classroom_id": body.classroom_id, "term_id": body.term_id, "user_id": current_user.get("id")},
    )

    arq_job_id = await enqueue_job(
        "generate_report_cards_batch_job",
        job_id=job_id, tenant_id=tenant_id,
        classroom_id=body.classroom_id, term_id=body.term_id,
        director_comment=body.director_comment or "", decision=body.decision or "",
        show_guinea_header=body.show_guinea_header,
    )

    if arq_job_id is None:
        try:
            result = _generate_batch_report_cards(
                db, tenant_id,
                classroom_id=body.classroom_id, term_id=body.term_id,
                director_comment=body.director_comment or "", decision=body.decision or "",
                show_guinea_header=body.show_guinea_header,
            )
            _job_finished(job_id, success=True, result=result)
        except HTTPException as exc:
            _job_finished(job_id, success=False, error=exc.detail)
            raise
        except Exception as exc:
            logger.error("generate-report-cards/batch error: %s", exc, exc_info=True)
            _job_finished(job_id, success=False, error=str(exc))
            raise HTTPException(status_code=500, detail="Erreur lors de la génération groupée des bulletins")

    return {"job_id": job_id}


@router.get("/jobs/{job_id}/")
def get_school_life_job_status(
    job_id: str,
    request: Request,
    current_user: dict = Depends(require_permission("grades:write")),
    db: Session = Depends(get_db),
):
    """
    GET /school-life/jobs/{job_id}/
    Poll the status of a job started by generate-report-cards/batch/
    above. Scoped to the caller's own tenant — same isolation pattern as
    GET /import/jobs/{job_id}/ in imports.py (a separate endpoint since
    this router's jobs use a different permission scope: grades:write,
    not students:write)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if is_scoped_teacher(current_user):
        raise HTTPException(status_code=403, detail="Résultats groupés réservés à l'administration")
    # Never expose platform-scoped jobs (tenant_id NULL), unrelated jobs,
    # or another school's results via a known/guessed job identifier.
    job = db.query(Job).filter(
        Job.id == job_id,
        Job.tenant_id == tenant_id,
        Job.job_type == "generate_report_cards_batch",
    ).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job introuvable")
    if is_cycle_restricted(current_user):
        # Périmètre par cycle (B2c-2) : un compte restreint ne lit que les tâches qu'il a
        # lancées (``payload.user_id`` est posé côté serveur à la création) et dont la classe
        # est toujours dans son périmètre ; une tâche sans créateur enregistré lui est masquée.
        payload = job.payload if isinstance(job.payload, dict) else {}
        if str(payload.get("user_id")) != str(current_user.get("id")):
            raise HTTPException(status_code=404, detail="Job introuvable")
        require_classes_in_scope(db, tenant_id, current_user, [payload.get("classroom_id")],
                                 detail="Job introuvable")

    return {
        "id": str(job.id),
        "job_type": job.job_type,
        "status": job.status,
        "result": job.result,
        "error": job.error,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


# ─── Bulletin de notes (Report Card) — Legacy v1 ──────────────────────────────

# POST /school-life/generate-report-card/ et son générateur ont été supprimés le
# 2026-11-04 : la route fabriquait un bulletin d'apparence officielle uniquement
# à partir des données envoyées par le navigateur (établissement, élève, NOTES),
# sans base de données ni permission — tout utilisateur connecté pouvait produire
# un bulletin falsifié. Aucun écran ne l'appelait. Bulletins : /generate-report-
# card/v2/, /generate-report-card/pdf/, /generate-report-cards/batch/.
















# ─── Cartes QR des élèves (2026-11-04, BADGE-01) ──────────────────────────────
# Un seul identifiant scannable : `students.card_uid`, déjà lu par la borne
# (kiosk.py) et le scanner enseignant (GET /check-ins/badges/). La page admin
# « Badges » fabriquait son propre code, l'envoyait à des routes inexistantes
# (/school-life/badges/ en écriture) ou à /student-badges/, qui enregistre un
# badge de récompense et jette le code : aucune carte imprimée n'était
# reconnue au pointage. Décision du propriétaire : le code de la fiche élève.
#
# Le code est un identifiant d'accès (pointage) : réservé à `students:write`.
# Réémettre invalide l'ancienne carte (perte, vol).

import secrets as _secrets
from sqlalchemy.exc import IntegrityError as _IntegrityError

CARD_PREFIX = "SF-"
MAX_CARDS_PER_REQUEST = 500


class StudentCardIssueBody(BaseModel):
    student_ids: List[UUID]
    # False : n'attribue un code qu'aux élèves qui n'en ont pas.
    # True  : nouveau code pour chacun — l'ancienne carte cesse de fonctionner.
    reissue: bool = False


def _new_card_uid() -> str:
    return CARD_PREFIX + _secrets.token_hex(10).upper()   # 23 caractères, colonne String(64)


def _card_classes(db: Session, tenant_id: str, students) -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """Classe et niveau imprimés sur la carte, pour toute une liste d'élèves en UNE requête.

    Inscription ACTIVE la plus récente de chaque élève. Inscription, classe et niveau sont
    tous filtrés sur l'établissement courant : une classe (ou un niveau) d'un autre
    établissement n'est jamais renvoyée, même si une inscription y pointait.
    """
    from app.models.classroom import Classroom
    from app.models.enrollment import Enrollment
    from app.models.level import Level
    ids = [s.id for s in students]
    if not ids:
        return {}
    rows = (
        db.query(Enrollment.student_id, Classroom.name, Level.name)
        .join(Classroom, (Classroom.id == Enrollment.class_id) & (Classroom.tenant_id == tenant_id))
        .outerjoin(Level, (Level.id == Classroom.level_id) & (Level.tenant_id == tenant_id))
        .filter(Enrollment.tenant_id == tenant_id, Enrollment.status == "ACTIVE",
                Enrollment.student_id.in_(ids))
        .order_by(Enrollment.enrollment_date.desc().nullslast(), Enrollment.created_at.desc(),
                  Enrollment.id.desc())
        .all()
    )
    found: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for student_id, classroom_name, level_name in rows:
        found.setdefault(str(student_id), (classroom_name, level_name))   # 1re ligne = la plus récente
    return found


def _card_row(s: StudentModel, klass: Optional[Tuple[Optional[str], Optional[str]]] = None) -> dict:
    classroom_name, level_name = klass or (None, None)
    return {
        "student_id": str(s.id),
        "first_name": s.first_name,
        "last_name": s.last_name,
        "registration_number": s.registration_number,
        "photo_url": getattr(s, "photo_url", None),
        "card_uid": s.card_uid,
        "classroom_name": classroom_name,
        "level_name": level_name,
    }


def _card_rows(db: Session, tenant_id: str, students) -> List[dict]:
    students = list(students)
    classes = _card_classes(db, tenant_id, students)
    return [_card_row(s, classes.get(str(s.id))) for s in students]


@router.get("/student-cards/")
def list_student_cards(
    request: Request,
    classroom_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Élèves actifs de l'établissement (ou d'une classe) avec leur code de carte."""
    from app.models.enrollment import Enrollment
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    q = db.query(StudentModel).filter(StudentModel.tenant_id == tenant_id, StudentModel.status == StudentStatus.ACTIVE)
    if is_cycle_restricted(current_user):
        # Périmètre par cycle (B2c-2) : seuls les élèves du périmètre ; une classe demandée hors
        # périmètre répond 404, comme une classe inexistante.
        if classroom_id:
            require_class_in_scope(db, tenant_id, current_user, classroom_id)
        q = q.filter(student_scope_clause(
            StudentModel.id, scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id))
    if classroom_id:
        q = q.join(Enrollment, Enrollment.student_id == StudentModel.id).filter(
            Enrollment.tenant_id == tenant_id, Enrollment.class_id == str(classroom_id), Enrollment.status == "ACTIVE")
    return _card_rows(db, tenant_id, q.order_by(StudentModel.last_name, StudentModel.first_name).limit(2000))


@router.post("/student-cards/issue/")
def issue_student_cards(
    request: Request,
    body: StudentCardIssueBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Attribue (ou réémet) le code de carte d'un ou plusieurs élèves."""
    if not body.student_ids:
        raise HTTPException(status_code=400, detail="Aucun élève sélectionné")
    if len(body.student_ids) > MAX_CARDS_PER_REQUEST:
        raise HTTPException(status_code=400, detail=f"{MAX_CARDS_PER_REQUEST} élèves au plus par demande")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    wanted = {str(i) for i in body.student_ids}
    # Périmètre par cycle (B2c-2) : tous les élèves du lot, avant toute écriture (tout ou rien).
    require_students_in_scope(db, tenant_id, current_user, wanted,
                              detail="Élève introuvable dans cet établissement")
    students = db.query(StudentModel).filter(StudentModel.tenant_id == tenant_id,
                                             StudentModel.id.in_(list(wanted))).all()
    if len(students) != len(wanted):
        # Un identifiant d'un autre établissement (ou inexistant) : rien n'est modifié.
        raise HTTPException(status_code=404, detail="Élève introuvable dans cet établissement")

    from app.services import id_badges as badges
    changed = []
    for s in students:
        if s.card_uid and not body.reissue:
            continue
        # Historique (P15-L3) : l'ancienne carte éventuelle est close « remplacée ».
        badges.ensure_history_for_current_card(db, tenant_id, s, user_id=current_user.get("id"))
        badges.close_active(db, tenant_id, s.id, status="REPLACED", reason="réémission",
                            user_id=current_user.get("id"))
        s.card_uid = _new_card_uid()
        badges.open_badge(db, tenant_id, s, s.card_uid, user_id=current_user.get("id"))
        changed.append(str(s.id))
    try:
        db.flush()
    except _IntegrityError:
        # Collision de code (probabilité négligeable) : on n'écrit rien, le client réessaie.
        db.rollback()
        raise HTTPException(status_code=409, detail="Conflit de code de carte, veuillez réessayer")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="STUDENT_CARD_REISSUED" if body.reissue else "STUDENT_CARD_ISSUED",
              resource_type="STUDENT", resource_id=None,
              details={"count": len(changed), "student_ids": changed})
    db.commit()
    return {"changed": len(changed), "cards": _card_rows(db, tenant_id, students)}


@router.delete("/student-cards/{student_id}/")
def revoke_student_card(
    request: Request,
    student_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Retire le code de carte : la carte n'est plus reconnue au pointage."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_student_in_scope(db, tenant_id, current_user, student_id)  # périmètre par cycle (B2c-2)
    s = db.query(StudentModel).filter(StudentModel.tenant_id == tenant_id, StudentModel.id == str(student_id)).first()
    if not s:
        raise HTTPException(status_code=404, detail="Élève introuvable")
    had_card = s.card_uid is not None
    _end_student_card(db, tenant_id, s, status="REVOKED", reason=None, user_id=current_user.get("id"))
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="STUDENT_CARD_REVOKED",
              resource_type="STUDENT", resource_id=str(student_id), details={"had_card": had_card})
    db.commit()
    return _card_rows(db, tenant_id, [s])[0]


def _end_student_card(db: Session, tenant_id: str, s: StudentModel, *, status: str, reason: Optional[str],
                      user_id: Optional[str]) -> None:
    """Retire la carte active (révoquée ou perdue) : plus reconnue au pointage, ligne gardée en historique."""
    from app.services import id_badges as badges
    badges.ensure_history_for_current_card(db, tenant_id, s, user_id=user_id)
    badges.close_active(db, tenant_id, s.id, status=status, reason=reason, user_id=user_id)
    s.card_uid = None


class StudentCardLostBody(BaseModel):
    reason: Optional[str] = Field(None, max_length=200)
    # True : une nouvelle carte est émise aussitôt (cas courant au guichet).
    reissue: bool = True


@router.post("/student-cards/{student_id}/lost/")
def declare_student_card_lost(
    request: Request,
    student_id: UUID,
    body: StudentCardLostBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Déclare la carte perdue : elle cesse de fonctionner ; une nouvelle carte est émise si demandé."""
    from app.services import id_badges as badges
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_student_in_scope(db, tenant_id, current_user, student_id)  # périmètre par cycle (B2c-2)
    s = db.query(StudentModel).filter(StudentModel.tenant_id == tenant_id, StudentModel.id == str(student_id)).first()
    if not s:
        raise HTTPException(status_code=404, detail="Élève introuvable")
    if not s.card_uid:
        raise HTTPException(status_code=409, detail="Cet élève n'a pas de carte active")
    _end_student_card(db, tenant_id, s, status="LOST", reason=body.reason, user_id=current_user.get("id"))
    if body.reissue:
        db.flush()   # libère l'unicité de students.card_uid avant le nouveau code
        s.card_uid = _new_card_uid()
        badges.open_badge(db, tenant_id, s, s.card_uid, user_id=current_user.get("id"))
    try:
        db.flush()
    except _IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Conflit de code de carte, veuillez réessayer")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="STUDENT_CARD_LOST",
              resource_type="STUDENT", resource_id=str(student_id), details={"reissued": body.reissue})
    db.commit()
    return _card_rows(db, tenant_id, [s])[0]


@router.get("/student-cards/history/")
def list_student_card_history(
    request: Request,
    student_id: Optional[UUID] = None,
    status: Optional[str] = Query(None, pattern="^(ACTIVE|LOST|REVOKED|REPLACED|EXPIRED)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Historique des cartes émises (perdues, révoquées, remplacées…), le plus récent d'abord."""
    from app.models.id_badge import IdBadge
    from app.services import id_badges as badges
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    q = db.query(IdBadge, StudentModel).join(
        StudentModel, (StudentModel.id == IdBadge.student_id) & (StudentModel.tenant_id == tenant_id)
    ).filter(IdBadge.tenant_id == tenant_id)
    if student_id:
        require_student_in_scope(db, tenant_id, current_user, student_id)
        # Élève d'un autre établissement (ou inexistant) : 404, comme les autres routes de cartes.
        if db.query(StudentModel.id).filter(StudentModel.tenant_id == tenant_id,
                                            StudentModel.id == str(student_id)).first() is None:
            raise HTTPException(status_code=404, detail="Élève introuvable")
        q = q.filter(IdBadge.student_id == str(student_id))
    elif is_cycle_restricted(current_user):
        q = q.filter(student_scope_clause(
            IdBadge.student_id, scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id))
    if status:
        q = q.filter(IdBadge.status == status)
    rows = q.order_by(IdBadge.created_at.desc(), IdBadge.id.desc()).offset(skip).limit(limit).all()
    return [
        {**badges.badge_row(b), "first_name": st.first_name, "last_name": st.last_name,
         "registration_number": st.registration_number}
        for b, st in rows
    ]
