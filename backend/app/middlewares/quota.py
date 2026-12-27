"""Tenant quota enforcement middleware for Academy Guinéenne.

AUTORITÉ (audit stratégique 2026-08-16, incohérence interne #4) : ce
middleware et app/services/saas_quota_service.py::SaaSQuotaService
existent tous les deux et ne se parlent pas — trouvé lors de l'audit,
délibérément non fusionnés (le risque de resserrer silencieusement un
seuil déjà dépassé par un tenant existant, notamment le tenant pilote
payant, l'emportait sur le bénéfice de l'unification immédiate). Le
partage des responsabilités actuel, à respecter jusqu'à décision
explicite du produit :

- CE MIDDLEWARE fait autorité pour le blocage dur et immédiat (HTTP 429)
  sur 3 ressources seulement (élèves, enseignants, personnel), avec des
  seuils par défaut génériques (DEFAULT_QUOTAS ci-dessous) ou un
  override libre par tenant (tenant.settings.quotas) — jamais liés au
  plan d'abonnement réellement facturé. Fail open par design : une
  erreur de vérification laisse passer la requête plutôt que de bloquer
  un client sur un bug de quota.
- SaaSQuotaService fait autorité pour le reporting d'usage et la
  facturation — 6 ressources, seuils réellement dérivés du plan payé
  (SubscriptionPlan/TenantSubscription), mais n'applique aucun blocage
  dur par défaut (hard_enforce=False, choix Phase 4 assumé).

Un tenant peut donc dépasser son quota de plan facturé (visible dans
SaaSQuotaService) sans jamais être bloqué par ce middleware, tant que son
volume reste sous DEFAULT_QUOTAS ou son override JSON — c'est un état
connu, pas un oubli. Les relier (faire de ce middleware un simple
exécuteur du seuil réel du plan) est une décision produit à part
entière : elle rendrait l'enforcement plus strict pour tout tenant déjà
au-delà de son quota de plan, avec un risque réel de bloquer un client
payant en production sans préavis. Ne pas faire cette fusion sans
validation explicite et sans avoir d'abord confirmé l'usage réel du
tenant pilote face à son plan.

Enseignants et personnel : ce middleware ne les compte pas réellement
(aucune route ne crée de compte sous ces préfixes). Leurs limites, fixées
école par école par la plateforme, sont appliquées à l'attribution du rôle
(app/services/capacity.py::require_role_places).
"""
import logging
from fastapi.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

# Routes where quota should be checked (POST = resource creation)
QUOTA_ROUTES: dict[str, str] = {
    "/api/v1/students": "max_students",
    "/api/v1/teachers": "max_teachers",
    "/api/v1/staff": "max_staff",
}

DEFAULT_QUOTAS: dict[str, int] = {
    "max_students": 1000,
    "max_teachers": 100,
    "max_staff": 50,
    "max_storage_mb": 5120,
}


def tenant_quota_limit(db, tenant_id: str, quota_key: str) -> int | None:
    """Limite applicable à un établissement ; ``None`` = offre illimitée.

    Clé présente à None dans ``tenant.settings.quotas`` = illimité
    (apply_quota_limits) ; clé absente = limite par défaut.
    """
    from app.models.tenant import Tenant as _Tenant  # noqa: PLC0415
    from sqlalchemy import select as _sel  # noqa: PLC0415

    default = DEFAULT_QUOTAS.get(quota_key, 99_999)
    tenant = db.execute(_sel(_Tenant).where(_Tenant.id == tenant_id)).scalar_one_or_none()
    if tenant is None or not isinstance(getattr(tenant, "settings", None), dict):
        return default
    quotas = tenant.settings.get("quotas", {}) or {}
    if quota_key in quotas and quotas[quota_key] is None:
        return None
    return int(quotas.get(quota_key, default))


def enforce_student_quota(db, tenant_id: str) -> None:
    """Revérifie le quota d'élèves dans la transaction de création.

    Le middleware compte dans sa propre session, avant l'insertion : des
    créations simultanées passaient toutes son contrôle (REC 2026-12-07 :
    1 024 élèves pour une limite de 1 000). Ici, un verrou transactionnel
    PostgreSQL par établissement sérialise compte et insertion jusqu'au
    commit ; le compte voit donc les créations déjà validées.

    À appeler juste avant l'insertion, dans la session ``get_db`` (contexte
    RLS posé). Lève ``QuotaExceededError`` (429) si la limite est atteinte.
    Les erreurs de base de données ne sont pas masquées.
    """
    from sqlalchemy import func, select, text  # noqa: PLC0415
    from app.core.exceptions import QuotaExceededError  # noqa: PLC0415
    from app.models.student import Student  # noqa: PLC0415

    quota_key = "max_students"
    if db.get_bind().dialect.name == "postgresql":
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": f"quota:{quota_key}:{tenant_id}"},
        )
    limit = tenant_quota_limit(db, tenant_id, quota_key)
    if limit is None:
        return
    current = int(db.execute(
        select(func.count()).select_from(Student).where(Student.tenant_id == tenant_id)
    ).scalar() or 0)
    if current >= limit:
        logger.warning(
            "Quota exceeded",
            extra={"tenant_id": str(tenant_id), "quota_key": quota_key,
                   "current": current, "limit": limit, "stage": "transaction"},
        )
        raise QuotaExceededError(
            message=f"Tenant quota exceeded for {quota_key}: {current}/{limit}",
            details={"quota_key": quota_key, "current": current, "limit": limit},
        )


class QuotaMiddleware(BaseHTTPMiddleware):
    """
    Enforce per-tenant resource quotas on POST (creation) requests.

    Quota limits are read from ``tenant.settings.quotas`` JSON field.
    If the field is absent, the DEFAULT_QUOTAS are used.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        # Only enforce on resource-creation requests
        if request.method != "POST":
            return await call_next(request)

        quota_key: str | None = None
        for route_prefix, key in QUOTA_ROUTES.items():
            if request.url.path.startswith(route_prefix):
                quota_key = key
                break

        if not quota_key:
            return await call_next(request)

        tenant_id = getattr(request.state, "tenant_id", None)
        if not tenant_id:
            return await call_next(request)

        try:
            # SQL synchrone hors de la boucle d'événements (DB-POOL-DEADLOCK-01) :
            # une attente du pool ici gelait toutes les requêtes du processus.
            exceeded, current, limit = await self._check_quota(request, tenant_id, quota_key)
            if exceeded:
                request_id = getattr(request.state, "request_id", "-")
                logger.warning(
                    "Quota exceeded",
                    extra={
                        "tenant_id": str(tenant_id),
                        "quota_key": quota_key,
                        "current": current,
                        "limit": limit,
                        "request_id": request_id,
                    },
                )
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": "QUOTA_EXCEEDED",
                        "message": (
                            f"Tenant quota exceeded for {quota_key}: "
                            f"{current}/{limit}"
                        ),
                        "quota_key": quota_key,
                        "current": current,
                        "limit": limit,
                    },
                )
        except Exception as exc:  # noqa: BLE001
            # Fail open: allow request if quota check fails
            logger.warning("Quota check failed (allowing request): %s", exc)

        return await call_next(request)

    # ------------------------------------------------------------------
    async def _check_quota(
        self, request: Request, tenant_id: str, quota_key: str
    ) -> tuple[bool, int, int]:
        """Return ``(is_exceeded, current_count, limit)``."""
        return await run_in_threadpool(self._check_quota_sync, tenant_id, quota_key)

    def _check_quota_sync(self, tenant_id: str, quota_key: str) -> tuple[bool, int, int]:
        """Return ``(is_exceeded, current_count, limit)``."""
        from app.core.database import SessionLocal as _SL

        limit: int = DEFAULT_QUOTAS.get(quota_key, 99_999)
        unlimited = False
        try:
            with _SL() as _db:
                tenant_limit = tenant_quota_limit(_db, tenant_id, quota_key)
            if tenant_limit is None:
                unlimited = True
            else:
                limit = tenant_limit
        except Exception:
            pass  # Fail open with default quotas

        if unlimited:
            return False, 0, 0

        current = self._count_resources(tenant_id, quota_key)
        return current >= limit, current, limit

    @staticmethod
    def _count_resources(tenant_id: str, quota_key: str) -> int:
        """Count existing tenant resources for the given quota key.

        Uses its own DB session to avoid depending on middleware-injected state.
        """
        from sqlalchemy import select, func  # noqa: PLC0415
        # SECURITY (worker RLS tenant-context propagation, docs/POSTGRES_APP_ROLE.md):
        # this runs outside get_db()'s request cycle (its own docstring above
        # says so - "avoid depending on middleware-injected state"), so it
        # needs the same explicit tenant context as an ARQ job. Under the
        # current superuser database role this was invisible; under the
        # restricted role every count silently returns 0 (RLS hides every
        # row with no context set), which fails this quota check OPEN by
        # accident on every single call, not just on a real error — the
        # opposite of what its own "fail open by design" comment above
        # intends for actual failures.
        from app.core.database import worker_db_session  # noqa: PLC0415

        try:
            if quota_key == "max_students":
                from app.models.student import Student  # noqa: PLC0415

                with worker_db_session(tenant_id) as db:
                    result = db.execute(
                        select(func.count()).where(Student.tenant_id == tenant_id)
                    )
                    return int(result.scalar() or 0)

            if quota_key == "max_teachers":
                # No Teacher model exists yet; return 0
                return 0

            if quota_key == "max_staff":
                # No dedicated staff model; count users with STAFF role
                from sqlalchemy import text  # noqa: PLC0415
                with worker_db_session(tenant_id) as db:
                    result = db.execute(
                        text("SELECT COUNT(*) FROM user_roles WHERE role = 'STAFF' AND tenant_id = :tid"),
                        {"tid": tenant_id},
                    )
                    return int(result.scalar() or 0)

        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not count resources for quota check: %s", exc)

        return 0
