"""Capacités et services d'un établissement, réglés par la plateforme (SUPER_ADMIN).

Réglage enregistré dans ``tenant.settings[CAPACITY_KEY]`` (clé protégée : un établissement ne peut pas
l'écrire, voir keep_protected_settings) :
    {"limits": {"max_students": 700, "max_ai_requests": null}, "ai_enabled": false}
- clé absente de ``limits`` : limite de l'offre ; ``null`` : illimité ; nombre : limite propre à l'école.
- une limite propre survit au changement d'offre (plan_catalog.apply_quota_limits).
- enseignants et personnel n'ont pas de limite d'offre : rien n'est bloqué tant qu'aucune n'est fixée.
- baisser une limite ne supprime rien : seules les créations suivantes sont refusées.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import case, func, or_, text
from sqlalchemy.orm import Session

from app.models.saas import SubscriptionPlan, TenantQuotaUsage
from app.models.student import Student
from app.models.tenant import Tenant
from app.models.user_role import UserRole
from app.services.plan_catalog import CAPACITY_KEY, PLANS_BY_SLUG, TRIAL_PLAN_SLUG, custom_limits

LIMIT_KEYS = ("max_students", "max_teachers", "max_staff", "max_ai_requests")
PLAN_LIMIT_KEYS = ("max_students", "max_ai_requests")
ROLE_LIMITS: dict[str, frozenset[str]] = {
    "max_teachers": frozenset({"TEACHER"}),
    "max_staff": frozenset({"STAFF", "SECRETARY", "ACCOUNTANT"}),
}
_LABELS = {"max_students": "élèves", "max_teachers": "enseignants", "max_staff": "membres du personnel"}


def ai_enabled(settings: Optional[dict]) -> bool:
    return ((settings or {}).get(CAPACITY_KEY) or {}).get("ai_enabled") is not False


def plan_limits(db: Session, tenant: Tenant) -> dict[str, Optional[int]]:
    """Limites de l'offre en cours (ligne en base, sinon catalogue)."""
    slug = (tenant.subscription_plan or TRIAL_PLAN_SLUG).lower()
    row = db.query(SubscriptionPlan).filter(SubscriptionPlan.slug == slug, SubscriptionPlan.is_active.is_(True)).first()
    if row is not None:
        limits = {key: getattr(row, key) for key in PLAN_LIMIT_KEYS}
    else:
        catalog = PLANS_BY_SLUG.get(slug, PLANS_BY_SLUG[TRIAL_PLAN_SLUG])
        limits = {key: catalog[key] for key in PLAN_LIMIT_KEYS}
    return {**dict.fromkeys(LIMIT_KEYS), **limits}


def effective_limits(db: Session, tenant: Tenant) -> dict[str, Optional[int]]:
    """Limites réellement appliquées. Pour les élèves, celle que lisent le middleware et la création
    (``settings.quotas``) : elle peut différer de l'offre si l'offre n'a jamais été recopiée."""
    from app.middlewares.quota import tenant_quota_limit

    applied = {"max_students": tenant_quota_limit(db, tenant.id, "max_students")}
    return {**plan_limits(db, tenant), **applied, **custom_limits(tenant.settings)}


def _count_roles(db: Session, tenant_id, roles: Iterable[str]) -> int:
    return db.query(func.count(func.distinct(UserRole.user_id))).filter(
        UserRole.tenant_id == tenant_id, UserRole.role.in_(list(roles))).scalar() or 0


def current_period(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def ai_usage(db: Session, tenant_id) -> int:
    """Demandes IA du mois en cours (UTC)."""
    row = db.query(TenantQuotaUsage.ai_requests_count).filter(
        TenantQuotaUsage.tenant_id == tenant_id, TenantQuotaUsage.ai_period == current_period()).first()
    return row[0] if row else 0


def usage(db: Session, tenant_id) -> dict[str, int]:
    return {
        "max_students": db.query(func.count(Student.id)).filter(Student.tenant_id == tenant_id).scalar() or 0,
        **{key: _count_roles(db, tenant_id, roles) for key, roles in ROLE_LIMITS.items()},
        "max_ai_requests": ai_usage(db, tenant_id),
    }


def _lock(db: Session, tenant_id, key: str) -> None:
    # Même clé que enforce_student_quota : compte et création sérialisés jusqu'au commit.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"quota:{key}:{tenant_id}"})


def remaining(db: Session, tenant_id, key: str) -> Optional[int]:
    """Places restantes sous la limite PROPRE à l'école ; ``None`` = aucune limite propre.

    Verrouille la ressource jusqu'à la fin de la transaction. Les limites d'offre restent appliquées par
    leurs contrôles existants : ce module ne les étend à aucun autre chemin de création."""
    limits = custom_limits(db.query(Tenant.settings).filter(Tenant.id == tenant_id).scalar())
    limit = limits.get(key)
    if limit is None:
        return None
    _lock(db, tenant_id, key)
    used = (db.query(func.count(Student.id)).filter(Student.tenant_id == tenant_id).scalar() or 0
            if key == "max_students" else _count_roles(db, tenant_id, ROLE_LIMITS[key]))
    return max(limit - used, 0)


def limit_reached_message(key: str) -> str:
    return (f"Limite de {_LABELS[key]} atteinte pour votre établissement. "
            "Contactez Academy Guinéenne pour l'augmenter.")


def require_place(db: Session, tenant_id, key: str) -> None:
    if remaining(db, tenant_id, key) == 0:
        raise HTTPException(status_code=409, detail=limit_reached_message(key))


def require_role_places(db: Session, tenant_id, roles: Iterable[str], user_id=None) -> None:
    """Refuse un rôle d'enseignant ou de personnel au-delà de la limite propre à l'école.

    Un compte déjà compté dans la catégorie ne consomme pas de place supplémentaire."""
    wanted = set(roles)
    for key, group in ROLE_LIMITS.items():
        if not wanted & group:
            continue
        if user_id is not None and db.query(UserRole.id).filter(
                UserRole.tenant_id == tenant_id, UserRole.user_id == user_id, UserRole.role.in_(list(group))).first():
            continue
        require_place(db, tenant_id, key)


def consume_ai_request(tenant_id: str) -> None:
    """Compte une demande IA envoyée au fournisseur, ou la refuse (429) si le quota du mois est épuisé.

    Une seule instruction SQL : deux demandes simultanées ne dépassent pas le quota."""
    from app.core.database import worker_db_session

    with worker_db_session(tenant_id) as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).one()
        limit = effective_limits(db, tenant)["max_ai_requests"]
        counted = None
        if limit is None or limit > 0:
            if db.get_bind().dialect.name == "postgresql":
                from sqlalchemy.dialects.postgresql import insert
            else:
                from sqlalchemy.dialects.sqlite import insert
            table, period = TenantQuotaUsage.__table__, current_period()
            same_month = func.coalesce(table.c.ai_period, "") == period
            statement = insert(TenantQuotaUsage).values(tenant_id=tenant.id, ai_requests_count=1, ai_period=period)
            counted = db.execute(statement.on_conflict_do_update(
                index_elements=["tenant_id"],
                set_={"ai_requests_count": case((same_month, table.c.ai_requests_count + 1), else_=1), "ai_period": period},
                where=None if limit is None else or_(~same_month, table.c.ai_requests_count < limit),
            ).returning(table.c.ai_requests_count)).scalar()
            db.commit()
    if counted is None:
        raise HTTPException(status_code=429, detail=(
            "Le quota mensuel de l'assistant IA de votre établissement est atteint. "
            "Il se renouvelle le premier jour du mois."))


def require_ai_enabled(tenant_id: str) -> None:
    from app.core.database import AuthSessionLocal

    with AuthSessionLocal() as db:   # `tenants` n'a pas de RLS (même lecture que require_plan)
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant is not None and not ai_enabled(getattr(tenant, "settings", None)):
        raise HTTPException(status_code=403, detail="L'assistant IA est désactivé pour votre établissement.")


def _missing(settings: dict, *keys: str) -> list[str]:
    return [key for key in keys if not settings.get(key)]


def services_status(tenant_settings: Optional[dict], app_settings: Any, ai_provider: Optional[str]) -> dict[str, dict]:
    """Ce qui manque pour chaque service : noms de réglages seulement, jamais une valeur."""
    s = tenant_settings or {}
    whatsapp = _missing(s, "whatsappPhoneId", "whatsappAccessToken", "whatsappVerifyToken", "whatsappAppSecret")
    if s.get("whatsappEnabled") is False:
        whatsapp.append("whatsappEnabled")
    own_email = bool(s.get("resendApiKey") or (s.get("smtpHost") and s.get("smtpUser")))
    platform_email = bool(app_settings.RESEND_API_KEY or (app_settings.SMTP_HOST and app_settings.SMTP_USER))
    ai = [] if ai_provider else ["provider"]
    if not ai_enabled(s):
        ai.append("disabled")
    return {
        "whatsapp": {"ready": not whatsapp, "missing": whatsapp},
        # Invitations et mots de passe partent par la plateforme ; les avis aux familles par l'école.
        "platform_email": {"ready": platform_email, "missing": [] if platform_email else ["provider"]},
        "school_email": {"ready": own_email, "missing": [] if own_email else ["provider"]},
        "ai": {"ready": not ai, "missing": ai, "provider": ai_provider},
    }
