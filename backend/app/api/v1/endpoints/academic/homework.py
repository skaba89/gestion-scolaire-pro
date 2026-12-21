"""Homework endpoints"""
import logging
from typing import Optional, List, Any
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy import text
from uuid import UUID
from datetime import datetime, date

from app.core.cycle_scope import (
    class_scope_sql, is_student_scope_restricted, require_classes_in_scope, require_homework_in_scope,
    require_student_in_scope, require_submission_in_scope, scoped_class_ids, student_scope_sql,
)
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.teacher_scope import require_teacher_submission_class
from app.core.tenant_resolution import resolve_current_tenant_id
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)
router = APIRouter()


# ─── Schemas ────────────────────────────────────────────────────────────────

class HomeworkCreate(BaseModel):
    title: str
    description: Optional[str] = None
    class_id: Optional[str] = None
    subject_id: Optional[str] = None
    due_date: Optional[str] = None
    is_published: bool = True
    content: Optional[str] = None


class HomeworkUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    class_id: Optional[str] = None
    subject_id: Optional[str] = None
    due_date: Optional[str] = None
    is_published: Optional[bool] = None
    content: Optional[str] = None


class SubmissionCreate(BaseModel):
    homework_id: str
    student_id: str
    content: Optional[str] = None


class GradeSubmission(BaseModel):
    grade: Optional[float] = None
    feedback: Optional[str] = None


class SubmissionContentUpdate(BaseModel):
    content: str = Field(min_length=1)


def _validate_submission_targets(db: Session, *, tenant_id: str, homework_id: str, student_id: str,
                                 lock_student: bool = False) -> None:
    # Ces deux colonnes de homework_submissions n'ont pas de FK SQL.
    from app.models.student import Student
    try:
        UUID(homework_id)
        UUID(student_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Identifiant de devoir ou d'élève invalide")
    homework = db.execute(text(
        "SELECT id FROM homework WHERE id = :hid AND tenant_id = :tid"
    ), {"hid": homework_id, "tid": tenant_id}).first()
    query = db.query(Student.id).filter(Student.id == student_id, Student.tenant_id == tenant_id)
    # Le verrou reste détenu jusqu'au commit : deux créations pour le même
    # élève voient les remises déjà validées avant de décider d'insérer.
    student = (query.with_for_update() if lock_student else query).first()
    if not homework or not student:
        raise HTTPException(status_code=404, detail="Devoir ou élève introuvable dans cet établissement")


def _validate_homework_fks(db: Session, *, tenant_id: str, class_id: Optional[str], subject_id: Optional[str]) -> None:
    """FK injection guard (institutional-readiness audit, 2026-09):
    class_id/subject_id were inserted/updated as-is from the client with
    no check they belong to the caller's tenant — a TEACHER could attach a
    homework to another establishment's class or subject."""
    if class_id:
        exists = db.execute(text(
            "SELECT 1 FROM classes WHERE id = :id AND tenant_id = :tid"
        ), {"id": class_id, "tid": tenant_id}).first()
        if not exists:
            raise HTTPException(status_code=404, detail="Classe introuvable dans cet établissement")
    if subject_id:
        exists = db.execute(text(
            "SELECT 1 FROM subjects WHERE id = :id AND tenant_id = :tid"
        ), {"id": subject_id, "tid": tenant_id}).first()
        if not exists:
            raise HTTPException(status_code=404, detail="Matière introuvable dans cet établissement")


# ─── GET /homework ──────────────────────────────────────────────────────────

@router.get("/")
def list_homework(
    request: Request,
    class_id: Optional[str] = None,
    subject_id: Optional[str] = None,
    search: Optional[str] = None,
    due_date_from: Optional[str] = None,
    due_date_to: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """List homework with optional filters."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "pages": 1}

    # SECURITY: WHERE clause fragments are developer-controlled string literals.
    # All user-supplied values are passed as bound parameters (safe from SQL injection).
    ALLOWED_HOMEWORK_FILTER_COLUMNS = {"class_id", "subject_id", "due_date_from", "due_date_to", "search"}
    where = ["h.tenant_id = :tenant_id"]
    params: dict = {"tenant_id": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}

    if class_id:
        where.append("h.classroom_id = :class_id")
        params["class_id"] = class_id
    if subject_id:
        where.append("h.subject_id = :subject_id")
        params["subject_id"] = subject_id
    if search:
        where.append("h.title ILIKE :search")
        params["search"] = f"%{search}%"
    if due_date_from:
        where.append("h.due_date >= :due_date_from")
        params["due_date_from"] = due_date_from
    if due_date_to:
        where.append("h.due_date <= :due_date_to")
        params["due_date_to"] = due_date_to

    scope_binds = []
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : seuls les devoirs des classes du compte (un devoir sans
        # classe n'y est jamais) ; filtre avant comptage et pagination (totaux exacts).
        scope_sql, scope_binds = class_scope_sql(
            "h.classroom_id", scoped_class_ids(db, tenant_id, current_user), tag="hw",
        )
        where.append(scope_sql)

    where_sql = " AND ".join(where)

    items_sql = text(f"""
        SELECT h.*, h.classroom_id AS class_id, (h.status = 'PUBLISHED') AS is_published,
               s.name as subject_name, p.first_name as teacher_first, p.last_name as teacher_last
        FROM homework h
        LEFT JOIN subjects s ON h.subject_id = s.id
        LEFT JOIN users p ON h.teacher_id = p.id
        WHERE {where_sql}
        ORDER BY h.due_date ASC NULLS LAST, h.created_at DESC, h.id DESC
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds)
    rows = db.execute(items_sql, params).mappings().all()

    count_sql = text(f"SELECT COUNT(*) FROM homework h WHERE {where_sql}").bindparams(*scope_binds)
    total = db.execute(count_sql, {k: v for k, v in params.items() if k not in ("limit", "offset")}).scalar() or 0

    items = []
    for r in rows:
        item = dict(r)
        if isinstance(item.get("due_date"), datetime):
            item["due_date"] = item["due_date"].isoformat()
        if isinstance(item.get("created_at"), datetime):
            item["created_at"] = item["created_at"].isoformat()
        items.append(item)

    import math
    return {
        "items": items,
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(total / page_size) if total > 0 else 1,
    }


# ─── GET /homework/{homework_id} ────────────────────────────────────────────

@router.get("/{homework_id}/")
def get_homework(
    request: Request,
    homework_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """Get a single homework with its submissions."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_homework_in_scope(db, tenant_id, current_user, homework_id)
    row = db.execute(text("""
        SELECT h.*, h.classroom_id AS class_id, (h.status = 'PUBLISHED') AS is_published,
               s.name as subject_name, p.first_name as teacher_first, p.last_name as teacher_last
        FROM homework h
        LEFT JOIN subjects s ON h.subject_id = s.id
        LEFT JOIN users p ON h.teacher_id = p.id
        WHERE h.id = :id AND h.tenant_id = :tenant_id
    """), {"id": homework_id, "tenant_id": tenant_id}).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Homework not found")

    result = dict(row)
    if isinstance(result.get("due_date"), datetime):
        result["due_date"] = result["due_date"].isoformat()
    if isinstance(result.get("created_at"), datetime):
        result["created_at"] = result["created_at"].isoformat()

    # SECURITY FIX (institutional-readiness audit, 2026-09): this endpoint
    # returned EVERY student's submission (content, grade, feedback) for
    # this homework regardless of caller — homework:read is held by
    # STUDENT/PARENT, so any student or parent who knew/guessed a
    # homework_id could read every classmate's answers and grades. Scope
    # to the caller's own (or, for PARENT, their child's) submission,
    # reusing the same ownership pattern as _can_submit_for_student below.
    from app.core.security import user_has_permission
    submission_filter = ""
    submission_params = {"homework_id": homework_id, "tenant_id": tenant_id}
    if not user_has_permission(current_user, "homework:write"):
        from app.models.student import Student
        from app.models.parent_student import ParentStudent
        roles = set(current_user.get("roles", []))
        user_id = current_user.get("id")
        allowed_ids = set()
        if "STUDENT" in roles:
            student = db.query(Student).filter(
                Student.tenant_id == tenant_id, Student.user_id == user_id,
            ).first()
            if student:
                allowed_ids.add(str(student.id))
        if "PARENT" in roles:
            rows = db.query(ParentStudent).filter(
                ParentStudent.tenant_id == tenant_id, ParentStudent.parent_id == user_id,
            ).all()
            allowed_ids.update(str(r.student_id) for r in rows)
        if not allowed_ids:
            result["submissions"] = []
            return result
        submission_filter = " AND student_id = ANY(:allowed_ids)"
        submission_params["allowed_ids"] = list(allowed_ids)

    scope_binds = []
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : les rendus des seuls élèves du périmètre.
        scope_sql, scope_binds = student_scope_sql(
            "homework_submissions.student_id", scoped_class_ids(db, tenant_id, current_user),
            tenant_id=tenant_id, tag="sub",
        )
        submission_filter += f" AND {scope_sql}"

    # Fetch submissions
    submissions = db.execute(text(f"""
        SELECT * FROM homework_submissions
        WHERE homework_id = :homework_id AND tenant_id = :tenant_id{submission_filter}
        ORDER BY submitted_at DESC
    """).bindparams(*scope_binds), submission_params).mappings().all()

    result["submissions"] = []
    for sub in submissions:
        s = dict(sub)
        if isinstance(s.get("submitted_at"), datetime):
            s["submitted_at"] = s["submitted_at"].isoformat()
        if isinstance(s.get("graded_at"), datetime):
            s["graded_at"] = s["graded_at"].isoformat()
        result["submissions"].append(s)

    return result


# ─── GET /homework/submissions/{student_id} ─────────────────────────────────

@router.get("/submissions/{student_id}/")
def get_student_submissions(
    request: Request,
    student_id: str,
    homework_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """Get homework submissions for a student.

    SECURITY FIX (institutional-readiness audit, 2026-09): homework:read is
    granted to STUDENT/PARENT, but this endpoint took student_id straight
    from the URL with no ownership check — any authenticated student could
    read another student's submission content, grades and feedback by
    swapping the id. Reuses _can_submit_for_student's same self/parent/
    homework:write rule (that helper checks who may act ON BEHALF OF a
    student, which is exactly who may also read that student's records)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_student_in_scope(db, tenant_id, current_user, student_id)
    if not _can_submit_for_student(db, current_user=current_user, student_id=student_id, tenant_id=tenant_id):
        raise HTTPException(status_code=403, detail="Vous n'avez pas accès aux soumissions de cet élève")
    where = ["hs.tenant_id = :tenant_id", "hs.student_id = :student_id"]
    params: dict = {"tenant_id": tenant_id, "student_id": student_id}

    if homework_id:
        where.append("hs.homework_id = :homework_id")
        params["homework_id"] = homework_id

    where_sql = " AND ".join(where)
    rows = db.execute(text(f"""
        SELECT hs.* FROM homework_submissions hs
        WHERE {where_sql}
        ORDER BY hs.submitted_at DESC
    """), params).mappings().all()

    items = []
    for r in rows:
        s = dict(r)
        if isinstance(s.get("submitted_at"), datetime):
            s["submitted_at"] = s["submitted_at"].isoformat()
        if isinstance(s.get("graded_at"), datetime):
            s["graded_at"] = s["graded_at"].isoformat()
        items.append(s)

    return items


# ─── POST /homework ─────────────────────────────────────────────────────────

@router.post("/", status_code=status.HTTP_201_CREATED)
def create_homework(
    request: Request,
    body: HomeworkCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Create new homework."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    # Périmètre (cycles ou classes de l'enseignant) : la classe est obligatoire et doit y être.
    if is_student_scope_restricted(current_user):
        require_classes_in_scope(db, tenant_id, current_user, [body.class_id])
    _validate_homework_fks(db, tenant_id=tenant_id, class_id=body.class_id, subject_id=body.subject_id)

    try:
        result = db.execute(text("""
            INSERT INTO homework (tenant_id, title, description, classroom_id, subject_id,
                                  due_date, status, teacher_id, created_at, updated_at)
            VALUES (:tenant_id, :title, :description, :class_id, :subject_id,
                    :due_date, :status, :teacher_id, NOW(), NOW())
            RETURNING id
        """), {
            "tenant_id": tenant_id,
            "title": body.title,
            "description": body.description,
            "class_id": body.class_id,
            "subject_id": body.subject_id,
            "due_date": body.due_date,
            "status": "PUBLISHED" if body.is_published else "DRAFT",
            "teacher_id": user_id,
        }).scalar()

        log_audit(
            db, user_id=user_id, tenant_id=tenant_id,
            action="CREATE", resource_type="HOMEWORK", resource_id=str(result),
            details={"title": body.title, "class_id": body.class_id}
        )
        db.commit()
        return {"id": str(result), "message": "Homework created"}
    except Exception as e:
        db.rollback()
        logger.error("create_homework failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


# ─── PUT /homework/{homework_id} ────────────────────────────────────────────

@router.put("/{homework_id}/")
def update_homework(
    request: Request,
    homework_id: str,
    body: HomeworkUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Update homework."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    # Périmètre par cycle (B2c-1) : le devoir actuel ET la classe de destination (y compris un
    # retrait de classe, qui sortirait le devoir du périmètre).
    require_homework_in_scope(db, tenant_id, current_user, homework_id)
    if "class_id" in body.model_fields_set and is_student_scope_restricted(current_user):
        require_classes_in_scope(db, tenant_id, current_user, [body.class_id])

    # SECURITY: Whitelist allowed column names in dynamic UPDATE to prevent SQL injection.
    # Keys come from Pydantic model but we enforce a whitelist as defense in depth.
    # Le contrat API garde class_id/is_published (frontend) ; on les mappe vers
    # les colonnes réelles classroom_id/status avant l'UPDATE.
    ALLOWED_HOMEWORK_COLUMNS = {"title", "description", "class_id", "subject_id", "due_date", "is_published"}
    updates = body.model_dump(exclude_unset=True)
    updates = {k: v for k, v in updates.items() if k in ALLOWED_HOMEWORK_COLUMNS}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    if "class_id" in updates:
        updates["classroom_id"] = updates.pop("class_id")
    if "is_published" in updates:
        updates["status"] = "PUBLISHED" if updates.pop("is_published") else "DRAFT"

    _validate_homework_fks(
        db, tenant_id=tenant_id,
        class_id=updates.get("classroom_id"), subject_id=updates.get("subject_id"),
    )

    set_clause = ", ".join([f"{k} = :{k}" for k in updates])
    updates["id"] = homework_id
    updates["tenant_id"] = tenant_id

    result = db.execute(text(f"""
        UPDATE homework SET {set_clause}, updated_at = NOW()
        WHERE id = :id AND tenant_id = :tenant_id
    """), updates)

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Homework not found")

    log_audit(
        db, user_id=user_id, tenant_id=tenant_id,
        action="UPDATE", resource_type="HOMEWORK", resource_id=homework_id,
        details=updates
    )
    db.commit()
    return {"message": "Homework updated"}


# ─── DELETE /homework/{homework_id} ─────────────────────────────────────────

@router.delete("/{homework_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_homework(
    request: Request,
    homework_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Delete homework."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    require_homework_in_scope(db, tenant_id, current_user, homework_id)

    result = db.execute(text("""
        DELETE FROM homework WHERE id = :id AND tenant_id = :tenant_id
    """), {"id": homework_id, "tenant_id": tenant_id})

    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Homework not found")

    log_audit(
        db, user_id=user_id, tenant_id=tenant_id,
        action="DELETE", resource_type="HOMEWORK", resource_id=homework_id,
    )
    db.commit()


# ─── POST /homework/{homework_id}/submit ────────────────────────────────────

def _can_submit_for_student(db: Session, *, current_user: dict, student_id: str, tenant_id: str) -> bool:
    """Whether current_user may submit homework as/for the given student."""
    from app.core.security import user_has_permission
    from app.models.student import Student
    from app.models.parent_student import ParentStudent

    if user_has_permission(current_user, "homework:write"):
        return True

    student = db.query(Student).filter(
        Student.id == student_id, Student.tenant_id == tenant_id,
    ).first()
    if not student:
        return False
    user_id = current_user.get("id")
    if student.user_id and str(student.user_id) == str(user_id):
        return True
    return db.query(ParentStudent).filter(
        ParentStudent.tenant_id == tenant_id,
        ParentStudent.parent_id == user_id,
        ParentStudent.student_id == student.id,
    ).first() is not None


@router.post("/{homework_id}/submit/", status_code=status.HTTP_201_CREATED)
def submit_homework(
    request: Request,
    homework_id: str,
    body: SubmissionCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Submit homework (student).

    SECURITY FIX (institutional-readiness audit, 2026-09): body.student_id
    was taken directly from the client with no ownership check at all —
    any authenticated user (including another STUDENT, or a TEACHER/STAFF
    account) could POST a submission for an arbitrary student_id in the
    tenant, forging someone else's homework submission. Now restricted to
    the student themselves, a linked parent submitting for their own
    child, or a homework:write holder (TEACHER) submitting on a student's
    behalf — same "a submission always belongs to who it claims to belong
    to" rule already applied to create_job_application() in alumni.py.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2c-1) : le devoir (par sa classe) ET l'élève, avant toute écriture.
    require_homework_in_scope(db, tenant_id, current_user, homework_id)
    require_student_in_scope(db, tenant_id, current_user, body.student_id)
    if not _can_submit_for_student(db, current_user=current_user, student_id=body.student_id, tenant_id=tenant_id):
        raise HTTPException(status_code=403, detail="Vous ne pouvez pas soumettre un devoir pour cet élève")
    _validate_submission_targets(db, tenant_id=tenant_id, homework_id=homework_id,
                                 student_id=body.student_id, lock_student=True)
    if body.homework_id != homework_id:
        raise HTTPException(status_code=422, detail="Le devoir du corps doit correspondre à celui de l'URL")
    existing = db.execute(text("""
        SELECT id FROM homework_submissions
        WHERE tenant_id = :tid AND homework_id = :hid AND student_id = :sid
        LIMIT 1
    """), {"tid": tenant_id, "hid": homework_id, "sid": body.student_id}).first()
    if existing:
        db.rollback()
        raise HTTPException(status_code=409, detail="Une remise existe déjà pour ce devoir ; modifiez-la si elle n'est pas notée")
    try:
        result = db.execute(text("""
            INSERT INTO homework_submissions (tenant_id, homework_id, student_id, content, submitted_at)
            VALUES (:tenant_id, :homework_id, :student_id, :content, CURRENT_TIMESTAMP)
            RETURNING id
        """), {
            "tenant_id": tenant_id,
            "homework_id": homework_id,
            "student_id": body.student_id,
            "content": body.content,
        }).scalar()

        db.commit()
        return {"id": str(result), "message": "Homework submitted"}
    except Exception as e:
        db.rollback()
        logger.error("submit_homework failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Operation failed. Please try again.")


@router.put("/{homework_id}/submissions/{submission_id}/")
def update_student_submission_content(
    request: Request,
    homework_id: UUID,
    submission_id: UUID,
    body: SubmissionContentUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """Modifie uniquement le contenu d'une remise autorisée et non notée."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2c-1) : le devoir, puis l'élève de la remise (404, aucun effet).
    require_homework_in_scope(db, tenant_id, current_user, homework_id)
    require_submission_in_scope(db, tenant_id, current_user, submission_id)
    params = {"hid": str(homework_id), "id": str(submission_id), "tid": tenant_id}
    try:
        submission = db.execute(text("""
            SELECT student_id FROM homework_submissions
            WHERE id = :id AND homework_id = :hid AND tenant_id = :tid
        """), params).mappings().first()
        if not submission:
            raise HTTPException(status_code=404, detail="Remise introuvable")
        student_id = str(submission["student_id"])
        _validate_submission_targets(db, tenant_id=tenant_id, homework_id=str(homework_id), student_id=student_id)
        if not _can_submit_for_student(db, current_user=current_user, student_id=student_id, tenant_id=tenant_id):
            raise HTTPException(status_code=403, detail="Vous ne pouvez pas modifier la remise de cet élève")
        # Le prédicat est revérifié dans l'écriture : une note ajoutée après
        # la lecture interdit également la modification (y compris 0/20).
        result = db.execute(text("""
            UPDATE homework_submissions SET content = :content, submitted_at = CURRENT_TIMESTAMP
            WHERE id = :id AND homework_id = :hid AND tenant_id = :tid
              AND grade IS NULL AND graded_at IS NULL AND graded_by IS NULL
            RETURNING id
        """), {**params, "content": body.content}).scalar()
        if result is None:
            raise HTTPException(status_code=409, detail="Cette remise a déjà été notée ou n'est plus modifiable")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="UPDATE", resource_type="HOMEWORK_SUBMISSION", resource_id=str(submission_id))
        db.commit()
        return {"id": str(result), "message": "Remise modifiée"}
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Student submission content update failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Impossible d'enregistrer la remise pour le moment")


# ─── POST /homework/submissions/{submission_id}/grade ───────────────────────

@router.post("/submissions/{submission_id}/grade/")
def grade_submission(
    request: Request,
    submission_id: str,
    body: GradeSubmission,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Grade a homework submission."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    require_submission_in_scope(db, tenant_id, current_user, submission_id)
    require_teacher_submission_class(db, tenant_id, current_user, submission_id)

    result = db.execute(text("""
        UPDATE homework_submissions
        SET grade = :grade, feedback = :feedback, graded_at = NOW(), graded_by = :graded_by
        WHERE id = :id AND tenant_id = :tenant_id
        RETURNING id
    """), {
        "id": submission_id,
        "tenant_id": tenant_id,
        "grade": body.grade,
        "feedback": body.feedback,
        "graded_by": user_id,
    })

    if not result.scalar():
        raise HTTPException(status_code=404, detail="Submission not found")

    log_audit(
        db, user_id=user_id, tenant_id=tenant_id,
        action="GRADE", resource_type="HOMEWORK_SUBMISSION", resource_id=submission_id,
        details={"grade": body.grade}
    )
    db.commit()
    return {"message": "Submission graded"}
