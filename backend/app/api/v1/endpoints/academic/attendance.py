import logging
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import bindparam, text
from typing import List, Optional
from pydantic import BaseModel, field_validator
from uuid import UUID
from datetime import date

logger = logging.getLogger(__name__)

from app.core.cycle_scope import (
    is_cycle_restricted, is_student_scope_restricted, require_classes_in_scope, require_students_in_scope,
    scoped_class_ids, student_scope_sql,
)
from app.core.database import get_db
from app.models.base import GUID
from app.core.idempotency import get_idempotent_response_or_lock, store_idempotent_response
from app.core.security import get_current_user, require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.core.teacher_scope import is_scoped_teacher, teacher_teaches_class
from app.services.badge_absence import AUTO_ABSENCE_REASON, drop_automatic_absence

router = APIRouter()


class AttendanceCreate(BaseModel):
    student_id: str
    date: date
    status: str  # PRESENT, ABSENT, LATE, EXCUSED
    reason: Optional[str] = None
    subject_id: Optional[str] = None
    classroom_id: Optional[str] = None


class AttendanceBulkCreate(BaseModel):
    records: List[AttendanceCreate]

    @field_validator("records")
    @classmethod
    def validate_records_limit(cls, v):
        if len(v) == 0:
            raise ValueError("Au moins un enregistrement est requis")
        if len(v) > 500:
            raise ValueError("Maximum 500 enregistrements par requête bulk")
        return v


class AttendanceUpdate(BaseModel):
    status: str
    reason: Optional[str] = None


def _allowed_student_ids_for_caller(db: Session, *, current_user: dict, tenant_id: str) -> Optional[set]:
    """Ownership scoping (institutional-readiness audit, 2026-09): mirrors
    the filter grades.py::list_grades already applies. attendance:read is
    granted to STUDENT/PARENT, but without this an unfiltered request (no
    student_id) returned every attendance record in the tenant — every
    student's absences and reasons — to a single student or parent
    account. Returns None for a privileged caller (no restriction), or the
    set of student ids the caller may see (possibly empty)."""
    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
                          "DEPARTMENT_HEAD", "SECRETARY", "STAFF"}
    if privileged or not (roles & {"STUDENT", "PARENT"}):
        return None
    user_id = current_user.get("id")
    allowed_ids = set()
    if "STUDENT" in roles:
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


def _require_attendance_write_in_scope(db: Session, *, tenant_id: str, current_user: dict,
                                       student_ids, classroom_ids) -> None:
    """Périmètre par cycle (B2c-1), AVANT toute écriture : l'élève ET la classe doivent être dans
    le périmètre, sinon 404 sans effet. Une présence sans classe n'appartient à aucun cycle :
    un compte restreint ne peut ni la créer ni la modifier. Tout ou rien pour un lot."""
    if not is_cycle_restricted(current_user):
        return
    require_students_in_scope(db, tenant_id, current_user, set(student_ids))
    require_classes_in_scope(db, tenant_id, current_user, set(classroom_ids))


def _require_existing_attendance_in_scope(db: Session, *, tenant_id: str, current_user: dict,
                                          attendance_id: UUID) -> None:
    """Idem pour une présence existante (PATCH/DELETE) : son élève et sa classe actuels."""
    if not is_cycle_restricted(current_user):
        return
    row = db.execute(text(
        "SELECT student_id, classroom_id FROM attendance WHERE id = :id AND tenant_id = :tenant_id"
    ), {"id": str(attendance_id), "tenant_id": tenant_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    try:
        _require_attendance_write_in_scope(
            db, tenant_id=tenant_id, current_user=current_user,
            student_ids=[row["student_id"]], classroom_ids=[row["classroom_id"]],
        )
    except HTTPException:
        # Même message qu'une présence inexistante : aucun oracle d'existence.
        raise HTTPException(status_code=404, detail="Attendance record not found") from None


def _teacher_may_create(db: Session, *, current_user: dict, tenant_id: str, classroom_id: Optional[str]) -> bool:
    """Création : contrairement à la modification (tolérante pour les
    enregistrements anciens sans classe), un enseignant DOIT indiquer une
    classe qu'il enseigne — sinon omettre classroom_id contournerait le
    contrôle."""
    if not is_scoped_teacher(current_user):
        return True
    return bool(classroom_id) and teacher_teaches_class(
        db, tenant_id=tenant_id, user_id=current_user.get("id"), class_id=classroom_id,
    )


def _teacher_may_modify(db: Session, *, current_user: dict, tenant_id: str, classroom_id: Optional[str]) -> bool:
    """Ownership scoping (institutional-readiness audit, 2026-09): a TEACHER
    holds attendance:write tenant-wide, so without this check any teacher
    could PATCH/DELETE any other teacher's class's attendance record —
    not a leak to an unauthorized role, but a scope-widening gap versus
    the "own classes only" workflow the UI presents. Mirrors the
    established teacher-ownership pattern in operational/schedule.py's
    `_can_view_roster` (schedule.teacher_id == caller). Returns True for
    any privileged role (unrestricted) or a caller who isn't a
    (non-privileged) TEACHER. A record with no classroom_id predates this
    check or was entered without one — permissive fallback since ownership
    can't be determined, matching prior behavior for that case."""
    # 2026-10-12 : affectation OU emploi du temps (app/core/teacher_scope.py) —
    # avant, l'emploi du temps seul : un enseignant affecté mais non planifié
    # saisissait une présence puis ne pouvait plus la corriger.
    if not is_scoped_teacher(current_user):
        return True
    if not classroom_id:
        return True
    return teacher_teaches_class(db, tenant_id=tenant_id, user_id=current_user.get("id"),
                                 class_id=classroom_id)


def _validate_attendance_fks(db: Session, *, tenant_id: str, student_id: str,
                              subject_id: Optional[str], classroom_id: Optional[str]) -> None:
    """FK injection guard (institutional-readiness audit, 2026-09):
    student_id/subject_id/classroom_id were inserted as-is from the client
    with no check they belong to the caller's tenant."""
    exists = db.execute(text(
        "SELECT 1 FROM students WHERE id = :id AND tenant_id = :tid"
    ), {"id": student_id, "tid": tenant_id}).first()
    if not exists:
        raise HTTPException(status_code=404, detail="Élève introuvable dans cet établissement")
    if subject_id:
        exists = db.execute(text(
            "SELECT 1 FROM subjects WHERE id = :id AND tenant_id = :tid"
        ), {"id": subject_id, "tid": tenant_id}).first()
        if not exists:
            raise HTTPException(status_code=404, detail="Matière introuvable dans cet établissement")
    if classroom_id:
        # Despite the column name, attendance.classroom_id is a FK to
        # classes.id (see app/models/attendance.py), not classrooms.id.
        exists = db.execute(text(
            "SELECT 1 FROM classes WHERE id = :id AND tenant_id = :tid"
        ), {"id": classroom_id, "tid": tenant_id}).first()
        if not exists:
            raise HTTPException(status_code=404, detail="Classe introuvable dans cet établissement")


# ─── GET /attendance ───────────────────────────────────────────────────────────

@router.get("/")
def get_attendance(
    request: Request,
    student_id: Optional[str] = None,
    classroom_id: Optional[str] = None,
    subject_id: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    status: Optional[str] = None,
    limit: int = Query(100, le=500),
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:read")),
):
    """List attendance records with optional filters."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    allowed_ids = _allowed_student_ids_for_caller(db, current_user=current_user, tenant_id=tenant_id)
    if allowed_ids is not None:
        if student_id:
            if student_id not in allowed_ids:
                return {"items": [], "total": 0, "limit": limit, "offset": offset}
        elif not allowed_ids:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}

    scope_binds = []
    scope_sql = None
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : la présence suit l'élève ; filtre avant LIMIT/OFFSET.
        # Élèves du périmètre lus d'abord : avec la règle en sous-requête, PostgreSQL triait toutes leurs
        # présences (12 000 lignes pour en afficher 50). Avec la liste, il suit l'index des dates et s'arrête.
        scope_sql, scope_binds = student_scope_sql(
            "st.id", scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id, tag="att",
        )
        in_scope = db.execute(text(
            f"SELECT st.id FROM students st WHERE st.tenant_id = :tenant_id AND {scope_sql}"
        ).bindparams(*scope_binds), {"tenant_id": tenant_id}).scalars().all()
        if not in_scope:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
        scope_sql = "a.student_id IN :scope_students"
        scope_binds = [bindparam("scope_students", in_scope, type_=GUID(), expanding=True)]

    query_str = """
        SELECT a.*,
               st.first_name || ' ' || st.last_name AS student_name,
               st.registration_number,
               su.name AS subject_name,
               c.name AS classroom_name
        FROM attendance a
        LEFT JOIN students st ON a.student_id = st.id
        LEFT JOIN subjects su ON a.subject_id = su.id
        LEFT JOIN classes c ON a.classroom_id = c.id
        WHERE a.tenant_id = :tenant_id
    """
    params: dict = {"tenant_id": tenant_id}
    if scope_sql is not None:
        query_str += f" AND {scope_sql}"

    if student_id:
        query_str += " AND a.student_id = :student_id"
        params["student_id"] = student_id
    elif allowed_ids is not None:
        # STUDENT/PARENT with no explicit filter: restrict to their own
        # (or their children's) records rather than the whole tenant.
        query_str += " AND a.student_id = ANY(:allowed_student_ids)"
        params["allowed_student_ids"] = list(allowed_ids)
    if classroom_id:
        query_str += " AND a.classroom_id = :classroom_id"
        params["classroom_id"] = classroom_id
    if subject_id:
        query_str += " AND a.subject_id = :subject_id"
        params["subject_id"] = subject_id
    if date_from:
        query_str += " AND a.date >= :date_from"
        params["date_from"] = date_from
    if date_to:
        query_str += " AND a.date <= :date_to"
        params["date_to"] = date_to
    if status:
        query_str += " AND a.status = :status"
        params["status"] = status.upper()

    query_str += " ORDER BY a.date DESC, st.last_name ASC, a.id LIMIT :limit OFFSET :offset"
    params["limit"] = limit
    params["offset"] = offset

    rows = db.execute(text(query_str).bindparams(*scope_binds), params).mappings().all()

    return {
        "items": [
            {
                "id": str(r["id"]),
                "date": str(r["date"]),
                "status": r["status"],
                "reason": r.get("reason"),
                "student_id": str(r["student_id"]),
                "student_name": r.get("student_name"),
                "student_number": r.get("registration_number"),
                "subject_id": str(r["subject_id"]) if r.get("subject_id") else None,
                "subject_name": r.get("subject_name"),
                "classroom_id": str(r["classroom_id"]) if r.get("classroom_id") else None,
                "classroom_name": r.get("classroom_name"),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
    }


# ─── GET /attendance/stats ────────────────────────────────────────────────────

@router.get("/stats/")
def get_attendance_stats(
    request: Request,
    student_id: Optional[str] = None,
    classroom_id: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:read")),
):
    """Attendance summary statistics (rate, counts by status)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return {"total": 0, "present": 0, "absent": 0, "late": 0, "excused": 0, "attendance_rate": 0.0}

    allowed_ids = _allowed_student_ids_for_caller(db, current_user=current_user, tenant_id=tenant_id)
    if allowed_ids is not None:
        if student_id:
            if student_id not in allowed_ids:
                return {"total": 0, "present": 0, "absent": 0, "late": 0, "excused": 0, "attendance_rate": 0.0}
        elif not allowed_ids:
            return {"total": 0, "present": 0, "absent": 0, "late": 0, "excused": 0, "attendance_rate": 0.0}

    query_str = """
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE status = 'PRESENT') AS present,
            COUNT(*) FILTER (WHERE status = 'ABSENT') AS absent,
            COUNT(*) FILTER (WHERE status = 'LATE') AS late,
            COUNT(*) FILTER (WHERE status = 'EXCUSED') AS excused
        FROM attendance
        WHERE tenant_id = :tenant_id
    """
    params: dict = {"tenant_id": tenant_id}
    scope_binds = []
    if is_student_scope_restricted(current_user):
        # Périmètre par cycle (B2c-1) : les compteurs ne couvrent que les élèves du périmètre.
        scope_sql, scope_binds = student_scope_sql(
            "attendance.student_id", scoped_class_ids(db, tenant_id, current_user),
            tenant_id=tenant_id, tag="att",
        )
        query_str += f" AND {scope_sql}"

    if student_id:
        query_str += " AND student_id = :student_id"
        params["student_id"] = student_id
    elif allowed_ids is not None:
        query_str += " AND student_id = ANY(:allowed_student_ids)"
        params["allowed_student_ids"] = list(allowed_ids)
    if classroom_id:
        query_str += " AND classroom_id = :classroom_id"
        params["classroom_id"] = classroom_id
    if date_from:
        query_str += " AND date >= :date_from"
        params["date_from"] = date_from
    if date_to:
        query_str += " AND date <= :date_to"
        params["date_to"] = date_to

    r = db.execute(text(query_str).bindparams(*scope_binds), params).mappings().first()
    total = r["total"] or 0
    present = r["present"] or 0

    return {
        "total": total,
        "present": present,
        "absent": r["absent"] or 0,
        "late": r["late"] or 0,
        "excused": r["excused"] or 0,
        "attendance_rate": round((present / total * 100), 2) if total > 0 else 0.0,
    }


# ─── POST /attendance ─────────────────────────────────────────────────────────

@router.post("/", status_code=201)
def create_attendance(
    request: Request,
    record: AttendanceCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:write")),
):
    """Record a single attendance entry."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    _require_attendance_write_in_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[record.student_id], classroom_ids=[record.classroom_id],
    )
    _validate_attendance_fks(
        db, tenant_id=tenant_id, student_id=record.student_id,
        subject_id=record.subject_id, classroom_id=record.classroom_id,
    )
    # 2026-10-12 : la création ne vérifiait aucune classe — un enseignant
    # pouvait pointer n'importe quelle classe de l'établissement.
    if not _teacher_may_create(db, current_user=current_user, tenant_id=tenant_id,
                               classroom_id=str(record.classroom_id) if record.classroom_id else None):
        raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")

    idem_key = request.headers.get("x-idempotency-key")
    request_body = record.model_dump(mode="json")
    if idem_key:
        cached = get_idempotent_response_or_lock(
            db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
            method="POST", endpoint="/attendance/", request_body=request_body,
        )
        if cached is not None:
            return cached[0]

    # BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): there was
    # no guard against recording the same student/date/subject attendance
    # twice — no unique constraint at the DB level and no application-level
    # check — so a duplicate submission silently created a second row,
    # double-counting that absence/presence in every downstream statistic.
    # A dedicated PATCH /attendance/{id}/ already exists for corrections,
    # so a duplicate is rejected rather than silently overwritten.
    # La saisie humaine l'emporte sur une absence automatique (P16) : même transaction, sans doublon.
    drop_automatic_absence(db, tenant_id=tenant_id, student_id=record.student_id, day=record.date,
                           subject_id=record.subject_id)
    existing = db.execute(text("""
        SELECT id FROM attendance
        WHERE tenant_id = :tenant_id AND student_id = :student_id AND date = :date
          AND subject_id IS NOT DISTINCT FROM :subject_id
    """), {
        "tenant_id": tenant_id, "student_id": record.student_id,
        "date": record.date, "subject_id": record.subject_id,
    }).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail="Une présence existe déjà pour cet élève à cette date. Utilisez la modification pour la corriger.",
        )

    query = text("""
        INSERT INTO attendance (id, tenant_id, student_id, date, status, reason, subject_id, classroom_id, created_at, updated_at)
        VALUES (gen_random_uuid(), :tenant_id, :student_id, :date, :status, :reason, :subject_id, :classroom_id, NOW(), NOW())
        RETURNING id, tenant_id, student_id, date, status, reason, subject_id, classroom_id, created_at
    """)
    try:
        result = db.execute(query, {
            "tenant_id": tenant_id,
            "student_id": record.student_id,
            "date": record.date,
            "status": record.status.upper(),
            "reason": record.reason,
            "subject_id": record.subject_id,
            "classroom_id": record.classroom_id,
        }).mappings().first()
        db.commit()
        response = dict(result)
        if idem_key:
            store_idempotent_response(
                db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
                method="POST", endpoint="/attendance/", request_body=request_body,
                response_body=response, status_code=201,
            )
        return response
    except Exception as e:
        db.rollback()
        logger.error("Failed to create attendance: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


# ─── POST /attendance/bulk ────────────────────────────────────────────────────

@router.post("/bulk/", status_code=201)
def create_attendance_bulk(
    request: Request,
    payload: AttendanceBulkCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:write")),
):
    """Record attendance for an entire class in one call."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    # Périmètre par cycle (B2c-1) : tout le lot est vérifié avant la moindre écriture ;
    # un seul élève ou une seule classe hors périmètre refuse l'ensemble (404, aucun effet).
    _require_attendance_write_in_scope(
        db, tenant_id=tenant_id, current_user=current_user,
        student_ids=[record.student_id for record in payload.records],
        classroom_ids=[record.classroom_id for record in payload.records],
    )
    # BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): same
    # duplicate-attendance gap as the single-record endpoint above, applied
    # per record so one already-marked student in the batch doesn't get a
    # second, double-counted row.
    for record in payload.records:
        _validate_attendance_fks(
            db, tenant_id=tenant_id, student_id=record.student_id,
            subject_id=record.subject_id, classroom_id=record.classroom_id,
        )
        if not _teacher_may_create(db, current_user=current_user, tenant_id=tenant_id,
                                   classroom_id=str(record.classroom_id) if record.classroom_id else None):
            raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")
        # La saisie humaine l'emporte sur une absence automatique (P16) : même transaction, sans doublon.
        drop_automatic_absence(db, tenant_id=tenant_id, student_id=record.student_id, day=record.date,
                               subject_id=record.subject_id)
        existing = db.execute(text("""
            SELECT id FROM attendance
            WHERE tenant_id = :tenant_id AND student_id = :student_id AND date = :date
              AND subject_id IS NOT DISTINCT FROM :subject_id
        """), {
            "tenant_id": tenant_id, "student_id": record.student_id,
            "date": record.date, "subject_id": record.subject_id,
        }).first()
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"Une présence existe déjà pour l'élève {record.student_id} à cette date. Utilisez la modification pour la corriger.",
            )

    inserted = []
    try:
        for record in payload.records:
            result = db.execute(text("""
                INSERT INTO attendance (id, tenant_id, student_id, date, status, reason, subject_id, classroom_id, created_at, updated_at)
                VALUES (gen_random_uuid(), :tenant_id, :student_id, :date, :status, :reason, :subject_id, :classroom_id, NOW(), NOW())
                RETURNING id, student_id, date, status
            """), {
                "tenant_id": tenant_id,
                "student_id": record.student_id,
                "date": record.date,
                "status": record.status.upper(),
                "reason": record.reason,
                "subject_id": record.subject_id,
                "classroom_id": record.classroom_id,
            }).mappings().first()
            inserted.append(dict(result))

        # Audit log for bulk operation
        try:
            from app.utils.audit import log_audit
            log_audit(
                db,
                user_id=current_user.get("id"),
                tenant_id=tenant_id,
                action="BULK_CREATE",
                resource_type="ATTENDANCE",
                resource_id=None,
                details={"count": len(inserted), "date": str(payload.records[0].date) if payload.records else None},
            )
        except Exception:
            pass  # Don't fail the operation if audit logging fails

        db.commit()
        return {"inserted": len(inserted), "records": inserted}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to create bulk attendance: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


# ─── PATCH /attendance/{id} ───────────────────────────────────────────────────

@router.patch("/{attendance_id}/")
def update_attendance(
    request: Request,
    attendance_id: UUID,
    payload: AttendanceUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:write")),
):
    """Update the status or reason of an existing attendance record."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    _require_existing_attendance_in_scope(
        db, tenant_id=tenant_id, current_user=current_user, attendance_id=attendance_id,
    )

    idem_key = request.headers.get("x-idempotency-key")
    endpoint = f"/attendance/{attendance_id}/"
    request_body = payload.model_dump(mode="json")
    if idem_key:
        cached = get_idempotent_response_or_lock(
            db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
            method="PATCH", endpoint=endpoint, request_body=request_body,
        )
        if cached is not None:
            return cached[0]

    existing = db.execute(text(
        "SELECT classroom_id FROM attendance WHERE id = :id AND tenant_id = :tenant_id"
    ), {"id": str(attendance_id), "tenant_id": tenant_id}).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if not _teacher_may_modify(db, current_user=current_user, tenant_id=tenant_id,
                                classroom_id=str(existing["classroom_id"]) if existing["classroom_id"] else None):
        raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")

    result = db.execute(text("""
        UPDATE attendance
        SET status = :status, reason = :reason, updated_at = NOW()
        WHERE id = :id AND tenant_id = :tenant_id
        RETURNING id, student_id, date, status, reason
    """), {
        "id": str(attendance_id),
        "tenant_id": tenant_id,
        "status": payload.status.upper(),
        # Revue par une personne : l'absence n'est plus « automatique ».
        "reason": None if payload.reason == AUTO_ABSENCE_REASON else payload.reason,
    }).mappings().first()

    if not result:
        raise HTTPException(status_code=404, detail="Attendance record not found")

    db.commit()
    response = dict(result)
    if idem_key:
        store_idempotent_response(
            db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
            method="PATCH", endpoint=endpoint, request_body=request_body,
            response_body=response, status_code=200,
        )
    return response


# ─── DELETE /attendance/{id} ──────────────────────────────────────────────────

@router.delete("/{attendance_id}/", status_code=204)
def delete_attendance(
    request: Request,
    attendance_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("attendance:write")),
):
    """Delete an attendance record."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    _require_existing_attendance_in_scope(
        db, tenant_id=tenant_id, current_user=current_user, attendance_id=attendance_id,
    )

    existing = db.execute(text(
        "SELECT classroom_id FROM attendance WHERE id = :id AND tenant_id = :tenant_id"
    ), {"id": str(attendance_id), "tenant_id": tenant_id}).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    if not _teacher_may_modify(db, current_user=current_user, tenant_id=tenant_id,
                                classroom_id=str(existing["classroom_id"]) if existing["classroom_id"] else None):
        raise HTTPException(status_code=403, detail="Accès non autorisé à cette classe")

    result = db.execute(text("""
        DELETE FROM attendance WHERE id = :id AND tenant_id = :tenant_id RETURNING id
    """), {"id": str(attendance_id), "tenant_id": tenant_id})

    if not result.rowcount:
        raise HTTPException(status_code=404, detail="Attendance record not found")

    db.commit()
