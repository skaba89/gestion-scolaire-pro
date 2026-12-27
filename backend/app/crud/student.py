"""CRUD operations for Student model"""
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import or_
from uuid import UUID

from app.models.student import Student, StudentStatus
from app.schemas.student import StudentCreate, StudentUpdate


def get_student(db: Session, student_id: UUID, tenant_id: UUID) -> Optional[Student]:
    """Get a student by ID"""
    return db.query(Student).filter(
        Student.id == student_id,
        Student.tenant_id == tenant_id
    ).first()


def get_student_by_registration(db: Session, registration_number: str, tenant_id: UUID) -> Optional[Student]:
    """Get a student by registration number"""
    return db.query(Student).filter(
        Student.registration_number == registration_number,
        Student.tenant_id == tenant_id
    ).first()


def get_student_by_card_uid(db: Session, card_uid: str) -> Optional[Student]:
    """Look up a student by their NFC/RFID card UID — global, not tenant-scoped
    (the UID is a hardware identifier)."""
    return db.query(Student).filter(Student.card_uid == card_uid).first()


def get_students(
    db: Session,
    tenant_id: UUID,
    skip: int = 0,
    limit: int = 100,
    search: Optional[str] = None,
    status: Optional[StudentStatus] = None,
    level: Optional[str] = None,
    class_name: Optional[str] = None,
    student_ids: Optional[list] = None,
    scope_class_ids: Optional[list] = None,
) -> tuple[list[Student], int]:
    """Get students with pagination and filters.

    student_ids (institutional-readiness audit, 2026-09): ownership scoping
    for PARENT — restricts the result set to the caller's own children.
    None means no restriction (every other caller).

    scope_class_ids (périmètre par cycle, lot B2b) : restreint aux élèves
    inscrits dans ces classes (liste éventuellement vide = aucun élève) ;
    None = pas de restriction. Appliqué avant le comptage : ``total`` exact."""
    query = db.query(Student).filter(Student.tenant_id == tenant_id)
    if student_ids is not None:
        query = query.filter(Student.id.in_(student_ids))
    if scope_class_ids is not None:
        from app.core.cycle_scope import student_scope_clause
        query = query.filter(student_scope_clause(Student.id, scope_class_ids, tenant_id=tenant_id))

    # Apply filters
    if search:
        search = search.replace('%', r'\%').replace('_', r'\_')
        search_filter = or_(
            Student.first_name.ilike(f"%{search}%"),
            Student.last_name.ilike(f"%{search}%"),
            Student.registration_number.ilike(f"%{search}%"),
            Student.email.ilike(f"%{search}%")
        )
        query = query.filter(search_filter)
    
    if status:
        query = query.filter(Student.status == status)
    
    if level:
        query = query.filter(Student.level == level)
    
    if class_name:
        query = query.filter(Student.class_name == class_name)
    
    # Get total count
    total = query.count()
    
    # Apply pagination
    students = query.order_by(Student.created_at.desc()).offset(skip).limit(limit).all()
    
    return students, total


def create_student(db: Session, student: StudentCreate, tenant_id: UUID) -> Student:
    """Create a new student"""
    db_student = Student(
        **student.model_dump(),
        tenant_id=tenant_id
    )
    db.add(db_student)
    db.commit()
    db.refresh(db_student)
    return db_student


def update_student(
    db: Session,
    student_id: UUID,
    student_update: StudentUpdate,
    tenant_id: UUID
) -> Optional[Student]:
    """Update a student"""
    db_student = get_student(db, student_id, tenant_id)
    if not db_student:
        return None
    
    # Update only provided fields
    update_data = student_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_student, field, value)
    
    db.commit()
    db.refresh(db_student)
    return db_student


class StudentHasProtectedHistory(Exception):
    """The student has school or financial records that must be retained."""


def delete_student(db: Session, student_id: UUID, tenant_id: UUID) -> bool:
    """Delete only an empty student record; never cascade school history.

    The grade, enrollment, attendance and payment tables all reference students
    with ON DELETE CASCADE, so deleting a populated record could irreversibly
    remove academic or financial evidence. A separate retention/erasure
    workflow is required for those records.
    """
    from app.models.grade import Grade
    from app.models.enrollment import Enrollment
    from app.models.attendance import Attendance
    from app.models.payment import Payment, Invoice
    from app.models.parent_student import ParentStudent

    # Lock the student row until commit to serialize concurrent changes to
    # its child records on PostgreSQL. SQLite ignores FOR UPDATE.
    db_student = db.query(Student).filter(
        Student.id == student_id,
        Student.tenant_id == tenant_id,
    ).with_for_update().first()
    if not db_student:
        return False

    # Invoices can exist without payments; parent-child relationships can
    # exist without enrollments. Both CASCADE from students and must be retained.
    for model in (Grade, Enrollment, Attendance, Payment, Invoice, ParentStudent):
        exists = db.query(model.id).filter(
            model.student_id == student_id,
            model.tenant_id == tenant_id,
        ).first()
        if exists is not None:
            raise StudentHasProtectedHistory(
                "Student has academic or financial history; archive instead"
            )

    db.delete(db_student)
    db.commit()
    return True


def anonymize_student(db: Session, student_id: UUID, tenant_id: UUID, *, actor_id: Optional[str] = None):
    """Anonymise l'élève à partir de sa fiche (avec ou sans compte), sans valider la transaction.

    Factures, paiements, notes, présences et inscriptions restent intacts. Les règles d'accès
    (élève sorti, solde nul…) sont vérifiées par la route. None si l'élève est introuvable dans
    cet établissement ; sinon l'appelant supprime ``file_keys`` puis valide.
    """
    from app.services.student_privacy import anonymize_student_record

    student = db.query(Student).filter(
        Student.id == student_id,
        Student.tenant_id == tenant_id,
    ).with_for_update().first()
    if student is None:
        return None
    return anonymize_student_record(db, student, actor_id=actor_id)
