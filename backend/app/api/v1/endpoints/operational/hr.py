from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Optional
from pydantic import BaseModel
from uuid import UUID

from app.core.database import get_db
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.schemas.hr import (
    Employee, EmployeeCreate, EmployeeUpdate,
    Contract, ContractCreate, ContractUpdate,
    LeaveRequest, LeaveRequestCreate, LeaveRequestUpdate,
    Payslip, PayslipCreate, PayslipUpdate
)
from app.crud import hr as crud_hr
from app.utils.audit import log_audit
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

# SECURITY (institutional-readiness audit, 2026-09, P0): every endpoint below
# for employees/contracts/leave-requests/payslips previously depended on
# get_current_user() ONLY — no require_permission() call at all. Any
# authenticated user of ANY role in the tenant (STUDENT, PARENT, ALUMNI
# included) could read every employee's payslip (salary data) and
# create/update/delete employee, contract, leave-request and payslip
# records, limited only by tenant isolation (resolve_current_tenant_id),
# never by role. Fixed by requiring hr:read (GET) / hr:write (write) —
# matching the pattern already used correctly elsewhere in this file
# (job-offers/career-events below) and in every other endpoint module.
#
# Droits par donnée (LOT-03, HR-PERMS-01, matrice validée le 2026-11-30) :
# hr_directory, hr_leave, hr_contracts et hr_payroll remplacent hr:read/write
# sur ces quatre ressources. hr:read/write ne servent plus qu'aux demandes des
# anciens élèves et aux carrières (bas de ce fichier, school_life.py).
# Banque et sécurité sociale, portées par la fiche employé, suivent hr_payroll.

PROTECTED_EMPLOYEE_FIELDS = ("social_security_number", "bank_name", "bank_iban", "bank_bic")
_PROTECTED_DENIED = "Permission refusée: hr_payroll:write (banque et sécurité sociale)"


def _employee_out(employee, current_user: dict) -> Employee:
    """Fiche sans banque ni sécurité sociale pour qui n'a pas hr_payroll:read."""
    out = Employee.model_validate(employee)
    if user_has_permission(current_user, "hr_payroll:read"):
        return out
    return out.model_copy(update=dict.fromkeys(PROTECTED_EMPLOYEE_FIELDS))


def _auditor(db: Session, current_user: dict, tenant_id: str, action: str, resource_type: str, fields=None):
    """Trace l'opération : noms des champs modifiés, jamais leurs valeurs."""
    def _write(obj) -> None:
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action=action,
                  resource_type=resource_type, resource_id=str(obj.id),
                  details={"fields": sorted(fields)} if fields is not None else None)
    return _write


def _require_employee_writer(current_user: dict = Depends(get_current_user)) -> dict:
    """Annuaire (hr_directory:write) ou seulement la banque (hr_payroll:write)."""
    if not any(user_has_permission(current_user, p) for p in ("hr_directory:write", "hr_payroll:write")):
        raise HTTPException(status_code=403, detail="Permission refusée: hr_directory:write")
    return current_user


def _allowed_employee_changes(employee, obj_in: EmployeeUpdate, current_user: dict) -> dict:
    """Champs réellement modifiés, refusés en bloc (403) si l'un est interdit.

    L'écran renvoie la fiche entière : une valeur masquée revient vide et ne
    doit ni effacer la valeur enregistrée ni provoquer un refus."""
    can = lambda permission: user_has_permission(current_user, permission)  # noqa: E731
    changes = {}
    for field, value in obj_in.model_dump(exclude_unset=True).items():
        current = getattr(employee, field)
        if field in PROTECTED_EMPLOYEE_FIELDS:
            if not can("hr_payroll:read"):
                # Jamais de comparaison : la réponse révélerait la valeur masquée.
                if value:
                    raise HTTPException(status_code=403, detail=_PROTECTED_DENIED)
                continue
            if (value or None) == (current or None):
                continue
            if not can("hr_payroll:write"):
                raise HTTPException(status_code=403, detail=_PROTECTED_DENIED)
        else:
            if value == current:
                continue
            if not can("hr_directory:write"):
                raise HTTPException(status_code=403, detail="Permission refusée: hr_directory:write")
        changes[field] = value
    return changes


# --- Employees ---

@router.get("/employees/", response_model=List[Employee])
def read_employees(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:read")),
):
    """Retrieve all employees for the tenant."""
    employees = crud_hr.get_employees(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))
    return [_employee_out(employee, current_user) for employee in employees]

@router.post("/employees/", response_model=Employee)
def create_employee(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: EmployeeCreate,
    current_user: dict = Depends(require_permission("hr_directory:write")),
):
    """Create a new employee."""
    if not user_has_permission(current_user, "hr_payroll:write") and any(
        getattr(obj_in, field) for field in PROTECTED_EMPLOYEE_FIELDS
    ):
        raise HTTPException(status_code=403, detail=_PROTECTED_DENIED)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    employee = crud_hr.create_employee(
        db, obj_in=obj_in, tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "CREATE_EMPLOYEE", "EMPLOYEE"),
    )
    return _employee_out(employee, current_user)

@router.get("/employees/{employee_id}/", response_model=Employee)
def read_employee(
    employee_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:read")),
):
    """Get a specific employee."""
    employee = crud_hr.get_employee(db, employee_id=employee_id, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    return _employee_out(employee, current_user)

@router.put("/employees/{employee_id}/", response_model=Employee)
def update_employee(
    *,
    request: Request,
    db: Session = Depends(get_db),
    employee_id: UUID,
    obj_in: EmployeeUpdate,
    current_user: dict = Depends(_require_employee_writer),
):
    """Update an employee."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    employee = crud_hr.get_employee(db, employee_id=employee_id, tenant_id=tenant_id)
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    changes = _allowed_employee_changes(employee, obj_in, current_user)
    employee = crud_hr.update_employee(
        db, employee_id=employee_id, obj_in=EmployeeUpdate.model_construct(**changes), tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "UPDATE_EMPLOYEE", "EMPLOYEE", changes) if changes else None,
    )
    if not employee:
        raise HTTPException(status_code=404, detail="Employee not found")
    return _employee_out(employee, current_user)

@router.delete("/employees/{employee_id}/")
def delete_employee(
    employee_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:write")),
):
    """Delete an employee."""
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        success = crud_hr.delete_employee(
            db, employee_id=employee_id, tenant_id=tenant_id,
            audit=_auditor(db, current_user, tenant_id, "DELETE_EMPLOYEE", "EMPLOYEE"),
        )
    except crud_hr.EmployeeHasProtectedHistory:
        raise HTTPException(
            status_code=409,
            detail="Cet employé possède un historique de contrats, de paie ou de congés ; désactivez son dossier au lieu de le supprimer.",
        )
    if not success:
        raise HTTPException(status_code=404, detail="Employee not found")
    return {"status": "success"}

# --- Contracts ---

@router.get("/contracts/", response_model=List[Contract])
def read_contracts(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_contracts:read")),
):
    return crud_hr.get_contracts(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))

@router.post("/contracts/", response_model=Contract)
def create_contract(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: ContractCreate,
    current_user: dict = Depends(require_permission("hr_contracts:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return crud_hr.create_contract(
        db, obj_in=obj_in, tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "CREATE_CONTRACT", "CONTRACT"),
    )

@router.put("/contracts/{contract_id}/", response_model=Contract)
def update_contract(
    *,
    request: Request,
    db: Session = Depends(get_db),
    contract_id: UUID,
    obj_in: ContractUpdate,
    current_user: dict = Depends(require_permission("hr_contracts:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    contract = crud_hr.update_contract(
        db, contract_id=contract_id, obj_in=obj_in, tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "UPDATE_CONTRACT", "CONTRACT", obj_in.model_fields_set),
    )
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    return contract

@router.delete("/contracts/{contract_id}/")
def delete_contract(
    contract_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_contracts:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        crud_hr.delete_contract(db, contract_id=contract_id, tenant_id=tenant_id)
    except crud_hr.ProtectedHRRecord:
        raise HTTPException(
            status_code=409,
            detail="Un contrat de travail est conservé ; marquez-le comme terminé au lieu de le supprimer.",
        )
    raise HTTPException(status_code=404, detail="Contract not found")

# --- Leave Requests ---

@router.get("/leave-requests/", response_model=List[LeaveRequest])
def read_leave_requests(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_leave:read")),
):
    return crud_hr.get_leave_requests(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))

@router.post("/leave-requests/", response_model=LeaveRequest)
def create_leave_request(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: LeaveRequestCreate,
    current_user: dict = Depends(require_permission("hr_leave:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        return crud_hr.create_leave_request(
            db, obj_in=obj_in, tenant_id=tenant_id,
            audit=_auditor(db, current_user, tenant_id, "CREATE_LEAVE_REQUEST", "LEAVE_REQUEST"),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))

@router.put("/leave-requests/{leave_id}/", response_model=LeaveRequest)
def update_leave_status(
    *,
    request: Request,
    db: Session = Depends(get_db),
    leave_id: UUID,
    obj_in: LeaveRequestUpdate,
    current_user: dict = Depends(require_permission("hr_leave:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        leave = crud_hr.update_leave_status(
            db, leave_id=leave_id, obj_in=obj_in, tenant_id=tenant_id,
            audit=_auditor(db, current_user, tenant_id, "UPDATE_LEAVE_REQUEST", "LEAVE_REQUEST", obj_in.model_fields_set),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")
    return leave

@router.delete("/leave-requests/{leave_id}/")
def delete_leave_request(
    leave_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_leave:write")),
):
    """Delete a leave request."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    success = crud_hr.delete_leave_request(
        db, leave_id=leave_id, tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "DELETE_LEAVE_REQUEST", "LEAVE_REQUEST"),
    )
    if not success:
        raise HTTPException(status_code=404, detail="Leave request not found")
    return {"status": "success"}

# --- Payslips ---

@router.get("/payslips/", response_model=List[Payslip])
def read_payslips(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_payroll:read")),
):
    return crud_hr.get_payslips(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))

@router.post("/payslips/", response_model=Payslip)
def create_payslip(
    *,
    request: Request,
    db: Session = Depends(get_db),
    obj_in: PayslipCreate,
    current_user: dict = Depends(require_permission("hr_payroll:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return crud_hr.create_payslip(
        db, obj_in=obj_in, tenant_id=tenant_id,
        audit=_auditor(db, current_user, tenant_id, "CREATE_PAYSLIP", "PAYSLIP"),
    )

@router.put("/payslips/{payslip_id}/", response_model=Payslip)
def update_payslip(
    *,
    request: Request,
    db: Session = Depends(get_db),
    payslip_id: UUID,
    obj_in: PayslipUpdate,
    current_user: dict = Depends(require_permission("hr_payroll:write")),
):
    """Update a payslip."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        payslip = crud_hr.update_payslip(
            db, payslip_id=payslip_id, obj_in=obj_in, tenant_id=tenant_id,
            audit=_auditor(db, current_user, tenant_id, "UPDATE_PAYSLIP", "PAYSLIP", obj_in.model_fields_set),
        )
    except crud_hr.ProtectedHRRecord:
        raise HTTPException(status_code=409, detail="Un bulletin finalisé ne peut plus être modifié.")
    if not payslip:
        raise HTTPException(status_code=404, detail="Payslip not found")
    return payslip

@router.delete("/payslips/{payslip_id}/")
def delete_payslip(
    payslip_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_payroll:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        success = crud_hr.delete_payslip(
            db, payslip_id=payslip_id, tenant_id=tenant_id,
            audit=_auditor(db, current_user, tenant_id, "DELETE_PAYSLIP", "PAYSLIP"),
        )
    except crud_hr.ProtectedHRRecord:
        raise HTTPException(status_code=409, detail="Un bulletin finalisé est conservé et ne peut pas être supprimé.")
    if not success:
        raise HTTPException(status_code=404, detail="Payslip not found")
    return {"status": "success"}

@router.get("/last-employee-number/")
def read_last_employee_number(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:read")),
):
    """Get the last employee number for the tenant."""
    return crud_hr.get_last_employee_number(db, tenant_id=str(resolve_current_tenant_id(request, current_user, db)))


# --- Teacher Work Hours (src/pages/admin/TeacherHours.tsx) ---
# No SQLAlchemy ORM model (raw-SQL operational table, see
# app/core/operational_tables.py), same text()-based pattern as job-offers
# below. Gated on the new teacher_progress:read/write permissions (see
# backend/app/core/security.py) rather than hr:read/write, since
# DEPARTMENT_HEAD is meant to see/log its own department's teaching hours
# but must not gain the much broader hr:read (payslips, contracts of every
# employee in the tenant).

class TeacherWorkHourIn(BaseModel):
    teacher_id: str
    subject_id: Optional[str] = None
    class_id: Optional[str] = None
    work_date: str
    hours_worked: float
    description: Optional[str] = None


def _serialize_work_hour(row) -> dict:
    return {
        "id": str(row.id),
        "teacher_id": str(row.teacher_id),
        "subject_id": str(row.subject_id) if row.subject_id else None,
        "class_id": str(row.class_id) if row.class_id else None,
        "work_date": row.work_date.isoformat(),
        "hours_worked": float(row.hours_worked),
        "description": row.description,
        "teacher": {
            "id": str(row.teacher_id),
            "first_name": row.teacher_first_name,
            "last_name": row.teacher_last_name,
            "email": row.teacher_email,
        },
        "subject": {"id": str(row.subject_id), "name": row.subject_name} if row.subject_id else None,
        "classroom": {"id": str(row.class_id), "name": row.classroom_name} if row.class_id else None,
    }


@router.get("/teacher-work-hours/")
def list_teacher_work_hours(
    request: Request,
    teacher_id: Optional[UUID] = None,
    work_date_after: Optional[str] = None,
    work_date_before: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("teacher_progress:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    filters = ["twh.tenant_id = :tenant_id"]
    params: dict = {"tenant_id": tenant_id}
    if teacher_id:
        filters.append("twh.teacher_id = :teacher_id")
        params["teacher_id"] = str(teacher_id)
    if work_date_after:
        filters.append("twh.work_date >= :date_after")
        params["date_after"] = work_date_after
    if work_date_before:
        filters.append("twh.work_date <= :date_before")
        params["date_before"] = work_date_before

    rows = db.execute(text(f"""
        SELECT twh.id, twh.teacher_id, twh.subject_id, twh.class_id, twh.work_date,
               twh.hours_worked, twh.description,
               u.first_name AS teacher_first_name, u.last_name AS teacher_last_name, u.email AS teacher_email,
               s.name AS subject_name, c.name AS classroom_name
        FROM teacher_work_hours twh
        JOIN users u ON u.id = twh.teacher_id
        LEFT JOIN subjects s ON s.id = twh.subject_id
        LEFT JOIN classrooms c ON c.id = twh.class_id
        WHERE {" AND ".join(filters)}
        ORDER BY twh.work_date DESC, twh.created_at DESC
    """), params).fetchall()
    return [_serialize_work_hour(row) for row in rows]


@router.post("/teacher-work-hours/", status_code=201)
def create_teacher_work_hour(
    work_hour: TeacherWorkHourIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("teacher_progress:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    if work_hour.hours_worked <= 0 or work_hour.hours_worked > 24:
        raise HTTPException(status_code=422, detail="hours_worked must be between 0 and 24")

    teacher = db.execute(text(
        "SELECT 1 FROM users u JOIN user_roles ur ON ur.user_id = u.id "
        "WHERE u.id = :tid AND ur.tenant_id = :tenant_id"
    ), {"tid": work_hour.teacher_id, "tenant_id": tenant_id}).first()
    if not teacher:
        raise HTTPException(status_code=404, detail="Teacher not found")

    try:
        inserted = db.execute(text("""
            INSERT INTO teacher_work_hours
                (id, tenant_id, teacher_id, subject_id, class_id, work_date, hours_worked,
                 description, recorded_by, created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :teacher_id, :subject_id, :class_id, :work_date,
                    :hours, :description, :recorded_by, NOW(), NOW())
            RETURNING id
        """), {
            "tid": tenant_id, "teacher_id": work_hour.teacher_id,
            "subject_id": work_hour.subject_id, "class_id": work_hour.class_id,
            "work_date": work_hour.work_date, "hours": work_hour.hours_worked,
            "description": work_hour.description, "recorded_by": current_user.get("id"),
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_TEACHER_WORK_HOUR", resource_type="TEACHER_WORK_HOUR",
                  resource_id=str(inserted["id"]))
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Error creating teacher work hour: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")

    row = db.execute(text("""
        SELECT twh.id, twh.teacher_id, twh.subject_id, twh.class_id, twh.work_date,
               twh.hours_worked, twh.description,
               u.first_name AS teacher_first_name, u.last_name AS teacher_last_name, u.email AS teacher_email,
               s.name AS subject_name, c.name AS classroom_name
        FROM teacher_work_hours twh
        JOIN users u ON u.id = twh.teacher_id
        LEFT JOIN subjects s ON s.id = twh.subject_id
        LEFT JOIN classrooms c ON c.id = twh.class_id
        WHERE twh.id = :id
    """), {"id": str(inserted["id"])}).first()
    return _serialize_work_hour(row)


# --- Job Offers (Careers module) ---
# job_offers/career_events/alumni_mentors have no SQLAlchemy ORM model
# (raw-SQL operational tables, see app/core/operational_tables.py), so these
# follow the same text()-based pattern as clubs.py rather than crud_hr.

class JobOfferIn(BaseModel):
    title: str
    company_name: str
    description: str
    requirements: Optional[str] = None
    location: Optional[str] = None
    is_remote: bool = False
    offer_type: str = "INTERNSHIP"
    salary_range: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    application_deadline: Optional[str] = None
    contact_email: Optional[str] = None
    external_url: Optional[str] = None
    is_active: bool = True


@router.post("/job-offers/", status_code=201)
def create_job_offer(
    offer: JobOfferIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            INSERT INTO job_offers (id, tenant_id, title, company_name, description, requirements,
                                     location, is_remote, offer_type, salary_range, start_date, end_date,
                                     application_deadline, contact_email, external_url, is_active,
                                     created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :title, :company, :desc, :req, :loc, :remote, :otype,
                    :salary, :sdate, :edate, :deadline, :email, :url, :active, NOW(), NOW())
            RETURNING *
        """), {
            "tid": tenant_id, "title": offer.title, "company": offer.company_name,
            "desc": offer.description, "req": offer.requirements, "loc": offer.location,
            "remote": offer.is_remote, "otype": offer.offer_type, "salary": offer.salary_range,
            "sdate": offer.start_date or None, "edate": offer.end_date or None,
            "deadline": offer.application_deadline or None, "email": offer.contact_email,
            "url": offer.external_url, "active": offer.is_active,
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_JOB_OFFER", resource_type="JOB_OFFER", resource_id=str(result["id"]))
        db.commit()
        return dict(result)
    except Exception as e:
        db.rollback()
        logger.error("Error creating job offer: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.put("/job-offers/{offer_id}/")
def update_job_offer(
    offer_id: UUID,
    offer: JobOfferIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            UPDATE job_offers SET title=:title, company_name=:company, description=:desc,
                requirements=:req, location=:loc, is_remote=:remote, offer_type=:otype,
                salary_range=:salary, start_date=:sdate, end_date=:edate,
                application_deadline=:deadline, contact_email=:email, external_url=:url,
                is_active=:active, updated_at=NOW()
            WHERE id=:id AND tenant_id=:tid
            RETURNING *
        """), {
            "id": str(offer_id), "tid": tenant_id, "title": offer.title, "company": offer.company_name,
            "desc": offer.description, "req": offer.requirements, "loc": offer.location,
            "remote": offer.is_remote, "otype": offer.offer_type, "salary": offer.salary_range,
            "sdate": offer.start_date or None, "edate": offer.end_date or None,
            "deadline": offer.application_deadline or None, "email": offer.contact_email,
            "url": offer.external_url, "active": offer.is_active,
        }).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Job offer not found")
        db.commit()
        return dict(result)
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating job offer: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update resource. Please check your input and try again.")


@router.delete("/job-offers/{offer_id}/", status_code=204)
def delete_job_offer(
    offer_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    result = db.execute(text("DELETE FROM job_offers WHERE id=:id AND tenant_id=:tid"),
                         {"id": str(offer_id), "tid": tenant_id})
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=404, detail="Job offer not found")
    db.commit()
    return None


@router.put("/job-applications/{application_id}/")
def update_job_application(
    application_id: UUID,
    body: dict,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    status_value = body.get("status")
    if not status_value:
        raise HTTPException(status_code=422, detail="status is required")
    result = db.execute(text("""
        UPDATE job_applications SET status=:status, updated_at=NOW()
        WHERE id=:id AND tenant_id=:tid
        RETURNING id, status
    """), {"id": str(application_id), "tid": tenant_id, "status": status_value}).mappings().first()
    if not result:
        db.rollback()
        raise HTTPException(status_code=404, detail="Application not found")
    db.commit()
    return dict(result)


# --- Career Events (Careers module) ---

class CareerEventIn(BaseModel):
    title: str
    description: Optional[str] = None
    event_type: str = "workshop"
    location: Optional[str] = None
    is_online: bool = False
    meeting_url: Optional[str] = None
    start_datetime: str
    end_datetime: Optional[str] = None
    max_participants: Optional[int] = None
    registration_deadline: Optional[str] = None
    is_active: bool = True


@router.post("/career-events/", status_code=201)
def create_career_event(
    event: CareerEventIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            INSERT INTO career_events (id, tenant_id, title, description, event_type, location,
                                        is_online, meeting_url, start_datetime, end_datetime,
                                        max_participants, registration_deadline, is_active,
                                        created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :title, :desc, :etype, :loc, :online, :url,
                    :start, :end, :maxp, :regdl, :active, NOW(), NOW())
            RETURNING *
        """), {
            "tid": tenant_id, "title": event.title, "desc": event.description,
            "etype": event.event_type, "loc": event.location, "online": event.is_online,
            "url": event.meeting_url, "start": event.start_datetime, "end": event.end_datetime or None,
            "maxp": event.max_participants, "regdl": event.registration_deadline or None,
            "active": event.is_active,
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_CAREER_EVENT", resource_type="CAREER_EVENT", resource_id=str(result["id"]))
        db.commit()
        return dict(result)
    except Exception as e:
        db.rollback()
        logger.error("Error creating career event: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.put("/career-events/{event_id}/")
def update_career_event(
    event_id: UUID,
    event: CareerEventIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            UPDATE career_events SET title=:title, description=:desc, event_type=:etype,
                location=:loc, is_online=:online, meeting_url=:url, start_datetime=:start,
                end_datetime=:end, max_participants=:maxp, registration_deadline=:regdl,
                is_active=:active, updated_at=NOW()
            WHERE id=:id AND tenant_id=:tid
            RETURNING *
        """), {
            "id": str(event_id), "tid": tenant_id, "title": event.title, "desc": event.description,
            "etype": event.event_type, "loc": event.location, "online": event.is_online,
            "url": event.meeting_url, "start": event.start_datetime, "end": event.end_datetime or None,
            "maxp": event.max_participants, "regdl": event.registration_deadline or None,
            "active": event.is_active,
        }).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Career event not found")
        db.commit()
        return dict(result)
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating career event: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update resource. Please check your input and try again.")


@router.delete("/career-events/{event_id}/", status_code=204)
def delete_career_event(
    event_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    result = db.execute(text("DELETE FROM career_events WHERE id=:id AND tenant_id=:tid"),
                         {"id": str(event_id), "tid": tenant_id})
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=404, detail="Career event not found")
    db.commit()
    return None


# --- Alumni Mentors ---

class AlumniMentorIn(BaseModel):
    first_name: str
    last_name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    graduation_year: Optional[int] = None
    current_company: Optional[str] = None
    current_position: Optional[str] = None
    industry: Optional[str] = None
    expertise_areas: Optional[list] = None
    bio: Optional[str] = None
    linkedin_url: Optional[str] = None
    is_available: bool = True
    max_mentees: int = 3


@router.post("/alumni-mentors/", status_code=201)
def create_alumni_mentor(
    mentor: AlumniMentorIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    import json as _json
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            INSERT INTO alumni_mentors (id, tenant_id, first_name, last_name, email, phone,
                                         graduation_year, current_company, current_position, industry,
                                         expertise_areas, bio, linkedin_url, is_available, max_mentees,
                                         created_at, updated_at)
            VALUES (gen_random_uuid(), :tid, :fname, :lname, :email, :phone, :gyear, :company,
                    :position, :industry, :expertise, :bio, :linkedin, :available, :maxm, NOW(), NOW())
            RETURNING *
        """), {
            "tid": tenant_id, "fname": mentor.first_name, "lname": mentor.last_name,
            "email": mentor.email, "phone": mentor.phone, "gyear": mentor.graduation_year,
            "company": mentor.current_company, "position": mentor.current_position,
            "industry": mentor.industry,
            "expertise": _json.dumps(mentor.expertise_areas or []),
            "bio": mentor.bio, "linkedin": mentor.linkedin_url,
            "available": mentor.is_available, "maxm": mentor.max_mentees,
        }).mappings().first()
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
                  action="CREATE_ALUMNI_MENTOR", resource_type="ALUMNI_MENTOR", resource_id=str(result["id"]))
        db.commit()
        return dict(result)
    except Exception as e:
        db.rollback()
        logger.error("Error creating alumni mentor: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to create resource. Please check your input and try again.")


@router.put("/alumni-mentors/{mentor_id}/")
def update_alumni_mentor(
    mentor_id: UUID,
    mentor: AlumniMentorIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    import json as _json
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        result = db.execute(text("""
            UPDATE alumni_mentors SET first_name=:fname, last_name=:lname, email=:email,
                phone=:phone, graduation_year=:gyear, current_company=:company,
                current_position=:position, industry=:industry, expertise_areas=:expertise,
                bio=:bio, linkedin_url=:linkedin, is_available=:available, max_mentees=:maxm,
                updated_at=NOW()
            WHERE id=:id AND tenant_id=:tid
            RETURNING *
        """), {
            "id": str(mentor_id), "tid": tenant_id, "fname": mentor.first_name, "lname": mentor.last_name,
            "email": mentor.email, "phone": mentor.phone, "gyear": mentor.graduation_year,
            "company": mentor.current_company, "position": mentor.current_position,
            "industry": mentor.industry,
            "expertise": _json.dumps(mentor.expertise_areas or []),
            "bio": mentor.bio, "linkedin": mentor.linkedin_url,
            "available": mentor.is_available, "maxm": mentor.max_mentees,
        }).mappings().first()
        if not result:
            raise HTTPException(status_code=404, detail="Mentor not found")
        db.commit()
        return dict(result)
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating alumni mentor: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to update resource. Please check your input and try again.")


@router.delete("/alumni-mentors/{mentor_id}/", status_code=204)
def delete_alumni_mentor(
    mentor_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    result = db.execute(text("DELETE FROM alumni_mentors WHERE id=:id AND tenant_id=:tid"),
                         {"id": str(mentor_id), "tid": tenant_id})
    if result.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=404, detail="Mentor not found")
    db.commit()
    return None


# --- Alumni Document Requests (admin management) ---
# Distinct from alumni.py's self-service routes (scoped to alumni_id =
# current user) — these are tenant-wide, for staff processing requests
# submitted by any alumnus.

_REQUEST_UPDATABLE_COLUMNS = {"status", "validation_notes"}


@router.put("/alumni-document-requests/{request_id}/")
def admin_update_document_request(
    request_id: UUID,
    body: dict,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    updates = {k: v for k, v in body.items() if k in _REQUEST_UPDATABLE_COLUMNS}
    if not updates:
        raise HTTPException(status_code=422, detail="No updatable fields provided")
    set_clause = ", ".join(f"{col}=:{col}" for col in updates)
    params = {**updates, "id": str(request_id), "tid": tenant_id}
    result = db.execute(text(f"""
        UPDATE alumni_document_requests SET {set_clause}, updated_at=NOW()
        WHERE id=:id AND tenant_id=:tid
        RETURNING *
    """), params).mappings().first()
    if not result:
        db.rollback()
        raise HTTPException(status_code=404, detail="Request not found")
    db.commit()
    return dict(result)


class RequestHistoryIn(BaseModel):
    request_id: str
    action: str
    previous_status: Optional[str] = None
    new_status: Optional[str] = None
    performed_by: Optional[str] = None
    notes: Optional[str] = None


@router.post("/alumni-request-history/", status_code=201)
def create_request_history_entry(
    entry: RequestHistoryIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    # Ensure the request belongs to this tenant before logging against it.
    owner = db.execute(text("""
        SELECT id FROM alumni_document_requests WHERE id=:id AND tenant_id=:tid
    """), {"id": entry.request_id, "tid": tenant_id}).fetchone()
    if not owner:
        raise HTTPException(status_code=404, detail="Request not found")
    result = db.execute(text("""
        INSERT INTO alumni_request_history (id, request_id, action, new_status, performed_by, notes, created_at)
        VALUES (gen_random_uuid(), :rid, :action, :status, :performer, :notes, NOW())
        RETURNING *
    """), {
        "rid": entry.request_id, "action": entry.action, "status": entry.new_status,
        "performer": entry.performed_by or current_user.get("id"), "notes": entry.notes,
    }).mappings().first()
    db.commit()
    return dict(result)
