from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Body, Depends, HTTPException, status, Query, Request, Response
from slowapi import Limiter
from app.core.client_ip import get_client_ip
from sqlalchemy.orm import Session
from sqlalchemy import text, func
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.exc import IntegrityError
from uuid import uuid4, UUID
from datetime import datetime, date
import traceback
import logging
import json
from app.core.config import settings

logger = logging.getLogger(__name__)

# Public, unauthenticated, read-only browsing routes (directory listing,
# landing page, custom pages) — meant to be hit by many anonymous
# prospective-customer visitors, not the 100/minute app-wide default
# (bug found in production 2026-08-22: the annuaire silently fell back to
# hardcoded demo institutions after the real /tenants/public/ list started
# 429ing under completely ordinary browsing traffic — reproduced live).
# Deliberately generous; these routes carry no PII beyond what's already
# published, so there's no meaningful abuse surface to defend by throttling
# harder here.
#
# UPDATE (2026-08-28): the *why* flagged above as a separate investigation
# — proxy IP trust collapsing every visitor onto one shared rate-limit
# bucket behind Render — is now actually fixed at the root, here and on
# every other Limiter in the codebase (see app/core/client_ip.py). This
# limiter still imports the shared, now-correct get_client_ip — the
# generous 300/minute ceiling stays as defense in depth (this route
# genuinely does get hit by many distinct anonymous visitors at once),
# not as a workaround for the bucket-collapsing bug anymore.
public_browsing_limiter = Limiter(key_func=get_client_ip)

from app.core.database import find_user_in_owner_tenant, get_db, reset_tenant_context
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.tenant_resolution import (
    enter_tenant_context_or_404,
    resolve_current_tenant_id,
    resolve_optional_tenant_settings_context,
)
from app.utils.audit import log_audit, log_platform_audit
from app.schemas.tenants import (
    TenantCreate,
    TenantResponse,
    TenantLandingSettings,
    TenantLandingAnnouncement,
    TenantPublicCard,
    TenantPublicFacet,
    TenantPublicFacets,
    TenantPublicStats,
    TenantPublicResponse,
    TenantWithAdminCreate,
    TenantAdminUserCreate,
    validate_tenant_slug,
)
from app.models import Tenant, AcademicYear, Campus, EducationCycle, Level, Subject, User, UserRole
from app.services.plan_catalog import TRIAL_PLAN_SLUG, start_trial
from app.services.academic_rules import (
    DEFAULT_RULES as DEFAULT_ACADEMIC_RULES, MENTION_LABELS, SETTINGS_KEY as ACADEMIC_RULES_KEY,
    InvalidRules as InvalidAcademicRules, validate_rules as validate_academic_rules,
)

router = APIRouter()

@router.post("/", response_model=TenantResponse, status_code=status.HTTP_201_CREATED)
async def create_tenant(
    tenant_in: TenantCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("tenants:write")),
):
    """
    Create a new tenant and initialize default data (academic year, campus, levels, subjects).
    Updates current user's tenant_id and assigns TENANT_ADMIN role.
    """
    try:
        # Check if slug exists
        existing = db.query(Tenant).filter(Tenant.slug == tenant_in.slug).first()
        if existing:
            raise HTTPException(status_code=400, detail="Slug already in use")

        # Determine if this was created via full wizard (which includes levels in payload)
        is_full_wizard = bool(tenant_in.levels)

        # Create Tenant
        logger.info(f"Creating tenant: {tenant_in.name}")
        new_tenant = Tenant(
            name=tenant_in.name,
            slug=tenant_in.slug,
            type=tenant_in.type,
            country=tenant_in.country or "GN",
            currency=tenant_in.currency or "GNF",
            email=tenant_in.email,
            phone=tenant_in.phone,
            address=tenant_in.address,
            website=tenant_in.website,
            is_active=True,
            settings={
                "onboarding_step": 4 if is_full_wizard else 1,
                "onboarding_completed": True if is_full_wizard else False,
                "currency": tenant_in.currency or "GNF",
                "timezone": "Africa/Conakry",
                "locale": "fr-GN",
            }
        )
        start_trial(new_tenant)  # 30 jours, limites Standard (pas d'offre gratuite)
        db.add(new_tenant)
        db.flush() # Get id
        logger.info(f"Tenant created with ID: {new_tenant.id}")
        # The new tenant's default rows (academic year, terms, campus, levels,
        # subjects) are tenant-scoped: write them under its own RLS context
        # (this route is middleware-exempt, so none is set yet).
        enter_tenant_context_or_404(db, new_tenant.id)
        from app.services.education_modules import initialize_new_tenant
        default_cycle = initialize_new_tenant(db, new_tenant, str(current_user["id"]))

        # 1. Create Academic Year
        logger.info("Initializing academic year...")
        ay_start_date = tenant_in.academic_year_start.date() if tenant_in.academic_year_start else None
        ay_end_date = tenant_in.academic_year_end.date() if tenant_in.academic_year_end else None
        
        # Ensure both dates are present or compute defaults
        if not ay_start_date or not ay_end_date:
            current_year = datetime.now().year
            start_month = datetime.now().month
            ay_start = current_year if start_month >= 8 else current_year - 1
            ay_start_date = ay_start_date or datetime(ay_start, 9, 1).date()
            ay_end_date = ay_end_date or datetime(ay_start + 1, 7, 31).date()
        
        academic_year = AcademicYear(
            tenant_id=new_tenant.id,
            name=f"{ay_start_date.year}-{ay_end_date.year}",
            code=f"AY{ay_start_date.year}-{ay_end_date.year}",
            start_date=ay_start_date,
            end_date=ay_end_date,
            is_current=True
        )
        db.add(academic_year)
        db.flush()

        if tenant_in.terms:
            from app.models import Term
            for i, term_data in enumerate(tenant_in.terms):
                st_date = term_data.get("start_date")
                ed_date = term_data.get("end_date")
                
                # Robust date conversion
                if isinstance(st_date, str) and st_date:
                    st_date = datetime.fromisoformat(st_date.split('T')[0]).date()
                if isinstance(ed_date, str) and ed_date:
                    ed_date = datetime.fromisoformat(ed_date.split('T')[0]).date()
                
                if not st_date or not ed_date:
                    continue # Skip terms with missing dates

                term = Term(
                    tenant_id=new_tenant.id,
                    academic_year_id=academic_year.id,
                    name=term_data.get("name", f"Term {i+1}"),
                    start_date=st_date,
                    end_date=ed_date,
                    sequence_number=i + 1
                )
                db.add(term)

        # 2. Create main Campus
        campus = Campus(
            tenant_id=new_tenant.id,
            name="Campus Principal",
            is_main=True,
            address=tenant_in.address,
            phone=tenant_in.phone
        )
        db.add(campus)

        # 3. Create Levels — presets guinéens par type d'établissement
        from app.core.guinea_presets import guinea_levels_for_type
        levels_to_create = tenant_in.levels if tenant_in.levels else guinea_levels_for_type(
            getattr(tenant_in, "type", None)
        )
        for i, lvl_name in enumerate(levels_to_create):
            level = Level(
                tenant_id=new_tenant.id,
                name=lvl_name,
                order_index=i + 1,
                cycle_id=default_cycle.id if default_cycle else None,
            )
            db.add(level)

        # 4. Create default Subjects
        default_subjects = [
            {"name": "Français", "code": "FR", "coefficient": 3},
            {"name": "Mathématiques", "code": "MATH", "coefficient": 3},
            {"name": "Anglais", "code": "ANG", "coefficient": 2}
        ]
        for sub in default_subjects:
            subject = Subject(
                tenant_id=new_tenant.id,
                name=sub["name"],
                code=sub["code"],
                coefficient=sub["coefficient"]
            )
            db.add(subject)

        # 5. Update/Create current user in DB
        # SUPER_ADMIN is a platform-level account (tenant_id=NULL by design —
        # see CLAUDE.md) that can create tenants on behalf of others. It must
        # never be enrolled as TENANT_ADMIN of the tenant it just created, or
        # have its tenant_id reassigned — doing so previously corrupted the
        # real bootstrap SUPER_ADMIN account after repeated tenant creation
        # (tenant_id got overwritten and it accumulated one TENANT_ADMIN role
        # per tenant ever created). This block only applies to the
        # self-service flow (a user with no tenant creates their own school
        # via CreateTenant.tsx / the onboarding wizard).
        is_super_admin_creator = "SUPER_ADMIN" in current_user.get("roles", [])
        user_id_str = current_user.get("id")
        logger.info(f"Processing tenant creator. current_user info: {current_user}")

        if is_super_admin_creator:
            log_audit(
                db,
                user_id=user_id_str,
                tenant_id=new_tenant.id,
                action="CREATE_TENANT",
                resource_type="TENANT",
                resource_id=str(new_tenant.id),
                details={"name": tenant_in.name, "slug": tenant_in.slug, "created_by": "SUPER_ADMIN"},
            )
            db.commit()
            db.refresh(new_tenant)
            return new_tenant

        user_id = None
        if user_id_str:
            try:
                # JWT tokens contain UUID strings.
                # If it's not a valid UUID, searching by ID will crash Postgres on UUID columns.
                user_id = UUID(user_id_str)
            except (ValueError, TypeError, AttributeError):
                logger.warning("user_id_str '%s' is not a valid UUID.", user_id_str)
                user_id = None

        if not user_id_str:
            user_db = None
        elif user_id:
            user_db = db.query(User).filter(User.id == user_id).first()
        else:
            user_db = db.query(User).filter(User.username == user_id_str).first()

        if not user_db:
            # First login user might not be in DB yet
            user_db = User(
                id=user_id,
                email=current_user.get("email"),
                username=current_user.get("username") or current_user.get("email") or f"user_{user_id_str[:8]}",
                first_name=current_user.get("first_name", ""),
                last_name=current_user.get("last_name", ""),
                tenant_id=new_tenant.id,
                is_active=True
            )
            db.add(user_db)
        else:
            user_db.tenant_id = new_tenant.id

        db.flush() # Ensure user_db has an ID before checking or assigning roles

        # Always ensure TENANT_ADMIN role for the creator
        # Check if role already exists for this tenant using the database UUID
        role_exists = db.query(UserRole).filter(
            UserRole.user_id == user_db.id,
            UserRole.tenant_id == new_tenant.id,
            UserRole.role == "TENANT_ADMIN"
        ).first()

        if not role_exists:
            role = UserRole(
                user_id=user_db.id,
                tenant_id=new_tenant.id,
                role="TENANT_ADMIN"
            )
            db.add(role)

        # log_audit() before the commit — it only flushes internally
        # (see app/utils/audit.py), so calling it after db.commit() would
        # write the audit row into a transaction nothing ever commits,
        # silently losing it once this request's session closes.
        log_audit(
            db,
            user_id=user_id_str,
            tenant_id=new_tenant.id,
            action="CREATE_TENANT",
            resource_type="TENANT",
            resource_id=str(new_tenant.id),
            details={"name": new_tenant.name, "slug": new_tenant.slug}
        )

        db.commit()
        db.refresh(new_tenant)

        return new_tenant
    except Exception as e:
        error_traceback = traceback.format_exc()
        logger.error("Error creating tenant: %s", e)
        logger.error(error_traceback)
        db.rollback()
        
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail="Erreur interne lors de la création du tenant")

@router.get("/", response_model=List[TenantResponse])
async def list_tenants(
    response: Response,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("tenants:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1),
):
    """List all tenants (Super Admin only usually)."""
    # require_permission check is already checking if user has tenants:read
    # For now, let's just returns all active tenants
    query = db.query(Tenant).filter(Tenant.is_active == True).order_by(Tenant.name)

    # response_model is a plain list, so the total always goes in a header
    # instead of wrapping the body — a dict body here used to violate
    # response_model and crash with a 500 (audit P0).
    total = query.count()
    response.headers["X-Total-Count"] = str(total)

    if page_size >= 100:
        # Default behaviour: return ALL results as a plain list (backward-compatible)
        return query.all()

    # Explicit pagination requested (page_size < 100)
    offset = (page - 1) * page_size
    return query.offset(offset).limit(page_size).all()

# SECURITY (institutional-readiness audit, 2026-09): tenant.settings is a
# single flat JSON blob shared by every settings screen — it also holds
# real third-party credentials (payment gateway API keys, SMTP password,
# WhatsApp Cloud API tokens...), read directly from it by
# app/services/payment_gateways.py, app/services/notifications.py, and
# app/api/v1/endpoints/operational/parents.py. GET /tenants/INFOS/ below
# had no permission check at all (only get_current_user) and returned
# tenant.settings completely unfiltered, so ANY authenticated user of the
# tenant — STUDENT, PARENT, TEACHER — could read those secrets back
# verbatim. Moved here (was originally defined further down, next to its
# sole prior user get_tenant_settings) and reused by both endpoints so
# every route returning tenant.settings applies the same redaction.
_TENANT_SETTINGS_SECRET_KEYS = {
    "cinetPayApiKey", "cinetPaySecretKey", "paytechApiKey", "paytechSecretKey",
    "waveApiKey", "waveWebhookSecret",
    "orangeMoneyClientId", "orangeMoneyClientSecret", "orangeMoneyMerchantKey",
    "smtpPass", "resendApiKey",
    "whatsappAccessToken", "whatsappVerifyToken", "whatsappAppSecret",
    "oneSignalApiKey", "androidSmsGatewayToken", "africastalkingApiKey",
}


def _settings_visible_to(current_user: dict, raw_settings) -> dict:
    """Copie de ``tenant.settings`` sans les secrets pour quiconque n'a pas
    ``settings:write``. Toute route qui renvoie ``tenant.settings`` à un
    compte de l'établissement doit passer par ici (TENANT-SECRETS-03)."""
    visible = dict(raw_settings or {})
    if not user_has_permission(current_user, "settings:write"):
        for key in _TENANT_SETTINGS_SECRET_KEYS:
            visible.pop(key, None)
    return visible


@router.get("/INFOS/", response_model=dict)
async def get_tenant_infos(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """GET /tenants/INFOS/ — returns current tenant info as a flat dict.

    This endpoint is used by the QuickEnrollmentDialog and other frontend
    components that need tenant metadata (name, settings, etc.).
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    tenant_settings = _settings_visible_to(current_user, tenant.settings)

    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "slug": tenant.slug,
        "type": tenant.type,
        "email": tenant.email,
        "phone": tenant.phone,
        "address": tenant.address,
        "website": tenant.website,
        "country": tenant.country,
        "currency": tenant.currency,
        "is_active": tenant.is_active,
        "settings": tenant_settings,
        "created_at": tenant.created_at.isoformat() if tenant.created_at else None,
        "updated_at": tenant.updated_at.isoformat() if tenant.updated_at else None,
    }


@router.get("/slug/{slug}/", response_model=TenantPublicResponse)
async def get_tenant_by_slug(
    slug: str,
    db: Session = Depends(get_db),
):
    """Public endpoint to fetch safe tenant landing data by slug.

    Unauthenticated — must never return tenant.settings (security config,
    MEN Guinée compliance data, director signature URLs, etc. all live in
    that JSON blob). Reuses the same safe projection as /public/{slug}/.
    """
    tenant = db.query(Tenant).filter(
        Tenant.slug == slug,
        Tenant.is_active == True,
    ).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return _build_public_response(tenant, db)

@router.get("/settings/")
async def get_tenant_settings(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Retrieve settings for the current tenant.

    Returns empty dict for SUPER_ADMIN users who have no tenant context —
    the frontend SettingsProvider will merge these with DEFAULT_SETTINGS.
    """
    tid_uuid = resolve_optional_tenant_settings_context(request, current_user, db)
    if tid_uuid is None:
        return {}

    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()
    return _settings_visible_to(current_user, tenant.settings)

@router.patch("/settings/")
async def update_tenant_settings(
    settings_update: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write"))
):
    """Update settings for the current tenant."""
    # SECURITY FIX (institutional-readiness audit, 2026-09, 9th sweep):
    # this endpoint accepts an arbitrary Dict[str, Any] and merges it into
    # tenant.settings with zero validation — TenantLandingSettings's own
    # protocol check on facebook/instagram/twitter/youtube/*_url (schemas/
    # tenants.py) only ever runs on the READ side (_build_public_response
    # rebuilds TenantLandingSettings(**landing_raw)), so a malicious
    # "javascript:..." value written here was never rejected at the actual
    # point of entry. Validate the landing sub-object's social links here
    # too, so the write itself is rejected (422) rather than silently
    # storing the payload and only catching it — by blanking the whole
    # landing object — the next time it's read back.
    # Les règles académiques s'appliquent aux bulletins : elles ne passent que
    # par leur route dédiée, qui les valide (PUT /settings/academic-rules/).
    if ACADEMIC_RULES_KEY in settings_update:
        raise HTTPException(status_code=422, detail="Utiliser /tenants/settings/academic-rules/ pour les règles académiques")
    from app.services.lmd_validation import SETTINGS_KEY as LMD_VALIDATION_SETTINGS_KEY
    if LMD_VALIDATION_SETTINGS_KEY in settings_update:
        raise HTTPException(status_code=422, detail="Utiliser /teaching-units/validation-rules/ pour les règles LMD")
    landing_update = settings_update.get("landing")
    if isinstance(landing_update, dict):
        try:
            TenantLandingSettings(**landing_update)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    # middleware-exempt route: no RLS context yet — without it the audit_logs
    # row below is refused by RLS and log_audit() silently drops it.
    tenant_id = enter_tenant_context_or_404(db, tid_uuid)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    current_settings = tenant.settings or {}
    from app.services.public_page_versions import keep_protected_settings
    updated_settings = keep_protected_settings(current_settings, {**current_settings, **settings_update})
    tenant.settings = updated_settings
    tenant.updated_at = datetime.now()
    flag_modified(tenant, 'settings')

    # log_audit() before the commit — it only flushes internally, so
    # calling it after db.commit() would write the audit row into a
    # transaction nothing ever commits, silently losing it.
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE_SETTINGS",
        resource_type="TENANT",
        resource_id=tenant_id,
        details=settings_update
    )

    db.commit()
    db.refresh(tenant)

    return updated_settings


# ─── Règles académiques (moyenne de passage, mentions) — 2026-11-04 ───────────
# La page « Règles académiques » appelait ces routes, qui n'existaient pas : rien
# n'était enregistré, et les seuils étaient écrits en dur dans les bulletins.
# Désormais appliqués par services/academic_rules.py (bulletins, relevés).

class AcademicRulesBody(BaseModel):
    # null = valeurs par défaut (10/20 ; mentions 12, 14, 16, 18).
    default: Optional[Dict[str, Any]] = None
    # null/absent preserves cycle rules for backward-compatible clients;
    # an explicit empty object removes all cycle-specific overrides.
    cycles: Optional[Dict[str, Dict[str, Any]]] = None
    # level_id → règles propres à ce niveau.
    levels: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


def _academic_rules_response(db: Session, tenant: Tenant) -> dict:
    stored = (tenant.settings or {}).get(ACADEMIC_RULES_KEY) or {}
    cycle_rows = db.query(EducationCycle).filter(
        EducationCycle.tenant_id == tenant.id,
    ).order_by(EducationCycle.order_index, EducationCycle.name).all()
    cycles = {str(c.id): c for c in cycle_rows}
    level_rows = db.query(Level).filter(
        Level.tenant_id == tenant.id,
    ).order_by(Level.order_index, Level.name).all()
    levels = {str(l.id): l for l in level_rows}
    return {
        "defaults": DEFAULT_ACADEMIC_RULES,
        "mention_labels": list(MENTION_LABELS),
        "default": stored.get("default"),
        "cycles": [
            {
                "cycle_id": cid,
                "cycle_name": cycles[cid].name,
                "cycle_code": cycles[cid].code,
                "is_active": cycles[cid].is_active,
                "rules": rules,
            }
            for cid, rules in (stored.get("cycles") or {}).items() if cid in cycles
        ],
        "levels": [
            {"level_id": lid, "level_name": levels[lid].name, "rules": rules}
            for lid, rules in (stored.get("levels") or {}).items() if lid in levels
        ],
        "available_cycles": [
            {"id": str(c.id), "code": c.code, "name": c.name, "is_active": c.is_active}
            for c in cycle_rows
        ],
        "available_levels": [
            {"id": str(level.id), "name": level.name, "cycle_id": str(level.cycle_id) if level.cycle_id else None}
            for level in level_rows
        ],
    }


@router.get("/settings/academic-rules/")
def get_academic_rules(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    enter_tenant_context_or_404(db, tid_uuid)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement introuvable")
    return _academic_rules_response(db, tenant)


@router.put("/settings/academic-rules/")
def update_academic_rules(
    body: AcademicRulesBody,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant_id = enter_tenant_context_or_404(db, tid_uuid)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement introuvable")
    try:
        default = validate_academic_rules(body.default) if body.default is not None else None
        cycles: dict = dict(((tenant.settings or {}).get(ACADEMIC_RULES_KEY) or {}).get("cycles") or {})
        if body.cycles is not None:
            cycles = {}
            own_cycles = {str(c.id) for c in db.query(EducationCycle.id).filter(EducationCycle.tenant_id == tenant.id)}
            for cycle_id, raw in body.cycles.items():
                try:
                    key = str(UUID(str(cycle_id)))
                except ValueError:
                    raise HTTPException(status_code=400, detail="Cycle invalide")
                if key not in own_cycles:
                    raise HTTPException(status_code=404, detail="Cycle introuvable")
                cycles[key] = validate_academic_rules(raw)
        levels: dict = {}
        if body.levels:
            own = {str(l.id) for l in db.query(Level.id).filter(Level.tenant_id == tenant.id)}
            for level_id, raw in body.levels.items():
                try:
                    key = str(UUID(str(level_id)))
                except ValueError:
                    raise HTTPException(status_code=400, detail="Niveau invalide")
                if key not in own:  # anti-IDOR : un niveau d'un autre établissement
                    raise HTTPException(status_code=404, detail="Niveau introuvable")
                levels[key] = validate_academic_rules(raw)
    except InvalidAcademicRules as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    new_value = {"default": default, "cycles": cycles, "levels": levels}
    tenant.settings = {**(tenant.settings or {}), ACADEMIC_RULES_KEY: new_value}
    tenant.updated_at = datetime.now()
    flag_modified(tenant, "settings")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="UPDATE_ACADEMIC_RULES", resource_type="TENANT", resource_id=tenant_id,
              details=new_value)
    db.commit()
    db.refresh(tenant)
    return _academic_rules_response(db, tenant)


@router.get("/security-settings/")
async def get_security_settings(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read"))
):
    """
    Retrieve security settings for the current tenant.
    Stored as settings.security in the tenant JSON column.
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    tenant_settings = tenant.settings or {}
    # Return security sub-section with sensible defaults
    return tenant_settings.get("security", {
        "password_min_length": 8,
        "password_require_uppercase": True,
        "password_require_numbers": True,
        "password_require_symbols": False,
        "session_timeout_minutes": 480,
        "max_login_attempts": 5,
        "two_factor_required": False,
        "ip_whitelist_enabled": False,
        "ip_whitelist": [],
    })


@router.patch("/security-settings/")
async def update_security_settings(
    security_update: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write"))
):
    """
    Update security settings for the current tenant.
    Merges into settings.security sub-key.
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    # middleware-exempt route: no RLS context yet — without it the audit_logs
    # row below is refused by RLS and log_audit() silently drops it.
    tenant_id = enter_tenant_context_or_404(db, tid_uuid)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    current_settings = tenant.settings or {}
    current_security = current_settings.get("security", {})
    updated_security = {**current_security, **security_update}
    updated_settings = {**current_settings, "security": updated_security}

    tenant.settings = updated_settings
    tenant.updated_at = datetime.now()
    flag_modified(tenant, 'settings')

    # log_audit() before the commit — it only flushes internally, so
    # calling it after db.commit() would write the audit row into a
    # transaction nothing ever commits, silently losing it.
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE_SECURITY_SETTINGS",
        resource_type="TENANT",
        resource_id=tenant_id,
        details=security_update
    )

    db.commit()

    return updated_security


def _public_directory_query(db: Session):
    """Établissements visibles dans l'annuaire public : actifs seulement."""
    return db.query(Tenant).filter(Tenant.is_active == True)  # noqa: E712


def _normalized_filter(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value.lower() if value else None


@router.get("/public/facets/", response_model=TenantPublicFacets)
@public_browsing_limiter.limit("300/minute")
async def public_directory_facets(
    request: Request,
    db: Session = Depends(get_db),
):
    """Annuaires (2026-11-25) : types, régions, préfectures et villes présents dans l'annuaire
    (établissements actifs), avec leur nombre — pour les listes de filtres. Aucune donnée privée."""
    def facet(column) -> List[TenantPublicFacet]:
        rows = (
            _public_directory_query(db)
            .with_entities(column, func.count(Tenant.id))
            .filter(column.isnot(None), func.trim(column) != "")
            .group_by(column)
            .order_by(column)
            .all()
        )
        return [TenantPublicFacet(value=value, count=count) for value, count in rows]

    return TenantPublicFacets(
        types=facet(Tenant.type), regions=facet(Tenant.region),
        prefectures=facet(Tenant.prefecture), cities=facet(Tenant.city),
    )


@router.get("/public/", response_model=List[TenantPublicCard])
@public_browsing_limiter.limit("300/minute")
async def list_public_tenants(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1),
    # Plafond (lot durcissement du site public, 2026-11-25) : aucune taille arbitraire.
    page_size: int = Query(100, ge=1, le=200),
    # Annuaires (2026-11-25) : filtres facultatifs, combinables ; sans filtre, réponse inchangée.
    q: Optional[str] = Query(None, max_length=100),
    type: Optional[str] = Query(None, max_length=50),
    region: Optional[str] = Query(None, max_length=100),
    prefecture: Optional[str] = Query(None, max_length=100),
    city: Optional[str] = Query(None, max_length=255),
):
    """Public directory listing — returns all active tenants as lightweight cards."""
    query = _public_directory_query(db)
    search = _normalized_filter(q)
    if search:
        query = query.filter(func.lower(Tenant.name).contains(search, autoescape=True))
    for column, value in ((Tenant.type, type), (Tenant.region, region),
                          (Tenant.prefecture, prefecture), (Tenant.city, city)):
        wanted = _normalized_filter(value)
        if wanted:
            query = query.filter(func.lower(func.trim(column)) == wanted)
    query = query.order_by(Tenant.name)

    # response_model is a plain list, so the total always goes in a header
    # instead of wrapping the body — a dict body here used to violate
    # response_model and crash with a 500 (audit P0: GET /tenants/public/
    # ?page_size=10 -> 500 ResponseValidationError).
    total = query.count()
    response.headers["X-Total-Count"] = str(total)

    if page_size >= 100:
        # Default behaviour: return ALL results as a plain list (backward-compatible)
        tenants = query.all()
    else:
        # Explicit pagination requested (page_size < 100)
        offset = (page - 1) * page_size
        tenants = query.offset(offset).limit(page_size).all()

    cards: List[TenantPublicCard] = []
    for t in tenants:
        landing_raw = (t.settings or {}).get("landing", {}) if isinstance(t.settings, dict) else {}
        cards.append(
            TenantPublicCard(
                id=t.id,
                name=t.name,
                slug=t.slug,
                type=t.type,
                address=t.address,
                # SECURITY (P1, national audit): t.email is a copy of the
                # registering admin's personal account email, not a public
                # contact — never surface it here. Only the explicitly
                # published landing.contact_email is allowed.
                email=landing_raw.get("contact_email"),
                website=t.website,
                logo_url=landing_raw.get("logo_url"),
                description=landing_raw.get("description"),
                primary_color=landing_raw.get("primary_color", "#1e3a5f"),
                city=t.city,
                region=t.region,
                prefecture=t.prefecture,
                created_at=t.created_at,
            )
        )

    return cards


def _public_offer(db: Session, tenant: Any, landing: TenantLandingSettings, levels: list,
                  level_cycles: Dict[str, Optional[str]], departments: list) -> Dict[str, list]:
    """Annuaires (2026-11-25) : offre publique d'un établissement — cycles et leurs niveaux, filières,
    facultés et leurs départements, campus si l'établissement les publie (Q-AN1). Lu dans le contexte
    RLS de cet établissement (appelant) ; aucun responsable (doyen, chef) ni donnée personnelle."""
    offer: Dict[str, list] = {"cycles": [], "programs_detail": [], "faculties": [], "campuses": []}
    try:
        rows = db.execute(
            text("SELECT id, name, code FROM education_cycles WHERE tenant_id = :tid AND is_active = true "
                 "ORDER BY order_index, name"),
            {"tid": tenant.id},
        ).fetchall()
        offer["cycles"] = [{
            "id": str(r[0]), "name": r[1], "code": r[2],
            "levels": [lvl for lvl in levels if level_cycles.get(lvl["id"]) == str(r[0])],
        } for r in rows]
    except Exception:
        logger.error("Profil public : lecture des cycles impossible pour l'établissement %s", tenant.id, exc_info=True)
    try:
        rows = db.execute(
            text("SELECT id, name, code, description FROM programs WHERE tenant_id = :tid ORDER BY name"),
            {"tid": tenant.id},
        ).fetchall()
        offer["programs_detail"] = [{"id": str(r[0]), "name": r[1], "code": r[2], "description": r[3]} for r in rows]
    except Exception:
        logger.error("Profil public : lecture des filières impossible pour l'établissement %s", tenant.id, exc_info=True)
    try:
        rows = db.execute(
            text("SELECT id, name, code, description FROM faculties WHERE tenant_id = :tid ORDER BY name"),
            {"tid": tenant.id},
        ).fetchall()
        offer["faculties"] = [{
            "id": str(r[0]), "name": r[1], "code": r[2], "description": r[3],
            "departments": [{"id": d["id"], "name": d["name"], "description": d["description"]}
                            for d in departments if d.get("faculty_id") == str(r[0])],
        } for r in rows]
    except Exception:
        logger.error("Profil public : lecture des facultés impossible pour l'établissement %s", tenant.id, exc_info=True)
    if landing.show_campuses:
        try:
            rows = db.execute(
                text("SELECT id, name, address, phone, is_main FROM campuses WHERE tenant_id = :tid "
                     "ORDER BY is_main DESC, name"),
                {"tid": tenant.id},
            ).fetchall()
            offer["campuses"] = [{"id": str(r[0]), "name": r[1], "address": r[2], "phone": r[3],
                                  "is_main": bool(r[4])} for r in rows]
        except Exception:
            logger.error("Profil public : lecture des campus impossible pour l'établissement %s", tenant.id, exc_info=True)
    return offer


def _build_public_response(tenant: Any, db: Session) -> TenantPublicResponse:
    """Helper shared by the public/{slug} and by-domain/{domain} routes."""
    # Public routes carry no tenant context (TenantMiddleware exemption):
    # without this, strict RLS hides the tenant's levels/students/teachers.
    enter_tenant_context_or_404(db, tenant.id)
    landing_raw = (tenant.settings or {}).get("landing", {}) if isinstance(tenant.settings, dict) else {}

    # Parse landing settings with defaults
    try:
        landing = TenantLandingSettings(**landing_raw)
    except Exception:
        # Réglages invalides : page servie avec les valeurs par défaut, mais jamais en silence.
        logger.warning("Profil public : réglages du site invalides pour l'établissement %s", tenant.id, exc_info=True)
        landing = TenantLandingSettings()

    # Aggregate stats via raw SQL for performance.
    # PUBLIC-STATS-01 : un établissement qui masque ses chiffres (show_stats = false) ne les publie
    # pas non plus dans l'API (0) — auparavant seuls les modèles les cachaient.
    student_count = 0
    teacher_count = 0
    if landing.show_stats:
        try:
            res = db.execute(
                text("SELECT COUNT(*) FROM students WHERE tenant_id = :tid"),
                {"tid": tenant.id},
            ).scalar()
            student_count = res or 0
        except Exception:
            logger.error("Profil public : comptage des élèves impossible pour l'établissement %s", tenant.id, exc_info=True)
        try:
            res = db.execute(
                text(
                    "SELECT COUNT(*) FROM users u "
                    "JOIN user_roles ur ON ur.user_id = u.id "
                    "WHERE u.tenant_id = :tid AND ur.role = 'TEACHER'"
                ),
                {"tid": tenant.id},
            ).scalar()
            teacher_count = res or 0
        except Exception:
            logger.error("Profil public : comptage des enseignants impossible pour l'établissement %s", tenant.id, exc_info=True)

    # Programs = levels for public display
    programs = []
    level_cycles: Dict[str, Optional[str]] = {}
    try:
        rows = db.execute(
            text("SELECT id, name, cycle_id FROM levels WHERE tenant_id = :tid ORDER BY order_index"),
            {"tid": tenant.id},
        ).fetchall()
        # Ensure we return objects as expected by the new frontend mapping
        programs = [{"id": str(r[0]), "name": r[1]} for r in rows]
        level_cycles = {str(r[0]): (str(r[2]) if r[2] else None) for r in rows}
    except Exception:
        logger.error("Profil public : lecture des niveaux impossible pour l'établissement %s", tenant.id, exc_info=True)

    # Departments = Faculty/Departments for universities
    departments = []
    try:
        dept_rows = db.execute(
            text("SELECT id, name, description, faculty_id FROM departments WHERE tenant_id = :tid ORDER BY name"),
            {"tid": tenant.id},
        ).fetchall()

        if dept_rows:
            # Batch-fetch all subjects for all departments in ONE query (avoids N+1)
            dept_ids = [str(d[0]) for d in dept_rows]
            placeholders = ", ".join(f":did_{i}" for i in range(len(dept_ids)))
            bind_params = {f"did_{i}": did for i, did in enumerate(dept_ids)}

            all_subject_rows = db.execute(
                text(
                    f"SELECT sd.department_id, s.id, s.name FROM subjects s "
                    f"JOIN subject_departments sd ON sd.subject_id = s.id "
                    f"WHERE sd.department_id IN ({placeholders}) ORDER BY s.name"
                ),
                bind_params,
            ).fetchall()

            # Group subjects by department_id using a dict
            subjects_by_dept: Dict[str, list] = {}
            for sr in all_subject_rows:
                did = str(sr[0])
                if did not in subjects_by_dept:
                    subjects_by_dept[did] = []
                subjects_by_dept[did].append({"id": str(sr[1]), "name": sr[2]})

            for d in dept_rows:
                dept_id = str(d[0])
                departments.append({
                    "id": dept_id,
                    "name": d[1],
                    "description": d[2],
                    "subjects": subjects_by_dept.get(dept_id, []),
                    # Annuaires : rattachement à une faculté (hiérarchie publique), jamais le responsable.
                    "faculty_id": str(d[3]) if d[3] else None,
                })
    except Exception:
        logger.error("Profil public : lecture des départements impossible pour l'établissement %s", tenant.id, exc_info=True)

    offer = _public_offer(db, tenant, landing, programs, level_cycles, departments)

    # SECURITY (P1, national audit): tenant.email/tenant.phone are copies of
    # the registering ADMIN's personal account email/phone (set verbatim
    # from body.email/body.phone in the onboarding endpoint — see
    # auth.py:register_school), not a school-official public contact. This
    # public, unauthenticated response must never surface them. The only
    # email/phone allowed here are the ones the establishment explicitly
    # opted to publish via its landing page settings.
    return TenantPublicResponse(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        type=tenant.type,
        email=landing.contact_email,
        phone=landing.contact_phone,
        address=tenant.address,
        website=tenant.website,
        is_active=tenant.is_active,
        landing=landing,
        stats=TenantPublicStats(student_count=student_count, teacher_count=teacher_count),
        programs=programs,
        departments=departments,
        announcements=landing.announcements,
        **offer,
    )


@router.get("/public/{slug}/", response_model=TenantPublicResponse)
@public_browsing_limiter.limit("300/minute")
async def get_public_tenant_by_slug(
    request: Request,
    slug: str,
    db: Session = Depends(get_db),
):
    """Full landing-page data for a tenant identified by its slug (no auth required)."""
    tenant = db.query(Tenant).filter(Tenant.slug == slug, Tenant.is_active == True).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return _build_public_response(tenant, db)


@router.get("/by-domain/{domain}/", response_model=TenantPublicResponse)
@public_browsing_limiter.limit("300/minute")
async def get_tenant_by_domain(
    request: Request,
    domain: str,
):
    """Résolution d'un établissement par domaine personnalisé : DÉSACTIVÉE (404).

    CUSTOM-DOMAIN-CLAIM-01 (2026-11-25, option B validée) : la résolution lisait
    ``settings.landing.custom_domain``, champ libre que tout administrateur d'établissement peut
    remplir — ni vérifié ni unique : une école pouvait déclarer le domaine d'une autre (et deux
    déclarations donnaient un résultat arbitraire). Les domaines vérifiés (``tenant_domains``) sont
    sous RLS forcée, illisibles sans contexte d'établissement : leur résolution demande une fonction
    SQL dédiée (migration) et des certificats TLS, prévus dans un lot « domaines personnalisés ».
    D'ici là, aucun domaine n'est résolu ; chaque site public est servi par son identifiant
    (``/ecole/<slug>``, PUBLIC-DOMAIN-01). Contrat inchangé : un domaine inconnu répondait déjà 404.
    """
    raise HTTPException(status_code=404, detail="Tenant not found for this domain")


def _require_super_admin(current_user: dict):
    """Helper: raise 403 if user is not a SUPER_ADMIN."""
    if "SUPER_ADMIN" not in current_user.get("roles", []):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès réservé au SUPER_ADMIN")


@router.post("/create-with-admin/", response_model=TenantResponse, status_code=status.HTTP_201_CREATED)
async def create_tenant_with_admin(
    tenant_in: TenantWithAdminCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    SUPER_ADMIN only: Create a new tenant AND its first admin user in one transaction.
    The admin user is created with TENANT_ADMIN role for the new tenant.
    """
    _require_super_admin(current_user)

    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )
    delivery = None

    try:
        # Check if slug exists
        existing = db.query(Tenant).filter(Tenant.slug == tenant_in.slug).first()
        if existing:
            raise HTTPException(status_code=400, detail="Ce slug est déjà utilisé")

        # Check if admin email is already used — in ANY tenant: users.email is
        # globally unique, and with no tenant context strict RLS would hide
        # every tenant-scoped account (duplicate then failed later as a 500).
        existing_user = find_user_in_owner_tenant(
            db, lambda s: s.query(User).filter(func.lower(User.email) == tenant_in.admin_email.strip().lower()).first(),
            by="email_ci", value=tenant_in.admin_email,
        )
        if existing_user:
            raise HTTPException(status_code=400, detail="Un utilisateur avec cet email existe déjà")

        # 1. Create Tenant
        new_tenant = Tenant(
            name=tenant_in.name,
            slug=tenant_in.slug,
            type=tenant_in.type,
            country=tenant_in.country or "GN",
            currency=tenant_in.currency or "GNF",
            email=tenant_in.email,
            phone=tenant_in.phone,
            address=tenant_in.address,
            website=tenant_in.website,
            is_active=True,
            settings={
                "onboarding_completed": True,
                "onboarding_step": 4,
                "currency": "GNF",
                "timezone": "Africa/Conakry",
                "locale": "fr-GN",
            }
        )
        start_trial(new_tenant)  # 30 jours, limites Standard (pas d'offre gratuite)
        db.add(new_tenant)
        db.flush()
        # Every row below belongs to the new tenant: write under its own RLS
        # context (middleware-exempt route, none is set yet).
        enter_tenant_context_or_404(db, new_tenant.id)
        from app.services.education_modules import initialize_new_tenant
        default_cycle = initialize_new_tenant(db, new_tenant, str(current_user["id"]))

        # 2. Create Academic Year
        current_year = datetime.now().year
        start_month = datetime.now().month
        ay_start = current_year if start_month >= 8 else current_year - 1
        academic_year = AcademicYear(
            tenant_id=new_tenant.id,
            name=f"{ay_start}-{ay_start + 1}",
            code=f"AY{ay_start}-{ay_start + 1}",
            start_date=datetime(ay_start, 9, 1).date(),
            end_date=datetime(ay_start + 1, 7, 31).date(),
            is_current=True
        )
        db.add(academic_year)

        # 3. Create main Campus
        campus = Campus(
            tenant_id=new_tenant.id,
            name="Campus Principal",
            is_main=True,
            address=tenant_in.address,
            phone=tenant_in.phone
        )
        db.add(campus)

        # 4. Create Levels — presets guinéens par type d'établissement
        # (modifiables ensuite dans les réglages)
        from app.core.guinea_presets import guinea_levels_for_type
        levels_to_create = tenant_in.levels or guinea_levels_for_type(tenant_in.type)
        for i, lvl_name in enumerate(levels_to_create):
            level = Level(
                tenant_id=new_tenant.id,
                name=lvl_name,
                order_index=i + 1,
                cycle_id=default_cycle.id if default_cycle else None,
            )
            db.add(level)

        # 5. Create default Subjects
        for sub in [
            {"name": "Français", "code": "FR", "coefficient": 3},
            {"name": "Mathématiques", "code": "MATH", "coefficient": 3},
            {"name": "Anglais", "code": "ANG", "coefficient": 2}
        ]:
            subject = Subject(
                tenant_id=new_tenant.id,
                name=sub["name"], code=sub["code"], coefficient=sub["coefficient"]
            )
            db.add(subject)

        # 6. Create Admin User for this tenant — SUPER_ADMIN never sets or
        # sees this password (see create_tenant_admin_user's docstring for
        # the rationale). A random, never-disclosed value is set and a
        # single-use activation link is emailed instead.
        import secrets
        from app.core.security import get_password_hash
        admin_user = User(
            email=tenant_in.admin_email,
            username=tenant_in.admin_email,
            first_name=tenant_in.admin_first_name,
            last_name=tenant_in.admin_last_name,
            password_hash=get_password_hash(secrets.token_urlsafe(32)),
            tenant_id=new_tenant.id,
            is_active=True,
            is_verified=True,
            must_change_password=True,
        )
        db.add(admin_user)
        db.flush()

        # 7. Assign TENANT_ADMIN role
        admin_role = UserRole(
            user_id=admin_user.id,
            tenant_id=new_tenant.id,
            role="TENANT_ADMIN"
        )
        db.add(admin_role)

        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=new_tenant.id,
            action="CREATE_TENANT_WITH_ADMIN",
            resource_type="TENANT",
            resource_id=new_tenant.id,
            details={
                "tenant_name": new_tenant.name,
                "admin_email": tenant_in.admin_email,
            }
        )
        log_platform_audit(
            db,
            actor_user_id=current_user.get("id"),
            action="CREATE_TENANT_WITH_ADMIN",
            target_type="TENANT",
            target_id=str(new_tenant.id),
            details={"name": new_tenant.name, "slug": new_tenant.slug},
        )

        # 8. Email the activation link — if this fails, roll back the whole
        # tenant rather than leave an establishment with an admin who can
        # never log in (same all-or-nothing rule as create_tenant_admin_user).
        try:
            delivery = await deliver_password_setup_link(
                user_id=str(admin_user.id),
                email=tenant_in.admin_email,
                user_name=f"{tenant_in.admin_first_name} {tenant_in.admin_last_name}".strip(),
                purpose="invitation",
                expires_in=86400,
            )
        except PasswordSetupDeliveryError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="L'email d'invitation n'a pas pu être envoyé. Aucun établissement n'a été créé.",
            ) from exc

        db.commit()
        db.refresh(new_tenant)

        logger.info(f"Tenant '{new_tenant.name}' created with admin {tenant_in.admin_email}")
        return new_tenant

    except HTTPException:
        raise
    except Exception as e:
        error_traceback = traceback.format_exc()
        logger.error("Error creating tenant with admin: %s", e)
        logger.error(error_traceback)
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise HTTPException(status_code=500, detail="Erreur lors de la création du tenant")


@router.post("/{tenant_id}/create-admin/", status_code=status.HTTP_201_CREATED)
async def create_tenant_admin_user(
    tenant_id: UUID,
    body: TenantAdminUserCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    SUPER_ADMIN only: Create an admin user for a specific existing tenant.

    SUPER_ADMIN never sets or sees this account's password — a random,
    never-disclosed value is set server-side and a single-use password
    creation link is emailed to the new admin instead (same pattern as
    create_user()/reset_user_password() in users.py). This is deliberate:
    a platform operator must not be able to know or choose the credential
    of an establishment's administrator.
    """
    _require_super_admin(current_user)

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")

    # SECURITY: Validate role against ROLE_PERMISSIONS and forbid SUPER_ADMIN
    from app.core.security import ROLE_PERMISSIONS
    if body.role == "SUPER_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Le rôle SUPER_ADMIN ne peut pas être assigné via cet endpoint. Utilisez le bootstrap ou la console d'administration.",
        )
    if body.role not in ROLE_PERMISSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rôle invalide: '{body.role}'. Rôles autorisés: {', '.join(sorted(ROLE_PERMISSIONS.keys()))}",
        )

    # Check email uniqueness — platform-wide (a SUPER_ADMIN without tenant
    # context sees no tenant's users under strict RLS; a collision then
    # surfaced as a 500 on INSERT).
    from app.core.tenant_resolution import enter_tenant_context_or_404, find_user_by_email_in_any_tenant
    if find_user_by_email_in_any_tenant(db, body.email):
        raise HTTPException(status_code=400, detail="Un utilisateur avec cet email existe déjà")
    # The new account and its role belong to this tenant: write them under
    # its RLS context (WITH CHECK), as for the other SUPER_ADMIN routes (#278).
    enter_tenant_context_or_404(db, tenant.id)
    from app.services import capacity
    capacity.require_role_places(db, tenant.id, [body.role])

    import secrets
    from app.core.security import get_password_hash
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )

    new_user = User(
        email=body.email,
        username=body.email,
        first_name=body.first_name,
        last_name=body.last_name,
        # Never disclosed to anyone — the admin sets their own password via
        # the emailed link below.
        password_hash=get_password_hash(secrets.token_urlsafe(32)),
        tenant_id=tenant.id,
        is_active=True,
        is_verified=True,
        must_change_password=True,
    )

    delivery = None
    try:
        db.add(new_user)
        db.flush()

        db.add(UserRole(user_id=new_user.id, tenant_id=tenant.id, role=body.role))

        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant.id,
            action="CREATE_TENANT_ADMIN",
            resource_type="USER",
            resource_id=new_user.id,
            details={"email": body.email, "role": body.role, "tenant": tenant.name},
        )

        delivery = await deliver_password_setup_link(
            user_id=str(new_user.id),
            email=body.email,
            user_name=f"{body.first_name} {body.last_name}".strip(),
            purpose="invitation",
            expires_in=86400,
        )
        db.commit()
    except PasswordSetupDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="L'email d'invitation n'a pas pu être envoyé. Aucun compte n'a été créé.",
        ) from exc
    except Exception:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise

    return {
        "message": f"Utilisateur {body.email} créé avec le rôle {body.role} pour {tenant.name} — lien d'activation envoyé par email",
        "user_id": str(new_user.id),
        "email": body.email,
        "role": body.role,
        "invitation_sent": True,
        "expires_in": delivery.expires_in,
    }


@router.get("/{tenant_id}/admins/")
async def list_tenant_admins(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """SUPER_ADMIN only: list the TENANT_ADMIN accounts of a specific tenant.

    Used by the platform tenant-settings screen to know which account(s) a
    "reset admin password" action would target, without the operator ever
    needing to enter that tenant's own admin console.
    """
    _require_super_admin(current_user)

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    # Platform screen: SUPER_ADMIN has no tenant context (strict RLS hides the
    # tenant's users/roles and rejects tenant-scoped audit rows) — act under
    # the target tenant's own context, as the other SUPER_ADMIN routes (#278).
    enter_tenant_context_or_404(db, tenant.id)

    rows = db.execute(
        text("""
            SELECT DISTINCT u.id, u.email, u.first_name, u.last_name, u.is_active
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            WHERE u.tenant_id = :tenant_id AND ur.role = 'TENANT_ADMIN'
            ORDER BY u.last_name, u.first_name
        """),
        {"tenant_id": str(tenant_id)},
    ).fetchall()

    return [
        {
            "id": str(row.id),
            "email": row.email,
            "first_name": row.first_name,
            "last_name": row.last_name,
            "is_active": row.is_active,
        }
        for row in rows
    ]


@router.post("/{tenant_id}/admins/{user_id}/reset-password/")
async def reset_tenant_admin_password(
    tenant_id: UUID,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """SUPER_ADMIN only: reset a specific tenant's admin password and email
    them a single-use reset link.

    This mirrors reset_user_password() in users.py exactly, but is reachable
    directly from the platform's tenant-settings screen (by tenant_id) —
    that screen has no X-Tenant-ID header pointing at the target tenant
    (the operator never "enters" the establishment), so the tenant-scoped
    /users/{user_id}/reset-password/ endpoint is unusable from there.
    """
    _require_super_admin(current_user)

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    # Platform screen: SUPER_ADMIN has no tenant context (strict RLS hides the
    # tenant's users/roles and rejects tenant-scoped audit rows) — act under
    # the target tenant's own context, as the other SUPER_ADMIN routes (#278).
    enter_tenant_context_or_404(db, tenant.id)

    row = db.execute(
        text("""
            SELECT u.id, u.email, u.first_name, u.last_name
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            WHERE u.id = :user_id AND u.tenant_id = :tenant_id AND ur.role = 'TENANT_ADMIN'
        """),
        {"user_id": str(user_id), "tenant_id": str(tenant_id)},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Administrateur non trouvé pour cet établissement")

    import secrets
    from app.core.security import get_password_hash
    from app.api.v1.endpoints.core.auth import blacklist_all_user_tokens
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )

    target_email = row.email
    target_name = f"{row.first_name or ''} {row.last_name or ''}".strip() or target_email
    password_hash = get_password_hash(secrets.token_urlsafe(32))

    db.execute(
        text("""
            UPDATE users
            SET password_hash = :pw, must_change_password = true, updated_at = NOW()
            WHERE id = :user_id AND tenant_id = :tenant_id
        """),
        {"pw": password_hash, "user_id": str(user_id), "tenant_id": str(tenant_id)},
    )

    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=str(tenant_id),
        action="RESET_PASSWORD",
        resource_type="USER",
        resource_id=str(user_id),
        details={"triggered_by": "SUPER_ADMIN", "tenant": tenant.name},
    )

    delivery = None
    try:
        delivery = await deliver_password_setup_link(
            user_id=str(user_id),
            email=target_email,
            user_name=target_name,
            purpose="reset",
            expires_in=900,
        )
        db.commit()
    except PasswordSetupDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="L'email de réinitialisation n'a pas pu être envoyé. Aucun changement n'a été effectué.",
        ) from exc
    except Exception:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise

    await blacklist_all_user_tokens(str(user_id))
    return {
        "message": "Lien de réinitialisation envoyé",
        "email_sent": True,
        "email": target_email,
        "expires_in": delivery.expires_in,
    }


@router.get("/super-admin/stats/")
async def get_super_admin_tenant_stats(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    SUPER_ADMIN only: Get aggregate stats across all tenants.
    """
    _require_super_admin(current_user)

    tenants = db.query(Tenant).order_by(Tenant.name).all()

    # Counted tenant by tenant, each under its own RLS context: under the
    # restricted runtime role (NOBYPASSRLS) a single cross-tenant GROUP BY
    # with no tenant context sees no tenant rows at all and reported 0
    # everywhere. 3 queries per tenant — same per-tenant pattern as
    # check_inactive_tenants (app/workers/tasks.py).
    student_counts, user_counts, admin_counts = {}, {}, {}
    try:
        for t in tenants:
            enter_tenant_context_or_404(db, t.id)
            student_counts[t.id] = db.execute(
                text("SELECT COUNT(*) FROM students WHERE tenant_id = :tid"), {"tid": t.id}
            ).scalar() or 0
            user_counts[t.id] = db.execute(
                text("SELECT COUNT(*) FROM users WHERE tenant_id = :tid"), {"tid": t.id}
            ).scalar() or 0
            admin_counts[t.id] = db.execute(
                text("SELECT COUNT(*) FROM user_roles WHERE tenant_id = :tid AND role = 'TENANT_ADMIN'"),
                {"tid": t.id},
            ).scalar() or 0
    finally:
        reset_tenant_context(db)

    result = []
    for t in tenants:
        result.append({
            "id": str(t.id),
            "name": t.name,
            "slug": t.slug,
            "type": t.type,
            "is_active": t.is_active,
            "email": t.email,
            "phone": t.phone,
            "address": t.address,
            "website": t.website,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "student_count": student_counts.get(t.id, 0),
            "user_count": user_counts.get(t.id, 0),
            "admin_count": admin_counts.get(t.id, 0),
            "subscription_plan": t.subscription_plan or TRIAL_PLAN_SLUG,
            "subscription_status": t.subscription_status or "trialing",
            "trial_ends_at": t.trial_ends_at.isoformat() if t.trial_ends_at else None,
        })
    return result


@router.patch("/{tenant_id}/toggle-status/", response_model=TenantResponse)
async def toggle_tenant_status(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("tenants:write"))
):
    """
    Toggle tenant is_active flag. When deactivating, all user sessions for this
    tenant are revoked by incrementing the Redis token_version for every user.
    """
    # Defense in depth: tenants:write already excludes TENANT_ADMIN, but a
    # platform-wide activate/deactivate switch deserves an explicit check too.
    _require_super_admin(current_user)

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Établissement non trouvé")
    # Platform screen: SUPER_ADMIN has no tenant context (strict RLS hides the
    # tenant's users/roles and rejects tenant-scoped audit rows) — act under
    # the target tenant's own context, as the other SUPER_ADMIN routes (#278).
    enter_tenant_context_or_404(db, tenant.id)

    tenant.is_active = not tenant.is_active
    tenant.updated_at = datetime.now()
    db.commit()
    db.refresh(tenant)

    acting_user_id = current_user.get("id")

    if not tenant.is_active:
        # --- DEACTIVATION ---
        log_audit(
            db,
            user_id=acting_user_id,
            tenant_id=str(tenant.id),
            action="DEACTIVATE_TENANT",
            resource_type="TENANT",
            resource_id=str(tenant.id),
            details={"name": tenant.name, "slug": tenant.slug, "is_active": False},
            severity="WARNING",
        )
        log_platform_audit(
            db,
            actor_user_id=acting_user_id,
            action="DEACTIVATE_TENANT",
            target_type="TENANT",
            target_id=str(tenant.id),
            details={"name": tenant.name, "slug": tenant.slug},
        )

        # Revoke all sessions for every user belonging to this tenant
        tenant_users = db.query(User.id).filter(User.tenant_id == tenant.id).all()
        if tenant_users:
            try:
                from app.core.cache import redis_client
                redis_async = await redis_client.client
                for (uid,) in tenant_users:
                    key = f"sfp:user_token_version:{uid}"
                    await redis_async.incr(key)
                logger.info(
                    "Revoked sessions for %d users of tenant %s",
                    len(tenant_users), tenant.id,
                )
            except Exception as exc:
                logger.warning("Failed to revoke Redis sessions for tenant %s: %s", tenant.id, exc)
    else:
        # --- ACTIVATION ---
        log_audit(
            db,
            user_id=acting_user_id,
            tenant_id=str(tenant.id),
            action="ACTIVATE_TENANT",
            resource_type="TENANT",
            resource_id=str(tenant.id),
            details={"name": tenant.name, "slug": tenant.slug, "is_active": True},
            severity="INFO",
        )
        log_platform_audit(
            db,
            actor_user_id=acting_user_id,
            action="ACTIVATE_TENANT",
            target_type="TENANT",
            target_id=str(tenant.id),
            details={"name": tenant.name, "slug": tenant.slug},
        )

    # log_audit() only flushes internally — the is_active toggle itself
    # was already committed above (deliberately, so it lands even if
    # Redis session revocation below raises), so this second commit is
    # needed to actually persist the audit row rather than losing it
    # when the session closes.
    db.commit()

    return tenant


@router.delete("/{tenant_id}/", status_code=status.HTTP_200_OK)
async def delete_tenant(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("tenants:delete"))
):
    """Refuse irreversible deletion until a verified retention workflow exists.

    Disabling an institution through toggle-status preserves every school and
    financial record and is reversible. An export alone is not authorization
    to erase records: retention, attachments and restoration must be verified.
    """
    _require_super_admin(current_user)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Établissement non trouvé")
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Suppression définitive indisponible : les historiques scolaires et financiers doivent être conservés. "
            "Désactivez l'établissement pour suspendre les accès de façon réversible. "
            "Une purge nécessite un export vérifié, un test de restauration et une politique de conservation validée."
        ),
    )


# ─────────────────────────────────────────────────────────────────────────────
# MEN Guinée — Conformité administrative
# Fields stored in tenant.settings["men_guinea"] (no migration needed)
#
# Registered BEFORE /{tenant_id}/ below: FastAPI/Starlette matches routes in
# registration order, and a single path segment like "men-guinea" matches the
# `/{tenant_id}/` pattern too — if that route were registered first it would
# claim the request and 422 (UUID validation failure) before this literal
# route ever got a chance to run.
# ─────────────────────────────────────────────────────────────────────────────

MEN_GUINEA_FIELDS = [
    "numero_agrement", "region_academique", "prefecture", "commune",
    "statut_juridique", "cycle", "date_ouverture", "capacite_accueil",
    "nombre_salles", "inspection_district",
]


@router.get("/men-guinea/")
async def get_men_guinea_settings(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    """
    GET /tenants/men-guinea/
    Returns the MEN Guinée compliance fields stored in settings.men_guinea.
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    men_data = (tenant.settings or {}).get("men_guinea", {})
    # Compute compliance score
    filled = sum(1 for f in MEN_GUINEA_FIELDS if men_data.get(f))
    score = round(filled / len(MEN_GUINEA_FIELDS) * 100)

    return {
        **men_data,
        "_compliance_score": score,
        "_filled_fields": filled,
        "_total_fields": len(MEN_GUINEA_FIELDS),
    }


@router.patch("/men-guinea/")
async def update_men_guinea_settings(
    data: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """
    PATCH /tenants/men-guinea/
    Updates MEN Guinée compliance fields in settings.men_guinea.
    Only fields in MEN_GUINEA_FIELDS are accepted.
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant_id = str(tid_uuid)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    # Only allow whitelisted fields
    unknown = set(data.keys()) - set(MEN_GUINEA_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Champs non autorisés : {', '.join(sorted(unknown))}"
        )

    current_settings = tenant.settings or {}
    current_men = current_settings.get("men_guinea", {})
    updated_men = {**current_men, **{k: v for k, v in data.items() if v is not None}}

    tenant.settings = {**current_settings, "men_guinea": updated_men}
    tenant.updated_at = datetime.now()
    flag_modified(tenant, "settings")

    # log_audit() before the commit — it only flushes internally, so
    # calling it after db.commit() would write the audit row into a
    # transaction nothing ever commits, silently losing it.
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE_MEN_GUINEA_SETTINGS",
        resource_type="TENANT",
        resource_id=tenant_id,
        details=data,
    )

    db.commit()

    filled = sum(1 for f in MEN_GUINEA_FIELDS if updated_men.get(f))
    return {
        **updated_men,
        "_compliance_score": round(filled / len(MEN_GUINEA_FIELDS) * 100),
        "_filled_fields": filled,
        "_total_fields": len(MEN_GUINEA_FIELDS),
    }


@router.get("/men-guinea/rapport/")
async def get_men_guinea_rapport(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:read")),
):
    """
    GET /tenants/men-guinea/rapport/
    Generates a full MEN Guinée compliance report as a JSON object
    (school identity + live stats). Frontend renders it as a printable page.
    """
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    men = (tenant.settings or {}).get("men_guinea", {})

    # ── Live stats ────────────────────────────────────────────────────────────
    try:
        total_students = db.execute(
            text("SELECT COUNT(*) FROM students WHERE tenant_id = :tid AND status = 'ACTIVE'"),
            {"tid": str(tid_uuid)}
        ).scalar() or 0
    except Exception:
        db.rollback()
        total_students = 0

    try:
        male_students = db.execute(
            text("SELECT COUNT(*) FROM students WHERE tenant_id = :tid AND status = 'ACTIVE' AND gender = 'MALE'"),
            {"tid": str(tid_uuid)}
        ).scalar() or 0
    except Exception:
        db.rollback()
        male_students = 0

    female_students = total_students - male_students

    try:
        total_teachers = db.execute(
            text(
                "SELECT COUNT(DISTINCT u.id) FROM users u "
                "JOIN user_roles ur ON ur.user_id = u.id "
                "WHERE u.tenant_id = :tid AND ur.role = 'TEACHER'"
            ),
            {"tid": str(tid_uuid)}
        ).scalar() or 0
    except Exception:
        db.rollback()
        total_teachers = 0

    try:
        level_rows = db.execute(
            text("""
                SELECT l.name, COUNT(s.id) AS total,
                       SUM(CASE WHEN s.gender = 'MALE' THEN 1 ELSE 0 END) AS male,
                       SUM(CASE WHEN s.gender = 'FEMALE' THEN 1 ELSE 0 END) AS female
                FROM levels l
                LEFT JOIN classrooms c ON c.level_id = l.id AND c.tenant_id = :tid
                LEFT JOIN enrollments e ON e.class_id = c.id AND LOWER(e.status) = 'active'
                LEFT JOIN students s ON s.id = e.student_id
                WHERE l.tenant_id = :tid
                GROUP BY l.name, l.order_index
                ORDER BY l.order_index
            """),
            {"tid": str(tid_uuid)}
        ).fetchall()
        levels = [
            {"level": r[0], "total": r[1] or 0, "male": r[2] or 0, "female": r[3] or 0}
            for r in level_rows
        ]
    except Exception:
        db.rollback()
        levels = []

    current_year_row = db.execute(
        text("SELECT name FROM academic_years WHERE tenant_id = :tid AND is_current = true LIMIT 1"),
        {"tid": str(tid_uuid)}
    ).fetchone()
    current_year = current_year_row[0] if current_year_row else "—"

    return {
        # Établissement
        "nom_etablissement": tenant.name,
        "adresse": tenant.address,
        "telephone": tenant.phone,
        "email": tenant.email,
        "type": tenant.type,
        "pays": "République de Guinée",
        "annee_scolaire": current_year,
        # Champs MEN
        "numero_agrement": men.get("numero_agrement", ""),
        "region_academique": men.get("region_academique", ""),
        "prefecture": men.get("prefecture", ""),
        "commune": men.get("commune", ""),
        "statut_juridique": men.get("statut_juridique", ""),
        "cycle": men.get("cycle", ""),
        "date_ouverture": men.get("date_ouverture", ""),
        "capacite_accueil": men.get("capacite_accueil", ""),
        "nombre_salles": men.get("nombre_salles", ""),
        "inspection_district": men.get("inspection_district", ""),
        # Stats live
        "total_eleves": total_students,
        "eleves_garcons": male_students,
        "eleves_filles": female_students,
        "total_enseignants": total_teachers,
        "effectifs_par_niveau": levels,
        # Meta
        "date_rapport": datetime.now().strftime("%d/%m/%Y"),
        "heure_rapport": datetime.now().strftime("%H:%M"),
    }


@router.get("/{tenant_id}/", response_model=TenantResponse)
async def get_tenant(
    request: Request,
    tenant_id: UUID,  # Enforce UUID type to avoid matching static routes like "settings"
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Fetch specific tenant details.

    TENANT_ADMIN (and other non-super roles) may only read their own tenant.
    SUPER_ADMIN can read any tenant. Mirrors the same check already enforced
    in update_tenant below.
    """
    roles = current_user.get("roles", [])
    is_super_admin = "SUPER_ADMIN" in roles
    if not is_super_admin:
        caller_tenant_id = str(resolve_current_tenant_id(request, current_user, db) or "")
        if caller_tenant_id != str(tenant_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vous ne pouvez consulter que votre propre établissement.",
            )

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    # TENANT-SECRETS-03 : cette route renvoyait tenant.settings en clair à
    # tout compte de l'établissement (parents et élèves compris). Même
    # masquage que /settings/ et /INFOS/ ; l'objet ORM n'est pas modifié.
    response = TenantResponse.model_validate(tenant)
    return response.model_copy(update={"settings": _settings_visible_to(current_user, tenant.settings)})


@router.patch("/{tenant_id}/", response_model=TenantResponse)
async def update_tenant(
    request: Request,
    tenant_id: UUID,
    tenant_updates: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write"))
):
    """Update general tenant fields (name, type, contact info, etc.).

    TENANT_ADMIN can update their own tenant only.
    SUPER_ADMIN can update any tenant (and may also set is_active).
    """
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")

    is_super_admin = "SUPER_ADMIN" in current_user.get("roles", [])

    # TENANT_ADMIN may only update their own tenant
    if not is_super_admin:
        caller_tenant_id = str(resolve_current_tenant_id(request, current_user, db) or "")
        if caller_tenant_id != str(tenant_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vous ne pouvez modifier que votre propre établissement.",
            )
    else:
        # Platform screen: no tenant context for a SUPER_ADMIN — the
        # tenant-scoped audit row below would be rejected by RLS and roll the
        # whole update back (500). Act under the target tenant's context.
        enter_tenant_context_or_404(db, tenant.id)

    # SUPER_ADMIN may also toggle is_active; TENANT_ADMIN may not
    ALLOWED_FIELDS_ADMIN = {
        # Basic identity
        "name", "official_name", "type",
        # Contact
        "email", "phone", "address", "website", "city", "country",
        # Locale
        "currency", "timezone",
        # NOTE: "logo_url"/"favicon_url" deliberately NOT allowed here.
        # Tenant (models/tenant.py) has no such columns — setattr() below
        # was silently creating a throwaway instance attribute that
        # db.commit() never persists, while the endpoint still returned
        # 200 as if the save succeeded (audit 2026-08-28, templates de
        # site public). No live caller ever sent these two fields to this
        # endpoint (the real logo save path is BrandingSettings.tsx →
        # updateSettings() → the "settings" JSON field, already allowed
        # below) — removing them turns a silent no-op into an explicit
        # 400 "Fields not allowed" if anything ever tries again.
        # Signatures (used by SignatureSettings)
        "director_name", "director_signature_url",
        "secretary_name", "secretary_signature_url",
        # Geographic grouping — drives REGIONAL_DIRECTOR/PREFECTURE_ADMIN/
        # COMMUNE_ADMIN narrowing in ministry.py. Was previously unset
        # anywhere in the API despite the `region` column existing since
        # Phase 2 (national audit) — a school could never actually declare
        # its own region/prefecture/commune.
        "region", "prefecture", "commune",
        # Generic settings JSON column (used by many settings components)
        "settings",
    }
    ALLOWED_FIELDS_SUPER = ALLOWED_FIELDS_ADMIN | {"is_active", "slug"}
    allowed = ALLOWED_FIELDS_SUPER if is_super_admin else ALLOWED_FIELDS_ADMIN

    unknown_fields = set(tenant_updates.keys()) - allowed
    if unknown_fields:
        raise HTTPException(
            status_code=400,
            detail=f"Fields not allowed: {', '.join(sorted(unknown_fields))}"
        )

    if "type" in tenant_updates and tenant_updates["type"] != tenant.type:
        from app.core.education_catalog import validate_institution_type
        if tenant.education_modules_configured:
            raise HTTPException(status_code=409, detail="Modifiez le profil depuis la configuration des modules")
        try:
            tenant_updates["type"] = validate_institution_type(tenant_updates["type"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    # "slug" is allowed here (SUPER_ADMIN only) but this endpoint takes a
    # raw dict + setattr, entirely bypassing the Pydantic schema validators
    # (validate_tenant_slug in app/schemas/tenants.py) that guard slug
    # format on create — this is in fact the only route that can currently
    # fix an already-broken slug (e.g. one containing a full URL, pasted
    # by mistake at creation — real incident), so it must apply the same
    # validation itself rather than trust the raw input.
    if "slug" in tenant_updates:
        try:
            new_slug = validate_tenant_slug(str(tenant_updates["slug"]))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        collision = (
            db.query(Tenant)
            .filter(Tenant.slug == new_slug, Tenant.id != tenant_id)
            .first()
        )
        if collision:
            raise HTTPException(status_code=409, detail="Ce slug est déjà utilisé par un autre établissement.")
        tenant_updates["slug"] = new_slug

    # Relecture, règles académiques et LMD, quotas, fin d'abonnement : ni modifiables ni effaçables par
    # un remplacement des réglages (SETTINGS-REPLACE-01, SETTINGS-BILLING-01).
    if "settings" in tenant_updates:
        from app.services.public_page_versions import keep_protected_settings
        tenant_updates["settings"] = keep_protected_settings(tenant.settings, tenant_updates["settings"])

    for key, value in tenant_updates.items():
        setattr(tenant, key, value)

    # JSON columns need flag_modified for SQLAlchemy to detect changes
    if "settings" in tenant_updates:
        flag_modified(tenant, "settings")

    tenant.updated_at = datetime.now()

    # log_audit() before the commit — it only flushes internally, so
    # calling it after db.commit() would write the audit row into a
    # transaction nothing ever commits, silently losing it.
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE_TENANT",
        resource_type="TENANT",
        resource_id=tenant_id,
        details=tenant_updates
    )

    db.commit()
    db.refresh(tenant)

    return tenant

class OnboardingSubjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: Optional[str] = Field(default=None, max_length=50)
    coefficient: float = Field(default=1.0, gt=0, le=100)


# 2026-11-12 (CRAWL-W) : ces deux routes commençaient par
# « DELETE FROM levels|subjects WHERE tenant_id = … ». L'étape « Matières »
# de l'assistant (/admin/onboarding, toujours accessible) effaçait donc
# toutes les matières de l'établissement et, par cascade, toutes ses
# évaluations et notes ; l'étape « Niveaux » répondait 500 dès qu'une classe
# utilisait un niveau. Elles n'ajoutent plus que ce qui manque (comparaison
# du nom sans casse) et ne suppriment jamais rien : l'assistant reste
# rejouable sans perte. La modification et la suppression passent par les
# pages Niveaux / Matières, qui vérifient les usages.


def _existing_names(db: Session, model, tenant_id) -> set:
    return {(name or "").strip().casefold()
            for (name,) in db.query(model.name).filter(model.tenant_id == tenant_id).all()}


@router.post("/onboarding/levels/")
async def setup_tenant_levels(
    request: Request,
    levels_in: List[str] = Body(..., min_length=1, max_length=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("levels:write"))
):
    """Onboarding : ajoute les niveaux absents, sans jamais en supprimer."""
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant_id = enter_tenant_context_or_404(db, tid_uuid)  # middleware-exempt route: no RLS context yet

    names = [n.strip() for n in levels_in]
    if any(not n or len(n) > 255 for n in names):
        raise HTTPException(status_code=422, detail="Nom de niveau vide ou trop long (255 caractères maximum)")
    existing = _existing_names(db, Level, tenant_id)
    next_index = (db.query(func.max(Level.order_index)).filter(Level.tenant_id == tenant_id).scalar() or 0) + 1
    created, kept = [], []
    for name in names:
        key = name.casefold()
        if key in existing:
            kept.append(name)
            continue
        db.add(Level(tenant_id=tenant_id, name=name, order_index=next_index))
        next_index += 1
        existing.add(key)
        created.append(name)
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="ONBOARDING_LEVELS", resource_type="LEVEL",
              details={"created": len(created), "already_present": len(kept)})
    db.commit()
    return {"message": f"{len(created)} niveau(x) créé(s), {len(kept)} déjà présent(s)",
            "created": created, "already_present": kept}

@router.post("/onboarding/subjects/")
async def setup_tenant_subjects(
    request: Request,
    subjects_in: List[OnboardingSubjectIn] = Body(..., min_length=1, max_length=200),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("subjects:write"))
):
    """Onboarding : ajoute les matières absentes, sans jamais en supprimer."""
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant_id = enter_tenant_context_or_404(db, tid_uuid)  # middleware-exempt route: no RLS context yet

    existing = _existing_names(db, Subject, tenant_id)
    created, kept = [], []
    for sub in subjects_in:
        name = sub.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Nom de matière vide")
        key = name.casefold()
        if key in existing:
            kept.append(name)
            continue
        db.add(Subject(tenant_id=tenant_id, name=name,
                       code=sub.code or name[:3].upper(), coefficient=sub.coefficient))
        existing.add(key)
        created.append(name)
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="ONBOARDING_SUBJECTS", resource_type="SUBJECT",
              details={"created": len(created), "already_present": len(kept)})
    db.commit()
    return {"message": f"{len(created)} matière(s) créée(s), {len(kept)} déjà présente(s)",
            "created": created, "already_present": kept}

@router.patch("/onboarding/complete/")
async def complete_onboarding(
    data: Dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write"))
):
    """Complete onboarding with signature and director name."""
    tid_uuid = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tid_uuid).first()

    current_settings = tenant.settings or {}
    current_settings["director_name"] = data.get("director_name")
    current_settings["signature_url"] = data.get("signature_url")
    
    # Update settings
    current_settings["onboarding_completed"] = True
    current_settings["onboarding_step"] = 4
    
    tenant.settings = current_settings
    flag_modified(tenant, 'settings')
    
    db.commit()
    return {"message": "Onboarding completed successfully"}


@router.get("/slug/{slug}/levels/", response_model=List[dict])
async def get_public_tenant_levels(
    slug: str,
    db: Session = Depends(get_db)
):
    """Public endpoint to fetch levels for a tenant by slug."""
    tenant = db.query(Tenant).filter(Tenant.slug == slug, Tenant.is_active == True).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    enter_tenant_context_or_404(db, tenant.id)
    from app.services.education_modules import require_tenant_module
    require_tenant_module(db, tenant.id, "academics")

    rows = db.execute(
        text("SELECT id, name, order_index FROM levels WHERE tenant_id = :tid ORDER BY order_index"),
        {"tid": tenant.id}
    ).fetchall()
    return [{"id": str(r[0]), "name": r[1], "order_index": r[2]} for r in rows]


@router.get("/slug/{slug}/academic-years/current/", response_model=dict)
async def get_public_tenant_current_year(
    slug: str,
    db: Session = Depends(get_db)
):
    """Public endpoint to fetch the current academic year for a tenant by slug."""
    tenant = db.query(Tenant).filter(Tenant.slug == slug, Tenant.is_active == True).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    enter_tenant_context_or_404(db, tenant.id)

    row = db.query(AcademicYear).filter(
        AcademicYear.tenant_id == tenant.id, 
        AcademicYear.is_current == True
    ).first()
    
    if not row:
        raise HTTPException(status_code=404, detail="Current academic year not found")
    
    return {
        "id": str(row.id),
        "name": row.name,
        "start_date": row.start_date.isoformat(),
        "end_date": row.end_date.isoformat()
    }
