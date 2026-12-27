"""Capacités et services d'un établissement — SUPER_ADMIN uniquement.

GET   /platform/tenants/{tenant_id}/capacity/
PATCH /platform/tenants/{tenant_id}/capacity/
"""
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.api.v1.endpoints.core.platform import _require_super_admin
from app.core.config import settings as app_settings
from app.core.database import get_db
from app.core.tenant_resolution import enter_tenant_context_or_404
from app.models.tenant import Tenant
from app.services import capacity
from app.services.groq_service import groq_service
from app.services.plan_catalog import CAPACITY_KEY, QUOTAS_KEY, custom_limits
from app.utils.audit import log_audit

router = APIRouter()

LimitKey = Literal["max_students", "max_teachers", "max_staff", "max_ai_requests"]


class LimitUpdate(BaseModel):
    """``custom=false`` : revenir à l'offre. ``value=null`` : illimité."""
    model_config = ConfigDict(extra="forbid")
    custom: bool
    value: Optional[int] = Field(None, ge=0, le=1_000_000, strict=True)


class CapacityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limits: dict[LimitKey, LimitUpdate] = Field(default_factory=dict)
    ai_enabled: Optional[bool] = None


def _payload(db: Session, tenant: Tenant) -> dict:
    plan, custom, used = capacity.plan_limits(db, tenant), custom_limits(tenant.settings), capacity.usage(db, tenant.id)
    applied = capacity.effective_limits(db, tenant)
    limits = {}
    for key in capacity.LIMIT_KEYS:
        limit = applied[key]
        limits[key] = {"plan": plan[key], "custom": key in custom, "limit": limit, "used": used[key],
                       "reached": limit is not None and used[key] >= limit}
    return {
        "tenant_id": str(tenant.id), "name": tenant.name, "slug": tenant.slug,
        "subscription_plan": tenant.subscription_plan, "subscription_status": tenant.subscription_status,
        "limits": limits,
        "ai_enabled": capacity.ai_enabled(tenant.settings),
        "ai_period": capacity.current_period(),
        "services": capacity.services_status(tenant.settings, app_settings, groq_service.provider_kind),
    }


def _open(db: Session, tenant_id: UUID, *, lock: bool = False) -> Tenant:
    enter_tenant_context_or_404(db, tenant_id)   # compte plateforme : comptages et audit sous la RLS de l'école
    query = db.query(Tenant).filter(Tenant.id == tenant_id)
    tenant = (query.with_for_update().populate_existing() if lock else query).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="Établissement introuvable.")
    return tenant


@router.get("/tenants/{tenant_id}/capacity/")
def get_tenant_capacity(tenant_id: UUID, db: Session = Depends(get_db), _admin: dict = Depends(_require_super_admin)):
    return _payload(db, _open(db, tenant_id))


@router.patch("/tenants/{tenant_id}/capacity/")
def update_tenant_capacity(tenant_id: UUID, body: CapacityUpdate, db: Session = Depends(get_db),
                           current_admin: dict = Depends(_require_super_admin)):
    """Modifie les limites propres à l'école et l'activation de l'IA. Ne supprime jamais de données."""
    tenant = _open(db, tenant_id, lock=True)
    settings = dict(tenant.settings or {})
    own = dict(settings.get(CAPACITY_KEY) or {})
    limits, changes = custom_limits(settings), {}
    for key, update in body.limits.items():
        before = limits.get(key, "offre")
        if update.custom:
            limits[key] = update.value
        else:
            limits.pop(key, None)
        after = limits.get(key, "offre")
        if before != after:
            changes[key] = {"from": "illimité" if before is None else before, "to": "illimité" if after is None else after}
    if body.ai_enabled is not None and body.ai_enabled != capacity.ai_enabled(settings):
        changes["ai_enabled"] = {"from": not body.ai_enabled, "to": body.ai_enabled}
        own["ai_enabled"] = body.ai_enabled
    if not changes:
        return _payload(db, tenant)

    settings[CAPACITY_KEY] = {**own, "limits": limits}
    if "max_students" in changes:
        # Seule la limite d'élèves appliquée change : le stockage garde sa valeur.
        plan_value = capacity.plan_limits(db, tenant)["max_students"]
        settings[QUOTAS_KEY] = {**(settings.get(QUOTAS_KEY) or {}), "max_students": limits.get("max_students", plan_value)}
    tenant.settings = settings
    flag_modified(tenant, "settings")
    log_audit(db, user_id=current_admin.get("id"), tenant_id=str(tenant.id), action="UPDATE_CAPACITY",
              resource_type="TENANT", resource_id=str(tenant.id), details=changes)
    db.commit()
    return _payload(db, _open(db, tenant_id))
