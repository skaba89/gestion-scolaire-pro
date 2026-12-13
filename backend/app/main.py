import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.core.config import enforce_bootstrap_secret, settings
from app.core.gc_tuning import freeze_startup_heap, unfreeze_startup_heap
from app.core.client_ip import get_client_ip, get_client_ip_or_load_test_bypass

# Fail-closed avant de construire l'application : sans BOOTSTRAP_SECRET solide
# (hors DEBUG), l'API refuse de démarrer. Le worker ARQ n'importe pas ce module.
enforce_bootstrap_secret()

# ─── Sentry — initialisation avant tout le reste ─────────────────────────────
def _init_sentry() -> None:
    """Initialise Sentry si SENTRY_DSN est configuré."""
    if not settings.SENTRY_DSN:
        return
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        from sentry_sdk.integrations.redis import RedisIntegration

        def _scrub_sensitive(event, hint):
            """Supprimer les données sensibles avant envoi à Sentry (RGPD)."""
            if "request" in event:
                headers = event["request"].get("headers", {})
                for sensitive_header in ("authorization", "x-tenant-id", "cookie"):
                    headers.pop(sensitive_header, None)
            return event

        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            environment=settings.SENTRY_ENVIRONMENT,
            integrations=[
                FastApiIntegration(transaction_style="endpoint"),
                SqlalchemyIntegration(),
                RedisIntegration(),
            ],
            traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
            send_default_pii=False,  # RGPD : jamais de données personnelles
            before_send=_scrub_sensitive,
        )
        logging.getLogger(__name__).info(
            "Sentry initialized (env=%s, sample_rate=%.2f)",
            settings.SENTRY_ENVIRONMENT,
            settings.SENTRY_TRACES_SAMPLE_RATE,
        )
    except ImportError:
        logging.getLogger(__name__).warning(
            "sentry-sdk not installed — skipping Sentry init. "
            "Add sentry-sdk[fastapi,sqlalchemy] to requirements.txt."
        )


_init_sentry()
from app.core.logging_config import setup_logging
from sqlalchemy.exc import DataError as SQLAlchemyDataError
from app.core.exceptions import (
    SchoolFlowException,
    schoolflow_exception_handler,
    http_exception_handler,
    unhandled_exception_handler,
    data_error_handler,
)
from app.middlewares.tenant import TenantMiddleware
from app.middlewares.request_id import RequestIDMiddleware
from app.middlewares.metrics import MetricsMiddleware, metrics_endpoint
from app.middlewares.quota import QuotaMiddleware
from app.api.v1.router import api_router
from fastapi.exceptions import HTTPException

setup_logging(level=settings.LOG_LEVEL)
logger = logging.getLogger(__name__)

# Proxy-aware client-IP resolution moved to app/core/client_ip.py
# (2026-08-28) so every OTHER slowapi Limiter in the codebase — one per
# endpoint module needing its own rate limit — can import the same,
# already-fixed logic instead of each defining its own (which is exactly
# how 11 of them ended up using slowapi's raw get_remote_address, still
# silently bucketing every visitor behind Render's proxy into one shared
# rate-limit counter; see that module's docstring for the full incident
# history). `_get_client_ip` kept as a local alias — it's the name
# tests/test_client_ip_trust.py imports from app.main, and other code in
# this file may still reference it by that name below.
_get_client_ip = get_client_ip

limiter = Limiter(
    # national-readiness audit, 2026-09: was _get_client_ip (plain IP,
    # kept above unchanged for test_client_ip_trust.py) — a real k6 load
    # campaign (load-tests/campaign.js) generates every request from ONE
    # source IP, so this 100/minute default alone drowned a 5-VU smoke
    # run in ~49% 429s before the app's actual capacity was ever
    # exercised. get_client_ip_or_load_test_bypass shares the exact same
    # X-Load-Test-Token bypass already audited for the login limiter in
    # auth.py (inert unless LOAD_TEST_BYPASS_SECRET is deliberately set
    # and not expired) — see app/core/client_ip.py for the full rationale.
    key_func=get_client_ip_or_load_test_bypass,
    default_limits=["100/minute"],
    headers_enabled=True,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── STARTUP ──
    logger.info("Academy Guinéenne API starting up: release_sha=%s environment=%s", settings.RELEASE_SHA, settings.SENTRY_ENVIRONMENT)

    # ARCHITECTURE (Azure one-shot migrations, P0): the API/worker used to
    # run Alembic itself at every startup (guarded by
    # SCHOOLFLOW_MIGRATIONS_DONE so gunicorn's workers wouldn't race each
    # other), PLUS two separate raw-DDL fallbacks below this comment
    # (ensure_operational_tables(), and mfa.py's now-removed
    # _ensure_mfa_tables()). All of that ran under whatever role
    # DATABASE_URL_SYNC pointed at — harmless under a superuser, a hard
    # requirement violation under a restricted role with no DDL grants at
    # all (schoolflow_app, NOSUPERUSER NOBYPASSRLS — see
    # infra/azure/sql/create_app_role.sql, docs/POSTGRES_APP_ROLE.md).
    #
    # Schema changes are now applied EXCLUSIVELY by a dedicated, one-shot
    # migration step (Azure Container Apps Job in production; `alembic
    # upgrade head` run by hand for local dev — see
    # docs/AZURE_ONE_SHOT_MIGRATIONS.md) using DATABASE_URL_MIGRATIONS
    # (the admin/migrator role), BEFORE the API or worker are ever started
    # with the new code. The API/worker never run Alembic and never
    # execute DDL of any kind at startup — they only verify, via
    # _check_alembic_revision() below (also surfaced on /health/ready),
    # that the schema they're about to serve is the one they expect, and
    # refuse to report ready if it is not. They never try to fix it
    # themselves.
    #
    # create_all() is the ONE exception, unchanged: SQLite is dev/test-only
    # (docker-compose/CI never point Alembic's admin/app roles at
    # different SQLite files — there is only one role, one file, no DDL
    # permission boundary to protect), and every SQLite-backed test suite
    # in this repo already relies on create_all() populating a fresh
    # in-memory/temp-file DB per run rather than running the full Alembic
    # chain — switching that now would be a much larger, unrelated change.
    from app.core.database import Base, engine
    import app.models  # noqa: F401 — ensure all models are registered

    if settings.is_sqlite:
        try:
            Base.metadata.create_all(bind=engine)
            logger.info("SQLite dev mode: Base.metadata.create_all succeeded")
        except Exception as create_err:
            logger.error("SQLite table creation failed: %s", create_err)
    else:
        revision_status = _check_alembic_revision()
        if revision_status.get("status") == "outdated":
            logger.critical(
                "Database schema is BEHIND the code being started (db=%s, expected=%s). "
                "Refusing to start. Run the one-shot migration job "
                "(`alembic upgrade head` against DATABASE_URL_MIGRATIONS) before "
                "redeploying — see docs/AZURE_ONE_SHOT_MIGRATIONS.md. "
                "This process will NEVER run migrations or DDL itself.",
                revision_status.get("db_revision"), revision_status.get("head_revision"),
            )
            raise SystemExit(1)
        elif revision_status.get("status") == "incompatible":
            logger.critical(
                "Database schema is AHEAD of the code being started without a proven "
                "backward-compatible chain (db=%s, code head=%s): %s. Refusing to start — "
                "deploy the code matching the database (see docs/runbooks/appservice-migrations.md).",
                revision_status.get("db_revision"), revision_status.get("head_revision"),
                revision_status.get("detail"),
            )
            raise SystemExit(1)
        elif revision_status.get("status") == "ahead_compatible":
            logger.warning(
                "Database schema is %s migration(s) ahead of this code (db=%s, code head=%s), "
                "all recorded as backward compatible — starting. Deploy the matching release.",
                revision_status.get("ahead_by"), revision_status.get("db_revision"),
                revision_status.get("head_revision"),
            )
        elif revision_status.get("status") == "unknown":
            logger.warning(
                "Could not verify the DB schema revision at startup (%s) — "
                "proceeding, but /health/ready will keep reporting this.",
                revision_status.get("detail"),
            )
        else:
            logger.info("Database schema revision verified up to date (%s)", revision_status.get("db_revision"))

    # Auto-create super admin if no admin exists
    try:
        from app.core.database import SessionLocal
        from app.models.user import User
        from app.core.security import get_password_hash
        from sqlalchemy import text
        import uuid

        db = SessionLocal()
        try:
            if not settings.is_sqlite:
                # Backfill: set username = email prefix for any users with NULL username
                try:
                    db.execute(text(
                        "UPDATE users SET username = SPLIT_PART(email, '@', 1) "
                        "WHERE username IS NULL AND email IS NOT NULL"
                    ))
                    db.commit()
                except Exception:
                    db.rollback()

            admin_email = (settings.ADMIN_DEFAULT_EMAIL or "admin@schoolflow.local").strip().lower()
            admin_password = settings.ADMIN_DEFAULT_PASSWORD
            # SECURITY FIX: Refuse to use a hardcoded fallback password.
            # If no password is configured or it's too weak, skip admin creation.
            if not admin_password or len(admin_password) < 8:
                logger.critical(
                    "ADMIN_DEFAULT_PASSWORD not set or too short (min 8 chars). "
                    "Refusing to create admin user."
                )
                # Don't exit — just skip admin creation, the bootstrap endpoint can create one later
                admin_password = None

            existing = db.query(User).filter(User.email == admin_email).first()
            if not existing:
                if not admin_password:
                    logger.warning(
                        "ADMIN_DEFAULT_PASSWORD not configured. "
                        "Super admin not created. Use the /api/v1/auth/bootstrap/ endpoint."
                    )
                else:
                    admin_id = str(uuid.uuid4())
                    admin = User(
                        id=admin_id,
                        email=admin_email,
                        username="admin",
                        password_hash=get_password_hash(admin_password),
                        first_name="Super",
                        last_name="Admin",
                        is_active=True,
                        is_superuser=True,
                        tenant_id=None,
                    )
                    db.add(admin)
                    db.flush()
                    db.execute(
                        text("INSERT INTO user_roles (id, user_id, role, tenant_id, created_at, updated_at) "
                             "VALUES (:id, :uid, 'SUPER_ADMIN', NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
                        {"id": str(uuid.uuid4()), "uid": admin_id}
                    )
                    db.commit()
                    logger.info("Auto-created super admin: %s", admin_email)
            else:
                # Update admin password if ADMIN_DEFAULT_PASSWORD is explicitly set.
                # Uses bcrypt check to avoid unnecessary hash rewrites when the
                # password hasn't actually changed.
                needs_update = False
                if not existing.password_hash:
                    needs_update = True
                    logger.info("Super admin has NULL password_hash, resetting...")
                elif admin_password and len(admin_password) >= 8:
                    # Verify current hash matches ADMIN_DEFAULT_PASSWORD
                    from passlib.context import CryptContext
                    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
                    if not pwd_context.verify(admin_password, existing.password_hash):
                        needs_update = True
                        logger.info("Super admin password differs from ADMIN_DEFAULT_PASSWORD, updating...")

                # Fix users missing username (column added after initial migration)
                if not getattr(existing, "username", None):
                    existing.username = admin_email.split("@")[0]
                    needs_update = True
                    logger.info("Super admin username was NULL, set to '%s'", existing.username)

                if needs_update and admin_password and len(admin_password) >= 8:
                    existing.password_hash = get_password_hash(admin_password)
                    existing.is_active = True
                    existing.is_superuser = True
                    db.commit()
                    logger.info("Super admin password updated successfully")
                elif needs_update:
                    logger.warning(
                        "Super admin needs password reset but ADMIN_DEFAULT_PASSWORD is not set "
                        "or too short. Use the /api/v1/auth/bootstrap/ endpoint."
                    )
                else:
                    logger.info("Super admin already exists, password OK, skipping")
        finally:
            db.close()
    except Exception as admin_err:
        logger.warning("Super admin auto-creation skipped: %s", admin_err)

    # SECURITY (institutional-readiness, docs/SECURITY_MODEL.md P1): Row-Level
    # Security is enabled on tenant tables, but PostgreSQL grants BYPASSRLS
    # implicitly to any superuser role — ENABLE/FORCE RLS does not matter for
    # such a role. If the application's own connection role is a superuser
    # (true of the local Docker `schoolflow` role, by design, for migrations),
    # tenant isolation falls back entirely to the application's own
    # `WHERE tenant_id = ...` filtering with no database-level second line of
    # defense. Logged at every startup — deliberately not gated behind a
    # dashboard click — so this can never silently go unverified on a real
    # deployment. See also GET /platform/security/database-role/.
    if not settings.is_sqlite:
        try:
            from app.core.database import SessionLocal as _SessionLocal
            from sqlalchemy import text as _text

            db = _SessionLocal()
            try:
                role_row = db.execute(_text(
                    "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
                )).mappings().first()
                if role_row and (role_row["rolsuper"] or role_row["rolbypassrls"]):
                    logger.critical(
                        "SECURITY: le rôle PostgreSQL applicatif '%s' contourne le "
                        "Row-Level Security (rolsuper=%s, rolbypassrls=%s) — "
                        "l'isolation entre établissements repose uniquement sur le "
                        "filtrage applicatif tenant_id, sans second rempart au niveau "
                        "base de données. Voir docs/SECURITY_MODEL.md avant tout "
                        "déploiement institutionnel.",
                        role_row["rolname"], role_row["rolsuper"], role_row["rolbypassrls"],
                    )
                elif role_row:
                    logger.info(
                        "Rôle PostgreSQL applicatif '%s' : Row-Level Security effectif "
                        "(ni superutilisateur, ni BYPASSRLS).",
                        role_row["rolname"],
                    )
            finally:
                db.close()
        except Exception as role_check_err:
            logger.warning(
                "Vérification du rôle PostgreSQL (RLS/superutilisateur) impossible "
                "au démarrage: %s", role_check_err,
            )

    logger.info(
        "Academy Guinéenne API started",
        extra={"debug": settings.DEBUG, "log_level": settings.LOG_LEVEL},
    )

    # En dernier : tout ce qui vit jusqu'à l'arrêt du processus est déjà alloué.
    freeze_startup_heap()

    yield  # App is running

    # ── SHUTDOWN ──
    unfreeze_startup_heap()
    logger.info("Academy Guinéenne API shutting down...")
    try:
        from app.core.cache import redis_client
        if redis_client._client is not None:
            await redis_client._client.close()
            logger.info("Redis connection closed")
    except Exception as e:
        logger.warning("Redis shutdown cleanup failed: %s", e)
    try:
        engine.dispose()
        logger.info("Database engine disposed")
    except Exception as e:
        logger.warning("Database shutdown cleanup failed: %s", e)
    logger.info("Academy Guinéenne API shutdown complete")


app = FastAPI(
    title=settings.PROJECT_NAME,
    lifespan=lifespan,
    description="""
## Academy Guinéenne — School Management System API

A comprehensive REST API for managing schools, students, teachers, grades,
attendance, messaging, admissions and more.

### Authentication
All protected endpoints require a valid native JWT Bearer token except public endpoints.

### Multi-Tenancy
Academy Guinéenne is fully multi-tenant. Every request is automatically scoped to
the authenticated user's tenant via the `X-Tenant-ID` header.

### Rate Limiting
Default: **100 requests / minute** per IP. Rate-limit headers (`X-RateLimit-*`)
are included in every response.

### Observability
Prometheus metrics are available at `GET /metrics`.
Every response includes an `X-Request-ID` header for distributed tracing.
    """,
    version=settings.APP_VERSION,
    contact={
        "name": "Academy Guinéenne Support",
        "url": "https://schoolflowpro.com/support",
    },
    license_info={"name": "Proprietary"},
    openapi_tags=[
        {"name": "health", "description": "Health-check endpoints"},
        {"name": "auth", "description": "Authentication and authorization"},
        {"name": "students", "description": "Student management"},
        {"name": "teachers", "description": "Teacher management"},
        {"name": "grades", "description": "Grade and assessment management"},
        {"name": "attendance", "description": "Attendance tracking"},
        {"name": "classes", "description": "Classroom management"},
        {"name": "messages", "description": "Internal messaging system"},
        {"name": "announcements", "description": "School announcements"},
        {"name": "homework", "description": "Homework assignments"},
        {"name": "admissions", "description": "Admissions workflow"},
        {"name": "tenants", "description": "Tenant (school) management"},
        {"name": "users", "description": "User account management"},
        {"name": "dashboard", "description": "Dashboard statistics and KPIs"},
        {"name": "notifications", "description": "Push notifications"},
        {"name": "analytics", "description": "Analytics and reporting"},
        {"name": "audit", "description": "Audit log"},
    ],
    openapi_url=f"{settings.API_V1_STR}/openapi.json" if settings.DEBUG else None,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
)

app.add_exception_handler(SchoolFlowException, schoolflow_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(Exception, unhandled_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(SQLAlchemyDataError, data_error_handler)  # type: ignore[arg-type]

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ─── CORS Middleware (MUST be first / outermost) ──────────────────────────
# In Starlette, the first middleware added is the outermost — it processes
# every request before any other middleware can interfere.  CORS *must*
# handle OPTIONS preflight requests at the outermost layer.
def _normalize_cors_origins(raw_origins) -> list[str]:
    """Split/coerce BACKEND_CORS_ORIGINS into a clean origin list.

    FIX: ensures https:// prefix is present — Render's fromService.host
    returns bare hostnames (e.g. "site.onrender.com") but the browser
    sends "Origin: https://site.onrender.com".
    """
    if isinstance(raw_origins, str):
        origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    else:
        origins = [str(o) for o in raw_origins]

    normalized = []
    for o in origins:
        if o and not o.startswith(("http://", "https://", "*")):
            o = f"https://{o}"
        normalized.append(o)
    return normalized


def _reject_wildcard_origin(origins: list[str]) -> None:
    """SECURITY FIX (institutional-readiness audit, 2026-09, 8th sweep):
    "*" used to be exempted from the https:// coercion above but never
    actually rejected — BACKEND_CORS_ORIGINS=* (a plausible operator
    misconfiguration) reached CORSMiddleware as origins=["*"] with
    allow_credentials=True still forced True below. Starlette special-
    cases that exact combination by reflecting the caller's own Origin
    header with Access-Control-Allow-Credentials: true — i.e. "any
    origin, with credentials" for every request, the opposite of what a
    since-corrected comment here previously (wrongly) claimed was
    "impossible". Bearer-token-only auth (no cookies, confirmed: no
    set_cookie() anywhere in this codebase) limits today's
    exploitability, but this closes the gap outright rather than relying
    on that as the only safety net."""
    if "*" in origins:
        raise ValueError(
            "BACKEND_CORS_ORIGINS must not contain a wildcard \"*\" — "
            "list explicit origins instead. Refusing to start with a "
            "wildcard origin combined with allow_credentials=True."
        )


origins = []
if settings.BACKEND_CORS_ORIGINS:
    origins = _normalize_cors_origins(settings.BACKEND_CORS_ORIGINS)
    try:
        _reject_wildcard_origin(origins)
    except ValueError as exc:
        logger.critical("CORS: %s", exc)
        raise SystemExit(1)

# Si aucune origine configurée : defaults sécurisés (jamais "*")
if not origins:
    if settings.DEBUG:
        # DEBUG : localhost uniquement — jamais de wildcard
        origins = [
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
        ]
        logger.warning(
            "CORS: BACKEND_CORS_ORIGINS not set — using localhost defaults (DEBUG mode). "
            "Set BACKEND_CORS_ORIGINS before deploying to production."
        )
    else:
        # Production sans BACKEND_CORS_ORIGINS : refus de démarrage
        logger.critical(
            "CORS: BACKEND_CORS_ORIGINS is required in production (DEBUG=False). "
            "Set it to your frontend URL, e.g.: https://yourapp.netlify.app"
        )
        raise SystemExit(1)

# SECURITY: Bearer tokens → pas de cookies → allow_credentials peut rester True
# sauf si on a le wildcard (impossible désormais)
allow_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    # X-Idempotency-Key : envoyé par la file hors-ligne (présences) et par
    # l'encaissement (core/idempotency.py). Absent d'ici, tout navigateur
    # d'une autre origine (app Capacitor, front séparé) bloque la requête au
    # pré-vol CORS — elle n'atteint jamais l'API.
    allow_headers=["Authorization", "X-Tenant-ID", "Content-Type", "X-Request-ID", "Accept", "X-Idempotency-Key"],
    # X-Total-Count: pagination header on GET /tenants/ and /tenants/public/
    # (see tenants.py) — without it here, browsers strip the header from the
    # JS-visible response and the frontend can never read the real total.
    expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-Request-ID", "X-Total-Count"],
)

# Store allowed origins on app state so exception handlers can use them for CORS
app.state._cors_allowed_origins = origins

# ─── Application middlewares (inner layers) ───────────────────────────────
app.add_middleware(RequestIDMiddleware)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(QuotaMiddleware)
app.add_middleware(TenantMiddleware)


# ─── Token Version Validation Middleware ────────────────────────────────
@app.middleware("http")
async def token_version_middleware(request: Request, call_next):
    """Validate JWT token version for authenticated requests.

    After a user calls logout-all, their token version is bumped in Redis.
    This middleware checks every authenticated request's token version
    against Redis, rejecting stale tokens with 401 Unauthorized.
    This ensures logout-all is enforced globally without modifying each endpoint.
    """
    # Skip non-API paths and health/docs
    path = request.url.path
    if not path.startswith(settings.API_V1_STR):
        return await call_next(request)

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token_str = auth_header.split(" ")[1]
        try:
            import jwt as jwt_lib
            payload = jwt_lib.decode(
                token_str,
                settings.SECRET_KEY,
                algorithms=[settings.ALGORITHM],
                options={"verify_exp": True},  # Always verify token expiry
                audience="schoolflow-api",
                issuer="schoolflow-pro",
            )
            token_version = payload.get("tv", 0)
            user_id = payload.get("sub")
            if token_version and token_version > 0 and user_id:
                from app.core.security import _get_token_version_from_redis
                current_version = await _get_token_version_from_redis(user_id)
                if current_version > token_version:
                    logger.info(
                        "Token version rejected via middleware: token=%d, current=%d, user=%s",
                        token_version, current_version, user_id,
                    )
                    from fastapi.responses import JSONResponse
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "Token has been invalidated (logged out from all devices)"},
                        headers={"WWW-Authenticate": "Bearer"},
                    )
        except Exception:
            # Token parsing failed — let the endpoint dependency handle it
            pass

    return await call_next(request)


# ─── Security Headers Middleware ──────────────────────────────────────────
@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Add security headers to every response.

    - Strict-Transport-Security (HSTS): Force HTTPS for 1 year, include subdomains
    - X-Content-Type-Options: Prevent MIME type sniffing
    - X-Frame-Options: Prevent clickjacking (DENY = never allow framing)
    - X-XSS-Protection: Legacy XSS filter for older browsers
    - Referrer-Policy: Limit referrer leakage
    - Permissions-Policy: Restrict browser features
    """
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # CSP: Allow API responses to include image URLs from any origin (logos, uploads)
    # while still blocking framing (clickjacking protection via frame-ancestors).
    # The backend serves JSON + static uploads, not HTML, so default-src 'none' is
    # too restrictive — it blocks browsers from loading images from our own /uploads/.
    # CSP for an API backend: only frame-ancestors matters (prevent clickjacking).
    # Do NOT set connect-src or default-src — the browser applies the API's CSP
    # to the calling page, which breaks cross-origin frontend→backend requests.
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


# Registered last so it is the OUTERMOST layer: requests short-circuited by
# TenantMiddleware or token-version checks (401/403) must still be counted in
# http_requests_total / authz_denied_total — that traffic is exactly what
# brute-force and cross-tenant-probe alerting needs to see.
app.add_middleware(MetricsMiddleware)


@app.get("/", include_in_schema=False)
def root():
    return {
        "message": "Academy Guinéenne API is operational",
        "service": "Academy Guinéenne API",
        "version": settings.APP_VERSION,
        "status": "operational",
        "docs": "/docs" if settings.DEBUG else None,
        "health": "/health/ready",
        "liveness": "/health/live",
        "api": settings.API_V1_STR,
    }


def _check_database_and_rls() -> tuple[str, str]:
    """Check PostgreSQL connectivity and every tenant table's RLS policy."""
    from app.core.database import SessionLocal
    from sqlalchemy import text as sa_text

    try:
        with SessionLocal() as _db:
            _db.execute(sa_text("SELECT 1"))
    except Exception as exc:
        logger.warning("Readiness database check failed: %s", exc)
        return "unreachable", "unknown"

    if settings.is_sqlite:
        return "connected", "skipped"

    try:
        with SessionLocal() as _db:
            scoped_tables, unprotected_tables = _db.execute(sa_text("""
                SELECT
                    count(*) AS scoped_tables,
                    count(*) FILTER (
                        WHERE NOT cls.relrowsecurity
                           OR NOT cls.relforcerowsecurity
                           OR NOT EXISTS (
                               SELECT 1
                               FROM pg_policy pol
                               WHERE pol.polrelid = cls.oid
                                 AND (
                                     COALESCE(
                                         pg_get_expr(pol.polqual, pol.polrelid),
                                         ''
                                     ) LIKE '%app.current_tenant_id%'
                                     OR COALESCE(
                                         pg_get_expr(pol.polwithcheck, pol.polrelid),
                                         ''
                                     ) LIKE '%app.current_tenant_id%'
                                 )
                           )
                    ) AS unprotected_tables
                FROM pg_class cls
                JOIN pg_namespace ns ON ns.oid = cls.relnamespace
                WHERE ns.nspname = 'public'
                  AND cls.relkind IN ('r', 'p')
                  AND EXISTS (
                      SELECT 1
                      FROM pg_attribute attr
                      WHERE attr.attrelid = cls.oid
                        AND attr.attname = 'tenant_id'
                        AND NOT attr.attisdropped
                  )
            """)).one()
        if scoped_tables == 0:
            return "connected", "missing"
        return "connected", "active" if unprotected_tables == 0 else "disabled"
    except Exception as exc:
        logger.warning("Readiness RLS check failed: %s", exc)
        return "connected", "unknown"


def _check_rls_bypass_role() -> dict:
    """Does the role this app actually connects with bypass RLS entirely?

    Audit stratégique (2026-08-16), incohérence interne — flagged for a
    while as a comment in core/ministry.py rather than an automated check:
    _check_database_and_rls() above confirms every tenant-scoped table has
    RLS enabled, forced, and a policy referencing app.current_tenant_id —
    but a PostgreSQL superuser (`rolsuper`) or any role explicitly granted
    BYPASSRLS ignores every one of those guarantees unconditionally, FORCE
    ROW LEVEL SECURITY notwithstanding. Policies being correctly configured
    proves nothing about actual isolation if the connecting role itself
    walks straight through them. This turns "someone should run this SQL
    by hand against production one day" into something checked on every
    call to this diagnostic endpoint instead.
    """
    from app.core.database import SessionLocal
    from sqlalchemy import text as sa_text

    if settings.is_sqlite:
        return {"status": "skipped", "detail": "SQLite (dev) — no Postgres roles to check"}

    try:
        with SessionLocal() as _db:
            row = _db.execute(sa_text(
                "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            )).mappings().first()
        if not row:
            return {"status": "unknown", "detail": "current_user not found in pg_roles"}
        bypasses = bool(row["rolsuper"]) or bool(row["rolbypassrls"])
        return {
            "status": "bypassed" if bypasses else "enforced",
            "role": row["rolname"],
            "rolsuper": bool(row["rolsuper"]),
            "rolbypassrls": bool(row["rolbypassrls"]),
        }
    except Exception as exc:
        logger.warning("Deep health check: RLS bypass-role check failed: %s", exc)
        return {"status": "unknown", "detail": str(exc)}


async def _check_cache_readiness() -> str:
    """Bound Redis readiness latency so a failed cache cannot hang the probe."""
    try:
        from app.core.cache import redis_client

        client = await redis_client.client
        await asyncio.wait_for(client.ping(), timeout=2.0)
        return "connected"
    except Exception as exc:
        logger.warning("Readiness Redis check failed: %s", exc)
        return "unreachable"


async def _check_storage_readiness() -> str:
    """Durable-storage readiness. Checks whichever backend
    storage_client actually selected (Azure Blob > MinIO > local — see
    app/core/storage.py::StorageClient), reporting "disabled" (not a
    failure) only when the active backend is the local-disk fallback,
    which needs no reachability check. In a strict environment
    (ENVIRONMENT=staging/production) storage_client already refused to
    start at all if Azure Blob wasn't configured, so reaching this
    function on that path means Azure Blob WAS configured — "unreachable"
    here means the credential/container stopped working at runtime
    (network blip, RBAC revoked, container deleted), not a config gap.
    """
    from app.core.storage import storage_client

    try:
        if storage_client._azure.enabled:
            reachable = await asyncio.wait_for(
                asyncio.to_thread(storage_client._azure.check_reachable),
                timeout=2.0,
            )
            return "connected" if reachable else "unreachable"

        minio = storage_client._minio
        if not minio.enabled:
            return "disabled"
        return await asyncio.wait_for(
            asyncio.to_thread(minio.client.bucket_exists, minio.bucket_name),
            timeout=2.0,
        ) and "connected" or "unreachable"
    except Exception as exc:
        # SECURITY: log only the exception type — an Azure SDK auth error
        # can otherwise embed a SAS token or connection string in str(exc).
        logger.warning("Readiness storage check failed (%s): %s", storage_client.backend_name, type(exc).__name__)
        return "unreachable"


def _readiness_is_healthy(
    *,
    database: str,
    cache: str,
    rls: str,
    storage: str,
    schema: str,
    is_sqlite: bool,
) -> bool:
    if database != "connected":
        return False
    if is_sqlite:
        return True
    if storage == "unreachable":
        return False
    # ARCHITECTURE (Azure one-shot migrations, P0): the API/worker never
    # run Alembic themselves any more (see the lifespan comment above) —
    # this is the enforcement point instead. "outdated" (a confirmed,
    # known-wrong revision) fails readiness outright, matching "a
    # non-migrated DB must lead to /health/ready -> non-ready, never to
    # the API silently fixing the schema itself". "unknown" (transient
    # connectivity blip, or the alembic_version table itself missing on a
    # genuinely fresh/never-migrated DB) is treated the same as
    # "outdated" here — readiness is the one place this repo has decided
    # to fail closed on an unverifiable schema state, unlike the lifespan
    # startup check above, which only hard-exits on a CONFIRMED mismatch
    # and merely warns on "unknown" so a transient blip at container boot
    # doesn't crash-loop the whole process.
    # P2: "ahead_compatible" (DB ahead only through migrations recorded as
    # backward compatible, app/core/schema_compat.py) is servable — that is
    # the normal state between `alembic upgrade` and the deploy of the
    # matching release. "incompatible" fails like "outdated".
    if schema not in ("up_to_date", "ahead_compatible", "skipped"):
        return False
    return cache == "connected" and rls == "active"


@app.get("/health/live", tags=["Health"], summary="Liveness probe")
async def liveness_check():
    """Report only that the API process can serve requests."""
    return JSONResponse(
        status_code=200,
        headers={"Cache-Control": "no-store"},
        content={"status": "alive", "version": settings.APP_VERSION, "release_sha": settings.RELEASE_SHA},
    )


@app.get("/health/ready", tags=["Health"], summary="Readiness probe")
async def readiness_check():
    """Require every production-critical dependency before receiving traffic."""
    from app.core.storage import storage_client

    db_status, rls_status = await asyncio.to_thread(_check_database_and_rls)
    redis_status = await _check_cache_readiness()
    storage_status = await _check_storage_readiness()
    if settings.is_sqlite:
        schema_status = {"status": "skipped"}
    else:
        schema_status = await asyncio.to_thread(_check_alembic_revision)
    healthy = _readiness_is_healthy(
        database=db_status,
        cache=redis_status,
        rls=rls_status,
        storage=storage_status,
        schema=schema_status.get("status", "unknown"),
        is_sqlite=settings.is_sqlite,
    )

    return JSONResponse(
        status_code=200 if healthy else 503,
        headers={"Cache-Control": "no-store"},
        content={
            "status": "healthy" if healthy else "unhealthy",
            "version": settings.APP_VERSION,
            "release_sha": settings.RELEASE_SHA,
            "components": {
                "database": db_status,
                "cache": redis_status,
                "rls": rls_status,
                "storage": storage_status,
                "storage_backend": storage_client.backend_name,
                # SECURITY: only the coarse status + revision ids, never a
                # connection string or any credential — same "no secret in
                # a health response" bar as every other component here.
                "schema": schema_status.get("status", "unknown"),
            },
        },
    )


@app.get("/health/", tags=["Health"], summary="Compatibility readiness probe")
async def health_check():
    """Keep the historical endpoint as an alias of the canonical readiness probe."""
    return await readiness_check()


def _check_disk_space() -> dict:
    """Disk space on the volume that matters most for this deployment: the
    local upload fallback directory (see app/core/storage.py) when MinIO is
    disabled, otherwise the app's own working directory as a proxy for the
    container filesystem. Non-fatal: any error reports "unknown" rather than
    failing the whole /health/deep/ response over a diagnostic side-check.
    """
    import shutil

    try:
        from app.core.storage import _UPLOAD_DIR
        path = _UPLOAD_DIR if os.path.isdir(_UPLOAD_DIR) else os.getcwd()
        total, used, free = shutil.disk_usage(path)
        percent_used = round(used / total * 100, 1) if total else 0.0
        if percent_used >= 90:
            status = "critical"
        elif percent_used >= 80:
            status = "low"
        else:
            status = "ok"
        return {
            "status": status,
            "path": path,
            "percent_used": percent_used,
            "free_gb": round(free / (1024 ** 3), 2),
            "total_gb": round(total / (1024 ** 3), 2),
        }
    except Exception as exc:
        logger.warning("Deep health check: disk space check failed: %s", exc)
        return {"status": "unknown", "detail": str(exc)}


def _check_db_pool() -> dict:
    """SQLAlchemy connection pool occupancy — helps distinguish "DB is down"
    from "DB is fine but our own pool is exhausted" (see
    docs/reports/LOAD_TEST_CAMPAIGN_2026-08-07.md for why this distinction
    matters: the pool has been a real, measured bottleneck under load).

    Audit finding (round 2, Medium): this used to hardcode "status": "ok"
    unconditionally — it read the pool's own counters but never actually
    compared them against capacity, so a fully exhausted pool (every
    request now queuing for a connection, the exact failure mode the load
    test campaign measured) still reported "ok" here. `capacity` is
    `pool_size + max_overflow` — SQLAlchemy's QueuePool.overflow() can go
    negative when the pool is under capacity, so it's clamped at 0 before
    being added in.
    """
    try:
        from app.core.database import engine
        pool = engine.pool
        checked_out = pool.checkedout()
        capacity = pool.size() + max(pool.overflow(), 0)
        # capacity can legitimately be 0 for a pool that hasn't opened any
        # connection yet (e.g. right after startup) — treat that as "ok",
        # not a division-by-zero/exhausted false positive.
        ratio = (checked_out / capacity) if capacity > 0 else 0.0
        if capacity > 0 and checked_out >= capacity:
            status = "exhausted"
        elif ratio >= 0.8:
            status = "degraded"
        else:
            status = "ok"
        return {
            "status": status,
            "checked_in": pool.checkedin(),
            "checked_out": checked_out,
            "overflow": pool.overflow(),
            "size": pool.size(),
            "capacity": capacity,
        }
    except Exception as exc:
        logger.warning("Deep health check: DB pool check failed: %s", exc)
        return {"status": "unknown", "detail": str(exc)}


def _check_alembic_revision() -> dict:
    """Compares the DB's current Alembic revision against the head revision
    declared in this codebase's migration scripts — surfaces "DB schema is
    behind the code that's running" (a real incident class: a bad deploy
    that skips migrations, or a rollback that forgets to also roll back the
    schema) rather than only checking that Alembic ran without erroring.

    P2: a DB *ahead* of the code is accepted ("ahead_compatible") only when
    every newer migration is recorded as backward compatible in
    schema_migration_compat — see app/core/schema_compat.py for the full
    decision table. Never returns credentials, only revision ids.
    """
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from sqlalchemy import text as _text
        from app.core.database import engine
        from app.core.schema_compat import COMPAT_TABLE, CompatRow, decide_schema_status

        backend_dir = os.path.dirname(os.path.dirname(__file__))
        alembic_cfg = Config(os.path.join(backend_dir, "alembic.ini"))
        alembic_cfg.set_main_option("script_location", os.path.join(backend_dir, "alembic"))
        script = ScriptDirectory.from_config(alembic_cfg)
        code_heads = list(script.get_heads())
        known_revisions = frozenset(rev.revision for rev in script.walk_revisions())

        with engine.connect() as conn:
            result = conn.execute(_text(
                "SELECT version_num FROM alembic_version LIMIT 1"
            )).first()
            db_revision = result[0] if result else None

            compat_rows = None
            if db_revision is not None and db_revision not in known_revisions:
                # Only read when the DB is ahead/unknown — the normal path
                # (up to date) costs exactly the one query above. Any read
                # failure (missing table, missing grant) leaves compat_rows
                # None, i.e. "no proof" -> incompatible, never a pass.
                try:
                    exists = conn.execute(_text("SELECT to_regclass(:t)"), {"t": f"public.{COMPAT_TABLE}"}).scalar()
                    if exists is not None:
                        compat_rows = {
                            row[0]: CompatRow(row[1], bool(row[2]))
                            for row in conn.execute(_text(
                                f"SELECT revision, down_revision, backward_compatible FROM {COMPAT_TABLE}"
                            ))
                        }
                except Exception as exc:
                    logger.warning("Schema compatibility table unreadable: %s", type(exc).__name__)
                    compat_rows = None

        return decide_schema_status(
            db_revision=db_revision,
            code_heads=code_heads,
            known_revisions=known_revisions,
            compat_rows=compat_rows,
            mode=settings.SCHEMA_COMPAT_MODE,
        )
    except Exception as exc:
        logger.warning("Deep health check: alembic revision check failed: %s", exc)
        return {"status": "unknown", "detail": str(exc)}


async def _check_worker_observability() -> dict:
    """Worker/queue diagnostics for /health/deep — see
    app/workers/heartbeat.py's module docstring for why this reads Redis
    directly instead of calling an HTTP endpoint on the worker (it has
    none, deliberately). Two independent signals:

    - `workers`: per-replica heartbeats (our own mechanism — worker
      identity + release SHA + RUNNING/STALE/MISSING).
    - `queue`: ARQ's own queue ZSET, read directly (zcard for depth,
      oldest score for backlog age) — no ARQ-internal API needed, and
      cheap enough for an operator-only, infrequently-polled endpoint.

    Never raises: any failure here must not break the rest of /health/deep
    (worker/queue visibility is a bonus on this endpoint, not something
    /health/ready or startup depend on).
    """
    import time as _time
    from arq.constants import default_queue_name, health_check_key_suffix
    from app.core.cache import redis_client
    from app.workers.heartbeat import read_all_heartbeats

    result: dict = {"workers": [], "queue": {"status": "unknown"}, "arq_health_check": None}
    try:
        result["workers"] = await read_all_heartbeats()
    except Exception as exc:
        logger.warning("Deep health check: worker heartbeat read failed: %s", exc)
        result["workers"] = {"status": "unknown", "detail": str(exc)}

    try:
        client = await redis_client.client
        depth = await client.zcard(default_queue_name)
        oldest_age_seconds = None
        if depth:
            oldest = await client.zrange(default_queue_name, 0, 0, withscores=True)
            if oldest:
                _job_id, score_ms = oldest[0]
                oldest_age_seconds = round(_time.time() - (float(score_ms) / 1000), 1)
        result["queue"] = {"status": "ok", "depth": depth, "oldest_pending_age_seconds": oldest_age_seconds}

        arq_key = default_queue_name + health_check_key_suffix
        raw = await client.get(arq_key)
        result["arq_health_check"] = raw if raw else None
    except Exception as exc:
        logger.warning("Deep health check: queue depth check failed: %s", exc)
        result["queue"] = {"status": "unknown", "detail": str(exc)}

    return result


def _cors_headers_for(request: Request) -> dict:
    """Lightweight CORS header generator for error responses in main.py.

    Reuses the allowed origins stored on app.state by the CORS middleware setup.
    """
    origin = request.headers.get("origin", "")
    if not origin:
        return {}
    allowed = getattr(request.app.state, "_cors_allowed_origins", [])
    if "*" in allowed or origin in allowed:
        return {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
    return {}


def _bearer_secret_matches(request: Request, expected: str) -> bool:
    """`Authorization: Bearer <secret>` comparé en temps constant ; jamais via l'URL."""
    import hmac as _hmac

    auth_header = request.headers.get("Authorization", "")
    provided = auth_header.split(" ", 1)[1] if auth_header.startswith("Bearer ") else ""
    if not expected or not provided:
        return False
    return _hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


@app.get("/metrics/", include_in_schema=False)
async def prometheus_metrics(request: Request):
    """Prometheus metrics — protected by METRICS_SECRET env var in production.

    In production (DEBUG=false), requires a METRICS_SECRET to be configured
    and passed in the `Authorization: Bearer` header (never as a query parameter).
    This prevents information leakage about endpoint patterns, error rates,
    and active connections to unauthenticated observers.
    """
    # In debug mode, allow unrestricted access for local development
    if settings.DEBUG:
        return await metrics_endpoint(request)

    # In production, require METRICS_SECRET
    metrics_secret = os.getenv("METRICS_SECRET", "")
    if not metrics_secret:
        # If no secret configured, deny access rather than allowing open access
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=403,
            content={"detail": "Metrics endpoint disabled. Set METRICS_SECRET env var."},
            headers=_cors_headers_for(request) if hasattr(request.app.state, '_cors_allowed_origins') else {},
        )

    # SECURITY: secret via `Authorization: Bearer` uniquement — plus de
    # `?secret=` (une URL finit dans les journaux d'accès et les proxys).
    if not _bearer_secret_matches(request, metrics_secret):
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid or missing metrics secret"},
            headers=_cors_headers_for(request) if hasattr(request.app.state, '_cors_allowed_origins') else {},
        )

    return await metrics_endpoint(request)

@app.get("/health/deep", tags=["Health"], summary="Protected deep diagnostic probe", include_in_schema=False)
async def deep_health_check(request: Request):
    """Extended diagnostics beyond /health/ready — disk space, DB connection
    pool occupancy, Alembic schema drift. Not meant for uptime monitors or
    load balancers (those should keep using /health/ready); meant for an
    operator debugging "something's off" without SSHing into the box.

    PHASE 3 (issue #19, PR1): protected the same way as /metrics/ — a
    shared secret via the `Authorization: Bearer` header only (no longer
    accepted as a query parameter), open in DEBUG mode. This is diagnostic detail (pool occupancy, disk paths, schema
    revision hashes) that shouldn't be exposed to unauthenticated callers
    the way the coarse healthy/unhealthy status on /health/ready is.
    """
    if not settings.DEBUG:
        health_deep_secret = os.getenv("HEALTH_DEEP_SECRET", "")
        if not health_deep_secret:
            return JSONResponse(
                status_code=403,
                content={"detail": "Deep health endpoint disabled. Set HEALTH_DEEP_SECRET env var."},
                headers=_cors_headers_for(request) if hasattr(request.app.state, '_cors_allowed_origins') else {},
            )

        if not _bearer_secret_matches(request, health_deep_secret):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid or missing health-deep secret"},
                headers=_cors_headers_for(request) if hasattr(request.app.state, '_cors_allowed_origins') else {},
            )

    from app.core.storage import storage_client

    db_status, rls_status = await asyncio.to_thread(_check_database_and_rls)
    rls_bypass = await asyncio.to_thread(_check_rls_bypass_role)
    redis_status = await _check_cache_readiness()
    storage_status = await _check_storage_readiness()
    disk = await asyncio.to_thread(_check_disk_space)
    db_pool = await asyncio.to_thread(_check_db_pool)
    alembic_status = await asyncio.to_thread(_check_alembic_revision) if not settings.is_sqlite else {"status": "skipped", "detail": "SQLite (dev) — alembic_version check is PostgreSQL-only"}
    worker_status = await _check_worker_observability()

    return JSONResponse(
        status_code=200,
        headers={"Cache-Control": "no-store"},
        content={
            "version": settings.APP_VERSION,
            "release_sha": settings.RELEASE_SHA,
            "environment": settings.SENTRY_ENVIRONMENT,
            "components": {
                "database": db_status,
                "rls": rls_status,
                "rls_bypass_role": rls_bypass,
                "cache": redis_status,
                "storage": storage_status,
                "storage_backend": storage_client.backend_name,
            },
            "disk": disk,
            "db_pool": db_pool,
            "alembic": alembic_status,
            "workers": worker_status["workers"],
            "queue": worker_status["queue"],
        },
    )


app.include_router(api_router, prefix=settings.API_V1_STR)

# ─── Serve locally uploaded files ──────────────────────────────────────────
# SECURITY: Custom StaticFiles subclass to enforce Content-Disposition
# on non-image uploads, preventing inline execution of uploaded scripts.
import posixpath
from starlette.staticfiles import StaticFiles as _BaseStaticFiles

class _SafeStaticFiles(_BaseStaticFiles):
    """StaticFiles subclass that adds Content-Disposition: attachment
    for non-image file types to prevent XSS via uploaded HTML/SVG files."""

    # SECURITY: SVG removed from inline extensions — SVG can contain JavaScript
    # for XSS. All SVGs are served with Content-Disposition: attachment.
    _INLINE_EXTENSIONS = frozenset({
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".ico",
        ".woff", ".woff2", ".ttf", ".otf", ".eot",
    })

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        _, ext = posixpath.splitext(path)
        # Wrap send to inject Content-Disposition for non-image files
        original_send = send
        async def _send_with_disposition(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                # Add Content-Disposition for non-inline file types
                if ext.lower() not in self._INLINE_EXTENSIONS:
                    # Extract filename from path for proper Content-Disposition
                    filename = posixpath.basename(path) or "download"
                    # Sanitize filename to prevent header injection
                    safe_name = filename.replace('"', '').replace('\\', '')
                    header_val = f'attachment; filename="{safe_name}"'
                    headers.append((b"content-disposition", header_val.encode()))
                message["headers"] = headers
            await original_send(message)
        await super().__call__(scope, receive, _send_with_disposition)

try:
    from app.core.storage import _UPLOAD_DIR as _upload_dir
except Exception:
    _upload_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(_upload_dir, exist_ok=True)
app.mount("/uploads", _SafeStaticFiles(directory=_upload_dir), name="uploads")



# _ensure_operational_tables() has been extracted to app.core.operational_tables
# for maintainability. See: app/core/operational_tables.py
