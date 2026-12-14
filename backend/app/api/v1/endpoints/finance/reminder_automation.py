"""Réglage des relances automatiques d'un établissement. Éteintes tant que l'école ne les active pas."""
import uuid
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.models.payment_reminder import PaymentReminderSettings
from app.services.automatic_reminders import DEFAULT_STAGES, preview_week, sms_used
from app.utils.audit import log_audit

router = APIRouter()


def _checked_stages(stages: List[int]) -> List[int]:
    if not 1 <= len(stages) <= 6 or len(set(stages)) != len(stages) or min(stages) < -30 or max(stages) > 90:
        raise ValueError("De 1 à 6 étapes différentes, entre 30 jours avant et 90 jours après l'échéance")
    return sorted(stages)


class ReminderAutomationUpdate(BaseModel):
    enabled: bool
    stages: List[int]
    sms_fallback: bool = False
    sms_monthly_cap: int = Field(0, ge=0, le=100_000)

    @field_validator("stages")
    @classmethod
    def _stages(cls, value: List[int]) -> List[int]:
        return _checked_stages(value)

    @model_validator(mode="after")
    def _cap_required(self):
        if self.sms_fallback and self.sms_monthly_cap == 0:
            raise ValueError("Indiquez un plafond mensuel pour autoriser les SMS")
        return self


def _state(db: Session, tenant_id: str, config: Optional[PaymentReminderSettings], stages: Optional[List[int]] = None) -> dict:
    stages = stages or (list(config.stages) if config else DEFAULT_STAGES)
    active = bool(config and config.enabled)
    return {
        "enabled": active,
        "stages": stages,
        "sms_fallback": bool(config and config.sms_fallback),
        "sms_monthly_cap": config.sms_monthly_cap if config else 0,
        "sms_used_this_month": sms_used(db, tenant_id),
        "activated_on": config.activated_on.isoformat() if active else None,
        "next_days": preview_week(db, tenant_id, stages, date.today(), config.activated_on if active else None),
    }


def _tenant(request: Request, current_user: dict, db: Session) -> str:
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    return str(tenant_id)


@router.get("/")
def read_reminder_automation(
    request: Request,
    stages: Optional[List[int]] = Query(None, description="Étapes à simuler avant enregistrement"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = _tenant(request, current_user, db)
    try:
        simulated = _checked_stages(stages) if stages else None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _state(db, tenant_id, db.get(PaymentReminderSettings, uuid.UUID(tenant_id)), simulated)


@router.put("/")
def update_reminder_automation(
    request: Request,
    body: ReminderAutomationUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = _tenant(request, current_user, db)
    config = db.get(PaymentReminderSettings, uuid.UUID(tenant_id))
    if config is None:
        config = PaymentReminderSettings(tenant_id=uuid.UUID(tenant_id), enabled=False, stages=body.stages)
        db.add(config)
    if body.enabled and not config.enabled:
        # Date posée par le serveur : les étapes antérieures à l'activation ne partent jamais.
        config.activated_on = date.today()
    config.enabled, config.stages = body.enabled, body.stages
    config.sms_fallback, config.sms_monthly_cap = body.sms_fallback, body.sms_monthly_cap
    db.flush()
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="UPDATE_REMINDER_AUTOMATION",
              resource_type="TENANT", resource_id=tenant_id, details=body.model_dump())
    state = _state(db, tenant_id, config)
    db.commit()
    return state
