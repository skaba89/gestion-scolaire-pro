import logging
"""Student endpoints"""
from typing import Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from uuid import UUID
import math

from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.core.cycle_scope import class_scope_clause, require_student_in_scope, scoped_class_ids
from app.crud import student as crud_student
from app.middlewares.quota import enforce_student_quota
from app.schemas.student import Student, StudentCreate, StudentUpdate, StudentList
from app.models.student import StudentStatus

router = APIRouter()


def _parent_child_ids(db: Session, *, current_user: dict, tenant_id: str) -> Optional[list]:
    """Ownership scoping (institutional-readiness audit, 2026-09): students:read
    is held by PARENT and every "staff" role (STAFF/SECRETARY/TEACHER/...) —
    without this, a PARENT could list or fetch by id ANY student in the
    tenant, not just their own children. Returns None for a non-PARENT-only
    caller (no restriction), or the list of the calling parent's own
    children's ids (possibly empty)."""
    roles = set(current_user.get("roles", []))
    privileged = roles & {"SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
                          "DEPARTMENT_HEAD", "SECRETARY", "STAFF"}
    if privileged or "PARENT" not in roles:
        return None
    from sqlalchemy import text
    rows = db.execute(text(
        "SELECT student_id FROM parent_students WHERE tenant_id = :tid AND parent_id = :uid"
    ), {"tid": tenant_id, "uid": current_user.get("id")}).fetchall()
    return [str(r[0]) for r in rows]


@router.get("/", response_model=StudentList)
def list_students(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    search: Optional[str] = None,
    status: Optional[StudentStatus] = None,
    level: Optional[str] = None,
    class_name: Optional[str] = None,
):
    """
    List students with pagination and filters

    Permissions: students:read
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    student_ids = _parent_child_ids(db, current_user=current_user, tenant_id=tenant_id)
    if student_ids is not None and not student_ids:
        return StudentList(items=[], total=0, page=page, page_size=page_size, pages=1)

    # Périmètre par cycle (lot B2b) : None = compte non restreint.
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)

    skip = (page - 1) * page_size
    students, total = crud_student.get_students(
        db=db,
        tenant_id=tenant_id,
        skip=skip,
        limit=page_size,
        search=search,
        status=status,
        level=level,
        class_name=class_name,
        student_ids=student_ids,
        scope_class_ids=scope_class_ids,
    )

    pages = math.ceil(total / page_size) if total > 0 else 1
    
    return StudentList(
        items=students,
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )

from sqlalchemy import bindparam, text
from app.models.base import GUID
from fastapi.responses import JSONResponse
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

@router.get("/dashboard/")
def get_student_dashboard(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Retrieve metrics for the Student Dashboard."""
    user_id = current_user.get("id")
    tenant_id = current_user.get("tenant_id")
    if not user_id or not tenant_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Le lien fiable est user_id (renseigné par l'admin lors de la création
    # de compte) ; email n'est souvent pas rempli côté fiche élève. On essaie
    # user_id d'abord, puis email en repli pour les anciennes fiches.
    student_res = db.execute(text("""
        SELECT * FROM students
        WHERE user_id = :user_id AND tenant_id = :tenant_id
        LIMIT 1
    """).bindparams(
        bindparam("user_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
    ), {"user_id": user_id, "tenant_id": tenant_id}).mappings().first()

    if not student_res and current_user.get("email"):
        student_res = db.execute(text("""
            SELECT * FROM students
            WHERE email = :email AND tenant_id = :tenant_id
            LIMIT 1
        """).bindparams(
            bindparam("tenant_id", type_=GUID()),
        ), {"email": current_user.get("email"), "tenant_id": tenant_id}).mappings().first()

    if not student_res:
         raise HTTPException(status_code=404, detail="Student profile not found")
         
    student_id = str(student_res["id"])
    
    # R2 (recette E2E 09) : la jointure visait `e.level_id`, colonne
    # inexistante (le niveau est porté par la classe) — erreur 500 pour tout
    # élève sur PostgreSQL. Le statut était aussi comparé à 'active' alors
    # qu'il est stocké 'ACTIVE', et l'établissement n'était pas filtré.
    # Inscription active de l'année en cours d'abord, puis la plus récente.
    enrollment = db.execute(text("""
        SELECT e.*, c.name AS class_name, l.name AS level_name
        FROM enrollments e
        JOIN classes c ON c.id = e.class_id AND c.tenant_id = e.tenant_id
        LEFT JOIN levels l ON l.id = c.level_id AND l.tenant_id = c.tenant_id
        LEFT JOIN academic_years ay ON ay.id = e.academic_year_id AND ay.tenant_id = e.tenant_id
        WHERE e.student_id = :student_id AND e.tenant_id = :tenant_id
          AND UPPER(e.status) = 'ACTIVE'
        ORDER BY CASE WHEN ay.is_current THEN 0 ELSE 1 END, e.created_at DESC
        LIMIT 1
    """).bindparams(
        bindparam("student_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
    ), {"student_id": student_id, "tenant_id": tenant_id}).mappings().first()
    
    class_id = str(enrollment["class_id"]) if enrollment and enrollment["class_id"] else None

    # Grades
    grades = [dict(r) for r in db.execute(text("""
        SELECT g.id, g.score, g.created_at, a.name as assessment_name, a.max_score, s.name as subject_name
        FROM grades g
        JOIN assessments a ON g.assessment_id = a.id
        LEFT JOIN subjects s ON a.subject_id = s.id
        WHERE g.student_id = :student_id AND g.tenant_id = :tenant_id AND g.score IS NOT NULL
        ORDER BY g.created_at DESC LIMIT 15
    """).bindparams(
        bindparam("student_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
    ), {"student_id": student_id, "tenant_id": tenant_id}).mappings().all()]
    
    formatted_grades = []
    for g in grades:
         formatted_grades.append({
             "id": g["id"], "score": g["score"], "created_at": g["created_at"].isoformat() if hasattr(g["created_at"], "isoformat") else g["created_at"],
             "assessments": { "max_score": g["max_score"], "name": g["assessment_name"], "subjects": {"name": g["subject_name"]} }
         })

    # Mêmes règles que le portail parent (src/lib/student-metrics.ts), sur toutes les notes et
    # toutes les présences : l'élève et son parent lisent les mêmes chiffres. NULL = aucune donnée.
    own = {"student_id": student_id, "tenant_id": tenant_id}
    own_types = (bindparam("student_id", type_=GUID()), bindparam("tenant_id", type_=GUID()))
    average = db.execute(text("""
        SELECT AVG(g.score * 20.0 / a.max_score)
        FROM grades g JOIN assessments a ON a.id = g.assessment_id
        WHERE g.student_id = :student_id AND g.tenant_id = :tenant_id
          AND g.score IS NOT NULL AND a.max_score > 0
    """).bindparams(*own_types), own).scalar()
    attendance = db.execute(text("""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE UPPER(status) IN ('PRESENT', 'EXCUSED')) AS attended,
               COUNT(*) FILTER (WHERE UPPER(status) = 'ABSENT') AS absences
        FROM attendance WHERE student_id = :student_id AND tenant_id = :tenant_id
    """).bindparams(*own_types), own).one()

    # Homework (assignments)
    homework = []
    if class_id:
        homework = [dict(r) for r in db.execute(text("""
            SELECT h.*, h.classroom_id AS class_id, s.name as subject_name
            FROM homework h
            LEFT JOIN subjects s ON h.subject_id = s.id
            WHERE h.classroom_id = :class_id AND h.tenant_id = :tenant_id AND h.due_date >= CURRENT_DATE
            ORDER BY h.due_date ASC LIMIT 5
        """).bindparams(
            bindparam("class_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
        ), {"class_id": class_id, "tenant_id": tenant_id}).mappings().all()]
        
    for h in homework:
        if isinstance(h.get("due_date"), datetime): h["due_date"] = h["due_date"].isoformat()

    # Schedule
    schedule = []
    if class_id:
        schedule = [dict(r) for r in db.execute(text("""
            SELECT sh.*, s.name as subject_name, p.first_name as teacher_first, p.last_name as teacher_last
            FROM schedule sh
            LEFT JOIN subjects s ON sh.subject_id = s.id
            LEFT JOIN users p ON sh.teacher_id = p.id
            WHERE sh.class_id = :class_id AND sh.tenant_id = :tenant_id
        """).bindparams(
            bindparam("class_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
        ), {"class_id": class_id, "tenant_id": tenant_id}).mappings().all()]

    # Checkins
    checkins = [dict(r) for r in db.execute(text("""
        SELECT * FROM student_check_ins
        WHERE student_id = :student_id AND tenant_id = :tenant_id
        ORDER BY checked_at DESC LIMIT 10
    """).bindparams(
        bindparam("student_id", type_=GUID()), bindparam("tenant_id", type_=GUID()),
    ), {"student_id": student_id, "tenant_id": tenant_id}).mappings().all()]
    for c in checkins:
        if isinstance(c.get("checked_at"), datetime): c["checked_at"] = c["checked_at"].isoformat()

    def secure_dict(d):
        if not d: return None
        res = dict(d)
        for k, v in res.items():
             if isinstance(v, datetime): res[k] = v.isoformat()
        return res

    return {
        "student": secure_dict(student_res),
        "enrollment": secure_dict(enrollment),
        "grades": formatted_grades,
        "summary": {
            "average": float(average) if average is not None else None,
            "attendanceRate": attendance.attended * 100 / attendance.total if attendance.total else None,
            "absences": attendance.absences,
        },
        "homework": homework,
        "schedule": schedule,
        "checkInHistory": checkins,
        "submissions": []
    }

@router.get("/messaging-recipients/")
def get_student_messaging_recipients(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Recipients a student is allowed to message: the teachers assigned to
    their active class. Mirrors the teacher-side symmetric endpoint
    (communication.get_teacher_recipients), which already lets those same
    teachers message this student's parents and fellow teachers."""
    user_id = current_user.get("id")
    tenant_id = current_user.get("tenant_id")
    if not user_id or not tenant_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    student_res = db.execute(text("""
        SELECT id FROM students
        WHERE user_id = :user_id AND tenant_id = :tenant_id
        LIMIT 1
    """), {"user_id": user_id, "tenant_id": tenant_id}).mappings().first()

    if not student_res and current_user.get("email"):
        student_res = db.execute(text("""
            SELECT id FROM students
            WHERE email = :email AND tenant_id = :tenant_id
            LIMIT 1
        """), {"email": current_user.get("email"), "tenant_id": tenant_id}).mappings().first()

    if not student_res:
        return []

    student_id = str(student_res["id"])

    rows = db.execute(text("""
        SELECT DISTINCT u.id, u.first_name, u.last_name, u.email, 'Enseignant' as info
        FROM enrollments e
        JOIN teacher_assignments ta ON ta.classroom_id = e.class_id AND ta.tenant_id = :tenant_id
        JOIN users u ON u.id = ta.user_id
        WHERE e.student_id = :student_id AND UPPER(e.status) = 'ACTIVE'
        ORDER BY u.last_name, u.first_name
    """), {"student_id": student_id, "tenant_id": tenant_id}).mappings().all()

    return [{
        "id": str(r["id"]),
        "name": f"{r.get('first_name', '')} {r.get('last_name', '')}".strip(),
        "first_name": r.get("first_name", ""),
        "last_name": r.get("last_name", ""),
        "email": r.get("email", ""),
        "info": r.get("info", ""),
    } for r in rows]

def _can_read_enrollment(*, db: Session, current_user: dict, student, tenant_id: str) -> bool:
    """Restrict individual enrollment metadata to staff, self or family."""
    roles = set(current_user.get("roles") or [])
    privileged = roles & {
        "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
        "DEPARTMENT_HEAD", "SECRETARY", "STAFF",
    }
    if privileged:
        return True
    user_id = str(current_user.get("id") or "")
    if roles & {"STUDENT", "ALUMNI"}:
        return bool(
            (student.user_id and str(student.user_id) == user_id)
            or (student.email and current_user.get("email") and student.email == current_user.get("email"))
        )
    if "PARENT" in roles:
        from app.models.parent_student import ParentStudent
        return db.query(ParentStudent.id).filter(
            ParentStudent.tenant_id == tenant_id,
            ParentStudent.parent_id == user_id,
            ParentStudent.student_id == student.id,
        ).first() is not None
    return False


# ─── Espace de l'élève connecté (/students/me/…) — 2026-11-12 ─────────────────
# Audit de recette : « Carrières & Stages » et « Pré-inscription » appelaient
# /students/profile/ et /students/detailed-profile/, routes inexistantes
# (capturées par /{student_id}/ puis refusées en 403) ; la pré-inscription
# soumettait ensuite par POST /admissions/ (réservé à l'administration).

def _my_student(db: Session, request: Request, current_user: dict):
    from sqlalchemy import bindparam, text
    from app.models.base import GUID
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    row = db.execute(text("""
        SELECT id, tenant_id, first_name, last_name, registration_number, date_of_birth,
               gender, email, phone, address
          FROM students WHERE user_id = :uid AND tenant_id = :tid LIMIT 1
    """).bindparams(bindparam("uid", type_=GUID()), bindparam("tid", type_=GUID())),
        {"uid": str(current_user.get("id")), "tid": tenant_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=403, detail="Réservé aux élèves.")
    return tenant_id, row


class MyReenrollmentIn(BaseModel):
    academic_year_id: UUID
    level_id: Optional[UUID] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


@router.get("/me/")
def get_my_student_profile(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Fiche de l'élève connecté et ses inscriptions (classe, niveau, année)."""
    from sqlalchemy import bindparam, text
    from app.models.base import GUID
    tenant_id, student = _my_student(db, request, current_user)
    enrollments = db.execute(text("""
        SELECT e.id, e.status, e.class_id, c.name AS class_name, c.level_id, l.name AS level_name,
               e.academic_year_id, ay.name AS academic_year_name, COALESCE(ay.is_current, false) AS is_current
          FROM enrollments e
          JOIN classes c ON c.id = e.class_id AND c.tenant_id = e.tenant_id
          LEFT JOIN levels l ON l.id = c.level_id AND l.tenant_id = c.tenant_id
          LEFT JOIN academic_years ay ON ay.id = e.academic_year_id AND ay.tenant_id = e.tenant_id
         WHERE e.student_id = :sid AND e.tenant_id = :tid
         ORDER BY ay.start_date DESC NULLS LAST, e.created_at DESC
    """).bindparams(bindparam("sid", type_=GUID()), bindparam("tid", type_=GUID())),
        {"sid": str(student["id"]), "tid": tenant_id}).mappings().all()

    def _plain(row):
        return {k: (str(v) if isinstance(v, UUID) else v) for k, v in dict(row).items()}

    out = _plain(student)
    out["gender"] = getattr(student["gender"], "value", student["gender"])
    out["enrollments"] = [_plain(e) for e in enrollments]
    return out


@router.get("/me/reenrollment/")
def get_my_reenrollment(
    request: Request,
    academic_year_id: UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Demande de réinscription en cours de l'élève connecté pour cette année (ou null)."""
    from sqlalchemy import text
    tenant_id, student = _my_student(db, request, current_user)
    row = db.execute(text("""
        SELECT id, status, level_id, notes, submitted_at, created_at
          FROM admission_applications
         WHERE tenant_id = :tid AND academic_year_id = :ay
           AND documents->>'student_id' = :sid
         ORDER BY created_at DESC LIMIT 1
    """), {"tid": tenant_id, "ay": str(academic_year_id), "sid": str(student["id"])}).mappings().first()
    if not row:
        return None
    return {k: (str(v) if isinstance(v, UUID) else v) for k, v in dict(row).items()}


@router.post("/me/reenroll/", status_code=status.HTTP_201_CREATED)
def submit_my_reenrollment(
    request: Request,
    body: MyReenrollmentIn,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """L'élève connecté demande sa réinscription (mêmes règles que celle d'un parent)."""
    from app.api.v1.endpoints.operational.admissions import (
        _assert_year_and_level_in_tenant, create_reenrollment_request,
    )
    from app.utils.audit import log_audit
    tenant_id, student = _my_student(db, request, current_user)
    _assert_year_and_level_in_tenant(db, tenant_id, body.academic_year_id, body.level_id)
    row = create_reenrollment_request(
        db, tenant_id=tenant_id, student=student, academic_year_id=body.academic_year_id,
        level_id=body.level_id, parent_email=None, parent_phone=None, notes=body.notes,
    )
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="STUDENT_REENROLL_REQUEST",
              resource_type="ADMISSION", resource_id=str(row["id"]),
              details={"academic_year_id": str(body.academic_year_id)})
    db.commit()
    return {"id": str(row["id"]), "status": row["status"],
            "submitted_at": row["submitted_at"].isoformat() if row["submitted_at"] else None}


@router.get("/{student_id}/enrollment/")
def get_student_enrollment(
    student_id: UUID,
    request: Request,
    enrollment_status: str = Query("active", alias="status", min_length=1, max_length=50),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Return the most relevant enrollment for one authorized student.

    The route precedes ``/{student_id}/`` deliberately. It returns the nested
    class, level and academic-year fields consumed by the parent portal and
    never exposes another family's or another tenant's enrollment.
    """
    from app.models.student import Student as StudentModel
    from app.models.enrollment import Enrollment as EnrollmentModel
    from app.models.classroom import Classroom
    from app.models.level import Level
    from app.models.academic_year import AcademicYear

    try:
        allowed_roles = {
            "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "TEACHER",
            "DEPARTMENT_HEAD", "SECRETARY", "STAFF", "PARENT",
            "STUDENT", "ALUMNI",
        }
        if not set(current_user.get("roles") or []).intersection(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Permission denied",
            )
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        # Périmètre par cycle (lot B2b) : 404 si l'élève est hors périmètre.
        require_student_in_scope(db, tenant_id, current_user, student_id)
        student = db.query(StudentModel).filter(
            StudentModel.id == student_id,
            StudentModel.tenant_id == tenant_id,
        ).first()
        if not student or not _can_read_enrollment(
            db=db, current_user=current_user, student=student, tenant_id=tenant_id,
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")

        scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
        query = db.query(EnrollmentModel, Classroom, Level, AcademicYear).join(
            Classroom,
            and_(
                Classroom.id == EnrollmentModel.class_id,
                Classroom.tenant_id == tenant_id,
                or_(
                    Classroom.academic_year_id == EnrollmentModel.academic_year_id,
                    Classroom.academic_year_id.is_(None),
                ),
            ),
        ).outerjoin(
            Level,
            and_(Level.id == Classroom.level_id, Level.tenant_id == tenant_id),
        ).join(
            AcademicYear,
            and_(AcademicYear.id == EnrollmentModel.academic_year_id, AcademicYear.tenant_id == tenant_id),
        ).filter(
            EnrollmentModel.tenant_id == tenant_id,
            EnrollmentModel.student_id == student_id,
            func.upper(EnrollmentModel.status) == enrollment_status.upper(),
        )
        if scope_class_ids is not None:
            # Une inscription passée dans une classe d'un autre cycle n'est pas visible.
            query = query.filter(class_scope_clause(EnrollmentModel.class_id, scope_class_ids))
        row = query.order_by(
            AcademicYear.is_current.desc(),
            AcademicYear.start_date.desc(),
            EnrollmentModel.enrollment_date.desc(),
            EnrollmentModel.created_at.desc(),
            EnrollmentModel.id,
        ).first()
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Enrollment not found")

        enrollment, classroom, level, academic_year = row
        return {
            "id": enrollment.id,
            "tenant_id": enrollment.tenant_id,
            "student_id": enrollment.student_id,
            "class_id": enrollment.class_id,
            "academic_year_id": enrollment.academic_year_id,
            "enrollment_date": enrollment.enrollment_date,
            "status": enrollment.status,
            "created_at": enrollment.created_at,
            "updated_at": enrollment.updated_at,
            "classrooms": {
                "id": classroom.id,
                "name": classroom.name,
                "level_id": classroom.level_id,
                "academic_year_id": classroom.academic_year_id,
            },
            "levels": ({"id": level.id, "name": level.name, "code": level.code, "label": level.label}
                       if level else None),
            "academic_years": {
                "id": academic_year.id,
                "name": academic_year.name,
                "code": academic_year.code,
                "start_date": academic_year.start_date,
                "end_date": academic_year.end_date,
                "is_current": academic_year.is_current,
            },
        }
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Student enrollment lookup failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Enrollment temporarily unavailable")


@router.get("/{student_id}/", response_model=Student)
def get_student(
    student_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:read")),
):
    """
    Get student by ID

    Permissions: students:read
    """
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    allowed_ids = _parent_child_ids(db, current_user=current_user, tenant_id=str(tenant_id))
    if allowed_ids is not None and str(student_id) not in allowed_ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    require_student_in_scope(db, tenant_id, current_user, student_id)
    student = crud_student.get_student(db, student_id, tenant_id)
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    return student


@router.post("/", response_model=Student, status_code=status.HTTP_201_CREATED)
def create_student(
    student: StudentCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """
    Create a new student

    Permissions: students:write
    """
    # Check if registration number already exists
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    existing = crud_student.get_student_by_registration(
        db, student.registration_number, tenant_id
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registration number already exists"
        )

    # Quota revérifié sous verrou, dans la transaction de l'insertion : le
    # contrôle du middleware seul laisse passer des créations simultanées.
    enforce_student_quota(db, tenant_id)
    try:
        return crud_student.create_student(db, student, tenant_id)
    except IntegrityError as exc:
        # Même matricule enregistré au même instant par une autre requête de
        # cet établissement : même réponse que le contrôle ci-dessus, pas un 500.
        db.rollback()
        message = str(exc.orig)
        if "uq_students_tenant_registration" in message or "students.registration_number" in message:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Registration number already exists",
            )
        raise


@router.put("/{student_id}/", response_model=Student)
@router.patch("/{student_id}/", response_model=Student)
def update_student(
    student_id: UUID,
    student_update: StudentUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """
    Update a student

    Permissions: students:write
    """
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    # Périmètre par cycle (lot B2b) : vérifié avant toute lecture ou écriture.
    require_student_in_scope(db, tenant_id, current_user, student_id)
    if student_update.card_uid:
        # A card's UID is a hardware identifier — globally unique, so this
        # check isn't tenant-scoped. Without it, re-issuing a lost card
        # (or a data-entry mistake) would surface as an opaque 500 from
        # the DB's unique constraint instead of a clear 409.
        other = crud_student.get_student_by_card_uid(db, student_update.card_uid)
        if other and other.id != student_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cette carte est déjà associée à un autre élève",
            )
    card_changed = "card_uid" in student_update.model_fields_set
    previous = None
    if card_changed:
        from app.models.id_badge import IdBadge
        from app.models.student import Student as StudentModel
        from app.services import id_badges as badges
        previous = db.query(StudentModel).filter(
            StudentModel.tenant_id == str(tenant_id), StudentModel.id == str(student_id)).first()
        new_uid = student_update.card_uid or None
        if previous is not None and new_uid and new_uid != previous.card_uid:
            # Un code déjà émis (même révoqué ou perdu) ne revient jamais en circulation (P15-L3).
            if db.query(IdBadge.id).filter(IdBadge.card_uid == new_uid).first() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Ce code de carte a déjà été utilisé : utilisez une nouvelle carte",
                )
        if previous is not None and new_uid != previous.card_uid:
            badges.ensure_history_for_current_card(db, str(tenant_id), previous, user_id=current_user.get("id"))
            badges.close_active(db, str(tenant_id), student_id, status="REPLACED" if new_uid else "REVOKED",
                                reason="modification manuelle", user_id=current_user.get("id"))
        else:
            card_changed = False
    updated_student = crud_student.update_student(
        db, student_id, student_update, tenant_id
    )
    if not updated_student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    if card_changed and updated_student.card_uid:
        badges.open_badge(db, str(tenant_id), updated_student, updated_student.card_uid,
                          user_id=current_user.get("id"))
        db.commit()
        db.refresh(updated_student)
    return updated_student


@router.delete("/{student_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_student(
    student_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """
    Delete a student

    Permissions: students:write
    """
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    require_student_in_scope(db, tenant_id, current_user, student_id)
    try:
        success = crud_student.delete_student(db, student_id, tenant_id)
    except crud_student.StudentHasProtectedHistory:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Student has academic or financial history; archive instead",
        )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    return None
