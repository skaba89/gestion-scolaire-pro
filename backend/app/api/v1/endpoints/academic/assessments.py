import logging
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Optional
from pydantic import BaseModel
from uuid import UUID

from app.core.cycle_scope import (
    class_scope_sql, is_student_scope_restricted, require_assessment_in_scope, require_classes_in_scope,
    scoped_class_ids,
)
from app.core.database import get_db
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.teacher_scope import teacher_teaches_class
from app.core.tenant_resolution import resolve_current_tenant_id

router = APIRouter()
logger = logging.getLogger(__name__)


def _validate_assessment_fks(db: Session, *, tenant_id: str, subject_id: Optional[str],
                              term_id: Optional[str], class_id: Optional[str],
                              exam_session_id: Optional[str] = None) -> None:
    """DATA-INTEGRITY FIX (institutional-readiness audit, 2026-09):
    create_assessment/update_assessment inserted/updated subject_id/
    term_id/class_id verbatim with no check they belong to the caller's
    tenant — a staff account could attach an assessment to another
    tenant's subject/term/class, corrupting joins used by grades/report
    cards/transcripts. Same class of bug already fixed for department
    exam FKs (operational/departments.py)."""
    subject_semester_id = None
    if subject_id:
        row = db.execute(text("SELECT id, semester_id FROM subjects WHERE id = :id AND tenant_id = :tid"),
                          {"id": subject_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Matière introuvable dans cet établissement")
        subject_semester_id = str(row.semester_id) if row.semester_id else None
    if term_id:
        row = db.execute(text("SELECT id FROM terms WHERE id = :id AND tenant_id = :tid"),
                          {"id": term_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Période introuvable dans cet établissement")
    if class_id:
        row = db.execute(text("SELECT id FROM classes WHERE id = :id AND tenant_id = :tid"),
                          {"id": class_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Classe introuvable dans cet établissement")
    if exam_session_id:
        lock = " FOR SHARE" if db.get_bind().dialect.name == "postgresql" else ""
        row = db.execute(text(
            "SELECT semester_id, status FROM exam_sessions WHERE id = :id AND tenant_id = :tid" + lock
        ), {"id": exam_session_id, "tid": tenant_id}).first()
        if not row:
            raise HTTPException(status_code=404, detail="Session d'examen introuvable dans cet établissement")
        if row.status == "CLOSED":
            raise HTTPException(status_code=409, detail="Une session clôturée ne peut plus recevoir d'évaluation")
        if not subject_semester_id:
            raise HTTPException(status_code=422, detail="La matière doit être rattachée à un semestre LMD")
        if str(row.semester_id) != subject_semester_id:
            raise HTTPException(status_code=422, detail="La matière et la session doivent appartenir au même semestre")


def _require_assessment_write(db: Session, *, tenant_id: str, user: dict,
                              targets: List[tuple]) -> None:
    """Écriture d'évaluation : settings:write (administration), ou un
    enseignant (grades:write) affecté à la classe — et à la matière — de
    CHAQUE couple (class_id, subject_id) touché.

    2026-10-12 : seul settings:write passait ; l'écran enseignant
    « Nouvelle évaluation » répondait donc toujours 403. Trouvé par les
    parcours E2E (tests/e2e/journeys)."""
    if user_has_permission(user, "settings:write"):
        return
    is_teacher = "TEACHER" in (user.get("roles") or []) and user_has_permission(user, "grades:write")
    if is_teacher and all(
        teacher_teaches_class(db, tenant_id=tenant_id, user_id=user.get("id"),
                              class_id=class_id, subject_id=subject_id)
        for class_id, subject_id in targets
    ):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=("Un enseignant ne peut gérer que les évaluations de ses classes et matières."
                if is_teacher else "Permission refusée: settings:write"),
    )


def _existing_assessment(db: Session, *, tenant_id: str, assessment_id: UUID):
    row = db.execute(text(
        """SELECT a.class_id, a.subject_id, a.exam_session_id, es.status AS exam_session_status
           FROM assessments a
           LEFT JOIN exam_sessions es
             ON es.id = a.exam_session_id AND es.tenant_id = a.tenant_id
           WHERE a.id = :id AND a.tenant_id = :tid"""
    ), {"id": str(assessment_id), "tid": tenant_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return row


class AssessmentCreate(BaseModel):
    subject_id: str
    term_id: Optional[str] = None
    name: str
    type: str  # Maps to assessment_type in DB
    date: str
    max_score: float
    weight: Optional[float] = None
    description: Optional[str] = None
    class_id: Optional[str] = None
    exam_session_id: Optional[str] = None


class AssessmentUpdate(BaseModel):
    subject_id: Optional[str] = None
    term_id: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    date: Optional[str] = None
    max_score: Optional[float] = None
    weight: Optional[float] = None
    description: Optional[str] = None
    class_id: Optional[str] = None
    exam_session_id: Optional[str] = None


@router.get("/")
def get_assessments(
    request: Request,
    classId: Optional[str] = None,
    subjectId: Optional[str] = None,
    termId: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    """List assessments with optional filters by subject or term."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"items": []}

    query_str = """
        SELECT a.id, a.tenant_id, a.subject_id, a.term_id, a.academic_year_id, a.class_id, a.exam_session_id,
               a.name, a.assessment_type, a.date, a.max_score, a.weight, a.description,
               a.created_at, a.updated_at,
               s.name as subject_name, s.code as subject_code,
               t.name as term_name
        FROM assessments a
        LEFT JOIN subjects s ON a.subject_id = s.id
        LEFT JOIN terms t ON a.term_id = t.id
        WHERE a.tenant_id = :tenant_id
    """
    params = {"tenant_id": tenant_id}
    scope_binds = []
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : seules les évaluations des classes du compte ;
        # une évaluation sans classe n'est visible que des comptes non restreints.
        scope_sql, scope_binds = class_scope_sql(
            "a.class_id", scoped_class_ids(db, tenant_id, current_user), tag="asm",
        )
        query_str += f" AND {scope_sql}"

    if subjectId:
        query_str += " AND a.subject_id = :subject_id"
        params["subject_id"] = subjectId

    if termId:
        query_str += " AND a.term_id = :term_id"
        params["term_id"] = termId

    if classId:
        query_str += " AND a.class_id = :class_id"
        params["class_id"] = classId

    query_str += " ORDER BY a.date DESC"

    try:
        results = db.execute(text(query_str).bindparams(*scope_binds), params).mappings().all()
    except Exception:
        logger.exception("Error fetching assessments")
        raise HTTPException(status_code=500, detail="Unable to load assessments")

    formatted_results = []
    for r in results:
        formatted_results.append({
            "id": str(r["id"]),
            "tenant_id": str(r["tenant_id"]) if r["tenant_id"] else None,
            "subject_id": str(r["subject_id"]) if r["subject_id"] else None,
            "term_id": str(r["term_id"]) if r["term_id"] else None,
            "academic_year_id": str(r["academic_year_id"]) if r.get("academic_year_id") else None,
            # Le filtre de classe de la saisie des notes (TeacherGradeFilters)
            # porte sur class_id : absent de la réponse, aucune évaluation ne
            # s'affichait jamais côté enseignant.
            "class_id": str(r["class_id"]) if r.get("class_id") else None,
            "exam_session_id": str(r["exam_session_id"]) if r.get("exam_session_id") else None,
            "name": r["name"],
            "type": r.get("assessment_type"),
            "date": r["date"].isoformat() if r.get("date") and hasattr(r.get("date"), 'isoformat') else str(r.get("date")) if r.get("date") else None,
            "max_score": float(r["max_score"]) if r.get("max_score") else None,
            # Le coefficient doit remonter dans la liste : sans lui, la colonne
            # COEFFICIENT restait vide alors que la valeur est bien en base.
            "weight": float(r["weight"]) if r.get("weight") is not None else None,
            "description": r.get("description"),
            "subjects": {"name": r.get("subject_name"), "code": r.get("subject_code")},
            "terms": {"name": r.get("term_name")},
        })
    return {"items": formatted_results}


@router.get("/{id}/")
def get_assessment_detail(
    request: Request,
    id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    """Read one assessment within the current establishment.

    Match the list endpoint's authorization and response field names.
    Unknown identifiers and identifiers from another tenant both return 404.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    require_assessment_in_scope(db, tenant_id, current_user, id)
    row = db.execute(text("""
        SELECT a.id, a.tenant_id, a.subject_id, a.term_id, a.academic_year_id,
               a.class_id, a.exam_session_id, a.name, a.assessment_type, a.date, a.max_score,
               a.weight, a.description, a.created_at, a.updated_at,
               s.name AS subject_name, s.code AS subject_code,
               t.name AS term_name
        FROM assessments a
        LEFT JOIN subjects s ON a.subject_id = s.id AND s.tenant_id = a.tenant_id
        LEFT JOIN terms t ON a.term_id = t.id AND t.tenant_id = a.tenant_id
        WHERE a.id = :id AND a.tenant_id = :tenant_id
    """), {"id": str(id), "tenant_id": tenant_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Assessment not found")
    return {
        "id": str(row["id"]),
        "tenant_id": str(row["tenant_id"]),
        "subject_id": str(row["subject_id"]) if row["subject_id"] else None,
        "term_id": str(row["term_id"]) if row["term_id"] else None,
        "academic_year_id": str(row["academic_year_id"]) if row["academic_year_id"] else None,
        "class_id": str(row["class_id"]) if row["class_id"] else None,
        "exam_session_id": str(row["exam_session_id"]) if row["exam_session_id"] else None,
        "name": row["name"],
        "type": row["assessment_type"],
        "date": row["date"].isoformat() if hasattr(row["date"], "isoformat") else str(row["date"]) if row["date"] else None,
        "max_score": float(row["max_score"]) if row["max_score"] is not None else None,
        "weight": float(row["weight"]) if row["weight"] is not None else None,
        "description": row["description"],
        "subjects": {"name": row["subject_name"], "code": row["subject_code"]},
        "terms": {"name": row["term_name"]},
    }


@router.post("/")
def create_assessment(
    request: Request,
    assessment: AssessmentCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Create a new assessment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    _require_assessment_write(db, tenant_id=tenant_id, user=current_user,
                              targets=[(assessment.class_id, assessment.subject_id)])
    # Périmètre par cycle (B2c-1) : la classe est obligatoire et doit être dans le périmètre.
    require_classes_in_scope(db, tenant_id, current_user, [assessment.class_id])
    if assessment.exam_session_id and not user_has_permission(current_user, "settings:write"):
        raise HTTPException(status_code=403, detail="Le rattachement à une session est réservé à l'administration")
    _validate_assessment_fks(db, tenant_id=tenant_id, subject_id=assessment.subject_id,
                              term_id=assessment.term_id, class_id=assessment.class_id,
                              exam_session_id=assessment.exam_session_id)

    # Build INSERT dynamically based on provided fields
    columns = ["id", "tenant_id", "subject_id", "name", "assessment_type", "date", "max_score", "created_at", "updated_at"]
    values = ["gen_random_uuid()", ":tenant_id", ":subject_id", ":name", ":type", ":date", ":max_score", "NOW()", "NOW()"]
    params = {
        "tenant_id": tenant_id,
        "subject_id": assessment.subject_id,
        "name": assessment.name,
        "type": assessment.type,
        "date": assessment.date,
        "max_score": assessment.max_score,
    }

    if assessment.term_id:
        columns.append("term_id")
        values.append(":term_id")
        params["term_id"] = assessment.term_id

    if assessment.weight is not None:
        columns.append("weight")
        values.append(":weight")
        params["weight"] = assessment.weight

    if assessment.class_id:
        # BUG FIX (institutional-readiness audit, 2026-09): class_id was
        # accepted by AssessmentCreate but never added to this dynamic
        # INSERT — a caller setting it on creation got no error, but the
        # row was silently saved with class_id = NULL until a follow-up
        # PUT (which does honor it) was issued.
        columns.append("class_id")
        values.append(":class_id")
        params["class_id"] = assessment.class_id

    if assessment.exam_session_id:
        columns.append("exam_session_id")
        values.append(":exam_session_id")
        params["exam_session_id"] = assessment.exam_session_id

    if assessment.description is not None:
        columns.append("description")
        values.append(":description")
        params["description"] = assessment.description

    returning = ", ".join(columns)
    query_str = f"""
        INSERT INTO assessments ({", ".join(columns)})
        VALUES ({", ".join(values)})
        RETURNING {returning}
    """

    try:
        result = db.execute(text(query_str), params).mappings().first()
        db.commit()
        if result:
            return {
                "id": str(result["id"]),
                "tenant_id": str(result["tenant_id"]),
                "subject_id": str(result["subject_id"]),
                "term_id": str(result["term_id"]) if result.get("term_id") else None,
                "name": result["name"],
                "type": result.get("assessment_type"),
                "date": result["date"].isoformat() if hasattr(result.get("date", None), "isoformat") else str(result.get("date")),
                "max_score": float(result["max_score"]) if result.get("max_score") else None,
                "weight": float(result["weight"]) if result.get("weight") else None,
                "class_id": str(result["class_id"]) if result.get("class_id") else None,
                "exam_session_id": str(result["exam_session_id"]) if result.get("exam_session_id") else None,
                "description": result.get("description"),
            }
        raise HTTPException(status_code=500, detail="Failed to create assessment")
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating assessment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.delete("/{id}/")
def delete_assessment(
    request: Request,
    id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Delete an assessment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    require_assessment_in_scope(db, tenant_id, current_user, id)
    current = _existing_assessment(db, tenant_id=tenant_id, assessment_id=id)
    if current["exam_session_id"]:
        raise HTTPException(status_code=409, detail="Une évaluation rattachée à une session ne peut pas être supprimée")
    if not user_has_permission(current_user, "settings:write"):
        _require_assessment_write(db, tenant_id=tenant_id, user=current_user,
                                  targets=[(current["class_id"], current["subject_id"])])

    try:
        # PostgreSQL FK inserts take a key-share lock on the assessment.
        # Lock it before checking history so a concurrent grade cannot be
        # inserted between this check and the cascading DELETE.
        lock = " FOR UPDATE" if db.get_bind().dialect.name == "postgresql" else ""
        existing = db.execute(
            text("SELECT id FROM assessments WHERE id = :id AND tenant_id = :tenant_id" + lock),
            {"id": str(id), "tenant_id": tenant_id},
        ).first()
        if not existing:
            raise HTTPException(status_code=404, detail="Assessment not found")
        # Do not erase academic history, even if an inconsistent grade has
        # another tenant_id. The assessment itself is always tenant-scoped.
        has_grades = db.execute(
            text("SELECT 1 FROM grades WHERE assessment_id = :id LIMIT 1"),
            {"id": str(id)},
        ).first()
        if has_grades:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Assessment has recorded grades; deletion is not allowed",
            )
        query = text("DELETE FROM assessments WHERE id = :id AND tenant_id = :tenant_id")
        result = db.execute(query, {"id": str(id), "tenant_id": tenant_id})
        db.commit()
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Assessment not found")
        return {"status": "success"}
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error deleting assessment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to delete resource. Please try again.")


@router.put("/{id}/")
def update_assessment(
    request: Request,
    id: UUID,
    assessment: AssessmentUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Update an assessment."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    # Périmètre par cycle (B2c-1) : l'évaluation actuelle ET la classe de destination.
    require_assessment_in_scope(db, tenant_id, current_user, id)
    if assessment.class_id is not None:
        require_classes_in_scope(db, tenant_id, current_user, [assessment.class_id])
    current = _existing_assessment(db, tenant_id=tenant_id, assessment_id=id)
    if current["exam_session_status"] == "CLOSED":
        raise HTTPException(status_code=409, detail="L'historique d'une session clôturée est immuable")
    if not user_has_permission(current_user, "settings:write"):
        # L'enseignant doit avoir droit sur l'évaluation telle qu'elle est ET
        # telle qu'elle sera (pas de déplacement vers la classe d'un collègue).
        _require_assessment_write(db, tenant_id=tenant_id, user=current_user, targets=[
            (current["class_id"], current["subject_id"]),
            (assessment.class_id or current["class_id"], assessment.subject_id or current["subject_id"]),
        ])
        if assessment.exam_session_id is not None:
            raise HTTPException(status_code=403, detail="Le rattachement à une session est réservé à l'administration")
    effective_subject_id = assessment.subject_id or current["subject_id"]
    effective_session_id = assessment.exam_session_id or current["exam_session_id"]
    _validate_assessment_fks(db, tenant_id=tenant_id, subject_id=effective_subject_id,
                              term_id=assessment.term_id, class_id=assessment.class_id,
                              exam_session_id=effective_session_id)

    sets = []
    params = {"id": str(id), "tenant_id": tenant_id}

    field_map = {
        "subject_id": assessment.subject_id,
        "term_id": assessment.term_id,
        "name": assessment.name,
        "assessment_type": assessment.type,
        "date": assessment.date,
        "max_score": assessment.max_score,
        "weight": assessment.weight,
        "description": assessment.description,
        "class_id": assessment.class_id,
        "exam_session_id": assessment.exam_session_id,
    }

    for col, val in field_map.items():
        if val is not None:
            sets.append(f"{col} = :{col}")
            params[col] = val

    if not sets:
        raise HTTPException(status_code=400, detail="No fields to update")

    sets.append("updated_at = NOW()")
    query_str = f"""
        UPDATE assessments SET {', '.join(sets)}
        WHERE id = :id AND tenant_id = :tenant_id
        RETURNING id, tenant_id, subject_id, term_id, academic_year_id, class_id, exam_session_id,
                  name, assessment_type, date, max_score, weight, description, created_at, updated_at
    """

    try:
        result = db.execute(text(query_str), params).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Assessment not found")
        db.commit()
        return {
            "id": str(result["id"]),
            "tenant_id": str(result["tenant_id"]),
            "subject_id": str(result["subject_id"]) if result.get("subject_id") else None,
            "term_id": str(result["term_id"]) if result.get("term_id") else None,
            "academic_year_id": str(result["academic_year_id"]) if result.get("academic_year_id") else None,
            "class_id": str(result["class_id"]) if result.get("class_id") else None,
            "exam_session_id": str(result["exam_session_id"]) if result.get("exam_session_id") else None,
            "name": result["name"],
            "type": result.get("assessment_type"),
            "date": result["date"].isoformat() if hasattr(result.get("date", None), "isoformat") else str(result.get("date")),
            "max_score": float(result["max_score"]) if result.get("max_score") else None,
            "weight": float(result["weight"]) if result.get("weight") else None,
            "description": result.get("description"),
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating assessment: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update resource. Please check your input and try again.")
