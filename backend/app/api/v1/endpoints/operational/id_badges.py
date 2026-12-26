"""Badges du personnel et des visiteurs, et vérification d'un badge (P15-L5).

Les cartes d'élèves gardent leurs routes (`/school-life/student-cards/`). Ici :
- personnel : `hr_directory:read` / `hr_directory:write` (l'annuaire du personnel) ;
- visiteurs et vérification : `students:write`, comme l'émission des cartes d'élèves.

Le code imprimé est opaque et révocable. Il n'est jamais écrit dans le journal d'audit.
Un compte restreint à des cycles n'a pas accès à ces routes (famille DENY de `cycle_routes`).
"""
import secrets
from datetime import date
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.models.employee import Employee
from app.models.id_badge import IdBadge
from app.models.student import Student, StudentStatus
from app.services import id_badges as badges
from app.utils.audit import log_audit

router = APIRouter()

MAX_STAFF_PER_REQUEST = 200
StaffCategory = Literal["TEACHER", "ADMIN", "SECURITY"]


def _new_uid(prefix: str) -> str:
    return prefix + secrets.token_hex(10).upper()


def _commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ce badge vient d'être modifié, veuillez réessayer")


# --- Personnel ---------------------------------------------------------------

class StaffIssueBody(BaseModel):
    employee_ids: List[UUID] = Field(..., min_length=1, max_length=MAX_STAFF_PER_REQUEST)
    category: StaffCategory = "ADMIN"
    # True : nouveau code, l'ancienne carte cesse de fonctionner.
    reissue: bool = False


class BadgeEndBody(BaseModel):
    status: Literal["LOST", "REVOKED"] = "REVOKED"
    reason: Optional[str] = Field(None, max_length=200)


def _staff_row(employee: Employee, badge: Optional[IdBadge]) -> dict:
    """Uniquement ce qui sert à la carte : ni coordonnées, ni données bancaires."""
    return {
        "employee_id": str(employee.id),
        "first_name": employee.first_name,
        "last_name": employee.last_name,
        "employee_number": employee.employee_number,
        "job_title": employee.job_title,
        "badge_id": str(badge.id) if badge else None,
        "card_uid": badge.card_uid if badge else None,
        "category": badge.category if badge else None,
        "expires_on": badge.expires_on.isoformat() if badge and badge.expires_on else None,
        "expired": badges.is_expired(badge),
    }


def _active_staff_badges(db: Session, tenant_id: str, employee_ids: list) -> dict:
    rows = db.query(IdBadge).filter(
        IdBadge.tenant_id == tenant_id, IdBadge.holder_type == "STAFF", IdBadge.status == "ACTIVE",
        IdBadge.employee_id.in_(employee_ids),
    ).all() if employee_ids else []
    return {str(b.employee_id): b for b in rows}


@router.get("/staff/")
def list_staff_badges(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:read")),
):
    """Personnel actif de l'établissement, avec son badge en cours s'il en a un."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    employees = (
        db.query(Employee).filter(Employee.tenant_id == tenant_id, Employee.is_active.is_(True))
        .order_by(Employee.last_name, Employee.first_name, Employee.id).offset(skip).limit(limit).all()
    )
    active = _active_staff_badges(db, tenant_id, [e.id for e in employees])
    return [_staff_row(e, active.get(str(e.id))) for e in employees]


@router.post("/staff/issue/")
def issue_staff_badges(
    request: Request,
    body: StaffIssueBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:write")),
):
    """Émet (ou réémet) le badge d'un ou plusieurs employés actifs. Tout ou rien."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    wanted = {str(i) for i in body.employee_ids}
    employees = db.query(Employee).filter(
        Employee.tenant_id == tenant_id, Employee.id.in_(list(wanted)), Employee.is_active.is_(True),
    ).all()
    if len(employees) != len(wanted):
        raise HTTPException(status_code=404, detail="Employé introuvable ou inactif dans cet établissement")

    user_id = current_user.get("id")
    active = _active_staff_badges(db, tenant_id, [e.id for e in employees])
    year = badges.current_year(db, tenant_id)
    changed = []
    for employee in employees:
        current = active.get(str(employee.id))
        # Un badge expiré est renouvelé sans avoir à demander une réémission.
        if current and not body.reissue and not badges.is_expired(current):
            continue
        if current:
            expired = badges.is_expired(current)
            badges.end_badge(db, current, status="EXPIRED" if expired else "REPLACED",
                             reason="renouvellement" if expired else "réémission", user_id=user_id)
        badge = IdBadge(
            tenant_id=tenant_id, holder_type="STAFF", employee_id=str(employee.id), category=body.category,
            card_uid=_new_uid("SP-"), status="ACTIVE", academic_year_id=str(year.id) if year else None,
            issued_at=badges._now(), expires_on=year.end_date if year else None, issued_by_user_id=user_id,
        )
        db.add(badge)
        active[str(employee.id)] = badge
        changed.append(str(employee.id))
    log_audit(db, user_id=user_id, tenant_id=tenant_id,
              action="STAFF_BADGE_REISSUED" if body.reissue else "STAFF_BADGE_ISSUED",
              resource_type="EMPLOYEE", resource_id=None,
              details={"count": len(changed), "employee_ids": changed, "category": body.category})
    _commit_or_conflict(db)
    return {"changed": len(changed), "badges": [_staff_row(e, active.get(str(e.id))) for e in employees]}


@router.post("/staff/{employee_id}/end/")
def end_staff_badge(
    request: Request,
    employee_id: UUID,
    body: BadgeEndBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("hr_directory:write")),
):
    """Déclare perdu ou révoque le badge en cours d'un employé."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    employee = db.query(Employee).filter(Employee.tenant_id == tenant_id, Employee.id == str(employee_id)).first()
    if not employee:
        raise HTTPException(status_code=404, detail="Employé introuvable")
    badge = _active_staff_badges(db, tenant_id, [employee.id]).get(str(employee.id))
    if not badge:
        raise HTTPException(status_code=409, detail="Cet employé n'a pas de badge en cours")
    badges.end_badge(db, badge, status=body.status, reason=body.reason, user_id=current_user.get("id"))
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action=f"STAFF_BADGE_{body.status}",
              resource_type="EMPLOYEE", resource_id=str(employee_id), details={"badge_id": str(badge.id)})
    db.commit()
    return _staff_row(employee, None)


# --- Visiteurs ---------------------------------------------------------------

class VisitorBody(BaseModel):
    visitor_name: str = Field(..., max_length=150)
    visitor_company: Optional[str] = Field(None, max_length=150)
    visitor_host: Optional[str] = Field(None, max_length=150)

    @field_validator("visitor_name", "visitor_company", "visitor_host")
    @classmethod
    def _strip(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None

    @field_validator("visitor_name")
    @classmethod
    def _required(cls, value: Optional[str]) -> str:
        if not value:
            raise ValueError("Nom du visiteur obligatoire")
        return value


def _visitor_row(badge: IdBadge) -> dict:
    return {
        "badge_id": str(badge.id),
        "visitor_name": badge.visitor_name,
        "visitor_company": badge.visitor_company,
        "visitor_host": badge.visitor_host,
        "card_uid": badge.card_uid,
        "status": "EXPIRED" if badge.status == "ACTIVE" and badges.is_expired(badge) else badge.status,
        "issued_at": badge.issued_at.isoformat() if badge.issued_at else None,
        "expires_on": badge.expires_on.isoformat(),
        "ended_at": badge.ended_at.isoformat() if badge.ended_at else None,
    }


@router.get("/visitors/")
def list_visitor_badges(
    request: Request,
    day: Optional[date] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Badges visiteurs d'une journée (aujourd'hui par défaut), le plus récent d'abord."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = (
        db.query(IdBadge)
        .filter(IdBadge.tenant_id == tenant_id, IdBadge.holder_type == "VISITOR",
                IdBadge.expires_on == (day or date.today()))
        .order_by(IdBadge.issued_at.desc(), IdBadge.id.desc()).offset(skip).limit(limit).all()
    )
    return [_visitor_row(b) for b in rows]


@router.post("/visitors/", status_code=201)
def create_visitor_badge(
    request: Request,
    body: VisitorBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Badge visiteur temporaire : valable le jour même seulement, la date n'est pas choisie par le client."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    badge = IdBadge(
        tenant_id=tenant_id, holder_type="VISITOR", visitor_name=body.visitor_name,
        visitor_company=body.visitor_company, visitor_host=body.visitor_host, card_uid=_new_uid("SV-"),
        status="ACTIVE", issued_at=badges._now(), expires_on=date.today(), issued_by_user_id=current_user.get("id"),
    )
    db.add(badge)
    db.flush()
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="VISITOR_BADGE_ISSUED",
              resource_type="ID_BADGE", resource_id=str(badge.id), details={})
    _commit_or_conflict(db)
    return _visitor_row(badge)


@router.post("/visitors/{badge_id}/end/")
def end_visitor_badge(
    request: Request,
    badge_id: UUID,
    body: BadgeEndBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Départ du visiteur (badge rendu) ou badge perdu."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    badge = db.query(IdBadge).filter(
        IdBadge.tenant_id == tenant_id, IdBadge.id == str(badge_id), IdBadge.holder_type == "VISITOR").first()
    if not badge:
        raise HTTPException(status_code=404, detail="Badge visiteur introuvable")
    if badge.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Ce badge n'est plus actif")
    badges.end_badge(db, badge, status=body.status, reason=body.reason, user_id=current_user.get("id"))
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action=f"VISITOR_BADGE_{body.status}",
              resource_type="ID_BADGE", resource_id=str(badge.id), details={})
    db.commit()
    return _visitor_row(badge)


# --- Vérification ------------------------------------------------------------

class VerifyBody(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)


@router.post("/verify/")
def verify_badge(
    request: Request,
    body: VerifyBody,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("students:write")),
):
    """Contrôle visuel : à qui est ce badge, et est-il valable ? N'enregistre aucun passage.

    POST et non GET : le code ne doit pas apparaître dans les journaux d'accès.
    Badge inconnu ou d'un autre établissement : même réponse 404.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    code = body.code.strip()
    badge = db.query(IdBadge).filter(IdBadge.tenant_id == tenant_id, IdBadge.card_uid == code).first()
    holder_type, name, detail, status, holder_active = None, None, None, None, True
    photo_url = None  # le personnel et les visiteurs n'ont pas de photo enregistrée
    if badge is not None:
        holder_type = badge.holder_type
        status = "EXPIRED" if badge.status == "ACTIVE" and badges.is_expired(badge) else badge.status
    student_query = db.query(Student).filter(Student.tenant_id == tenant_id)
    if holder_type == "VISITOR":
        name, detail = badge.visitor_name, badge.visitor_host
    elif holder_type == "STAFF":
        employee = db.query(Employee).filter(Employee.tenant_id == tenant_id, Employee.id == badge.employee_id).first()
        name, detail = f"{employee.first_name} {employee.last_name}", employee.job_title
        holder_active = bool(employee.is_active)
    else:
        # Carte d'élève ; sans ligne d'historique si le code a été saisi à la création de la fiche.
        student = student_query.filter(
            Student.id == badge.student_id if badge is not None else Student.card_uid == code).first()
        if student is not None:
            holder_type, status = "STUDENT", status or "ACTIVE"
            name, detail = f"{student.first_name} {student.last_name}", student.registration_number
            holder_active = student.status == StudentStatus.ACTIVE
            photo_url = student.photo_url

    valid = status == "ACTIVE" and holder_active
    if not valid:
        reason = "unknown" if status is None else (status.lower() if status != "ACTIVE" else "holder_inactive")
        log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="BADGE_VERIFY_REFUSED",
                  resource_type="ID_BADGE", resource_id=str(badge.id) if badge else None,
                  details={"reason": reason}, severity="WARNING")
        db.commit()
    if status is None:
        raise HTTPException(status_code=404, detail="Badge inconnu")
    return {
        "valid": valid,
        "status": status if holder_active or status != "ACTIVE" else "HOLDER_INACTIVE",
        "holder_type": holder_type,
        "category": badge.category if badge else None,
        "name": name,
        "detail": detail,
        "photo_url": photo_url,
        "expires_on": badge.expires_on.isoformat() if badge and badge.expires_on else None,
    }
