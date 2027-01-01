import logging
import os
from typing import List, Union

from dotenv import load_dotenv
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

logger = logging.getLogger(__name__)


def get_secret(secret_name: str, default: str = "") -> str:
    """Read from Docker Secrets first, then environment variable, then default."""
    secret_path = f"/run/secrets/{secret_name}"
    if os.path.exists(secret_path):
        with open(secret_path, "r", encoding="utf-8") as f:
            return f.read().strip()
    return os.getenv(secret_name, default)


def parse_int_env(name: str, default: int) -> int:
    """Read an int env var, tolerating unset/empty/invalid values.

    Unlike ``int(os.getenv(name, str(default)))``, this does not crash when
    the variable exists but is set to an empty string (a common state for
    optional env vars left blank in .env files) — it falls back to
    ``default`` instead of raising ValueError at import time.
    """
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("%s invalid: %r — using default %s", name, raw, default)
        return default


def is_sqlite_url(url: str) -> bool:
    """Check if a database URL uses SQLite."""
    return url.startswith("sqlite:") if url else False


def is_strict_environment() -> bool:
    """True in REC/PROD (ENVIRONMENT=staging/production, per
    infra/azure/modules/container-apps.bicep's envName->ENVIRONMENT
    mapping) — the same "production or staging" test SECRET_KEY
    validation already applies below, reused here so storage.py's
    fail-closed check (Azure Blob required, no silent local/MinIO
    fallback) uses one single definition of "strict" rather than a second
    copy of this tuple drifting out of sync."""
    return os.getenv("ENVIRONMENT", "").lower() in ("production", "prod", "staging")


def normalize_async_database_url(url: str) -> str:
    """Normalize a database URL for async connections.

    - PostgreSQL URLs → ``postgresql+psycopg://`` (psycopg v3 async)
    - SQLite URLs → ``sqlite+aiosqlite://``
    - Pass-through for anything already correct or non-PostgreSQL.
    """
    if not url:
        return url

    # SQLite — use aiosqlite for async
    if url.startswith("sqlite://"):
        return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
    if url.startswith("sqlite+aiosqlite://"):
        return url

    # PostgreSQL — use psycopg v3
    if url.startswith("postgresql+psycopg://"):
        return url
    if url.startswith("postgresql+psycopg2://"):
        return url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


def normalize_sync_database_url(url: str) -> str:
    """Normalize a database URL for synchronous connections.

    - PostgreSQL URLs → ``postgresql+psycopg://`` (psycopg v3 sync)
    - SQLite URLs → ``sqlite://`` (pass-through)
    - Pass-through for anything already correct.
    """
    if not url:
        return url

    # SQLite — pass-through as-is
    if url.startswith("sqlite://"):
        return url

    # PostgreSQL — use psycopg v3
    if url.startswith("postgresql+psycopg://"):
        return url
    if url.startswith("postgresql+psycopg2://"):
        return url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


def build_external_service_url(hostname: str, suffix: str = "") -> str:
    hostname = hostname.strip()
    if not hostname:
        return ""
    base = f"https://{hostname}"
    if not suffix:
        return base
    suffix = suffix if suffix.startswith("/") else f"/{suffix}"
    return f"{base}{suffix}"


_BASE_DATABASE_URL = get_secret("DATABASE_URL", "")

# Startup validation: DATABASE_URL must be set in production
if not _BASE_DATABASE_URL and not os.getenv("DEBUG", "False").lower() == "true":
    logger.critical(
        "DATABASE_URL is not configured and DEBUG is not enabled. "
        "The application will not function correctly without a database connection. "
        "Please set the DATABASE_URL environment variable before deploying."
    )

_MINIO_EXTERNAL_HOSTNAME = get_secret("MINIO_EXTERNAL_HOSTNAME", "")
_DEFAULT_MINIO_ENDPOINT = build_external_service_url(_MINIO_EXTERNAL_HOSTNAME) or "localhost:9000"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Academy Guinéenne"
    API_V1_STR: str = "/api/v1"

    LOG_LEVEL: str = "INFO"
    BACKEND_CORS_ORIGINS: Union[str, List[str]] = ""

    DATABASE_URL: str = _BASE_DATABASE_URL
    DATABASE_URL_ASYNC: str = get_secret("DATABASE_URL_ASYNC", _BASE_DATABASE_URL)
    DATABASE_URL_SYNC: str = get_secret("DATABASE_URL_SYNC", _BASE_DATABASE_URL)
    # SECURITY (Postgres non-superuser app role pass): DATABASE_URL_SYNC/
    # DATABASE_URL_ASYNC above are what the APP connects with at runtime —
    # since the SECURITY_MODEL.md P1 risk this closes, that connection
    # must NOT be the Flexible Server admin login (which bypasses RLS
    # entirely, rolsuper or rolbypassrls — see main.py::
    # _check_rls_bypass_role). Alembic migrations (DDL: CREATE/ALTER
    # TABLE) still need the admin login, since the restricted app role
    # deliberately has no schema-altering privileges — see
    # infra/azure/sql/create_app_role.sql. DATABASE_URL_MIGRATIONS carries
    # that admin connection string for alembic/env.py specifically; left
    # unset (the default for local dev, tests, and any deployment that
    # hasn't run the role-creation script yet), migrations fall back to
    # DATABASE_URL_SYNC — see effective_migrations_url below — so nothing
    # breaks until an operator deliberately sets this.
    DATABASE_URL_MIGRATIONS: str = get_secret("DATABASE_URL_MIGRATIONS", "")
    # Pool DB : la formule qui compte est
    #   (DATABASE_POOL_SIZE + DATABASE_MAX_OVERFLOW) × WORKERS × dynos
    #   ≤ limite de connexions du plan PostgreSQL managé.
    # Défaut actuel (5+10=15 par worker) dimensionné pour rester sous ~97
    # connexions (Render managed PG standard) avec WORKERS=2 (défaut de
    # start.sh) sur 2-3 dynos. Le commentaire précédent ici annonçait
    # "10+20=30" — obsolète, ne correspondait plus aux valeurs par défaut
    # réelles ci-dessous.
    # ⚠️ Avant d'augmenter ces valeurs en production (ex. pour absorber plus
    # de charge concurrente — voir docs/reports/LOAD_TEST_CAMPAIGN_2026-08-07.md
    # pour le contexte), vérifier la limite réelle de connexions du plan
    # Postgres Render actuel dans le dashboard : dépasser cette limite ferait
    # échouer les connexions plutôt que de simplement les faire attendre.
    DATABASE_POOL_SIZE: int = parse_int_env("DATABASE_POOL_SIZE", 5)
    DATABASE_MAX_OVERFLOW: int = parse_int_env("DATABASE_MAX_OVERFLOW", 10)
    # Pool dédié à l'authentification (DB-POOL-DEADLOCK-01), par worker :
    # ajouter (DATABASE_AUTH_POOL_SIZE + DATABASE_AUTH_MAX_OVERFLOW) × WORKERS
    # au total de connexions ci-dessus.
    DATABASE_AUTH_POOL_SIZE: int = parse_int_env("DATABASE_AUTH_POOL_SIZE", 2)
    DATABASE_AUTH_MAX_OVERFLOW: int = parse_int_env("DATABASE_AUTH_MAX_OVERFLOW", 2)

    @field_validator("DATABASE_URL_ASYNC", "DATABASE_URL_SYNC", "DATABASE_URL_MIGRATIONS", mode="before")
    @classmethod
    def _normalize_db_url(cls, v: str, info) -> str:
        """Always normalize database URLs to use the correct driver prefix.

        Ensures that even when DATABASE_URL_SYNC / DATABASE_URL_ASYNC are set
        directly as environment variables (e.g. ``postgresql://...`` on Render),
        they get rewritten to ``postgresql+psycopg://`` so that SQLAlchemy uses
        psycopg v3 instead of the missing psycopg2.
        """
        if not isinstance(v, str):
            return v
        if info.field_name == "DATABASE_URL_ASYNC":
            return normalize_async_database_url(v)
        return normalize_sync_database_url(v)

    @field_validator("DATABASE_POOL_SIZE", "DATABASE_MAX_OVERFLOW",
                     "DATABASE_AUTH_POOL_SIZE", "DATABASE_AUTH_MAX_OVERFLOW", mode="before")
    @classmethod
    def _parse_pool_int(cls, v):
        """Accept empty strings and coerce to int."""
        if isinstance(v, str) and v.strip() == "":
            return None  # fall back to default
        if isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                return None
        return v

    MINIO_EXTERNAL_HOSTNAME: str = _MINIO_EXTERNAL_HOSTNAME
    BACKEND_URL: str = get_secret("BACKEND_URL", "")
    MINIO_ENDPOINT: str = get_secret("MINIO_ENDPOINT", _DEFAULT_MINIO_ENDPOINT)
    MINIO_ACCESS_KEY: str = get_secret("MINIO_ACCESS_KEY", "")
    MINIO_SECRET_KEY: str = get_secret("MINIO_SECRET_KEY", "")
    MINIO_SECURE: bool = True  # SECURITY: Default to HTTPS for MinIO connections
    MINIO_BUCKET: str = get_secret("MINIO_BUCKET", "schoolflow")

    # Azure Blob Storage — durable document storage for Azure DEV/REC/PROD
    # (see app/core/storage.py::AzureBlobStorageClient and
    # docs/STORAGE_ARCHITECTURE.md). AZURE_STORAGE_ACCOUNT_URL
    # (e.g. "https://stschoolflowprod.blob.core.windows.net") selects
    # Managed Identity auth (azure.identity.DefaultAzureCredential) — the
    # production path, no key ever held by the app.
    # AZURE_STORAGE_CONNECTION_STRING is ONLY for local/dev testing against
    # an Azurite emulator or a throwaway dev storage account; never set
    # both, and never set the connection string in a REC/PROD environment
    # (storage.py's startup check does not special-case which one is set —
    # either is accepted as "configured" — but the connection string
    # necessarily embeds an account key, so Managed Identity is the only
    # form that keeps the "no Storage key in Git/config/secrets" property
    # this was built for).
    AZURE_STORAGE_ACCOUNT_URL: str = get_secret("AZURE_STORAGE_ACCOUNT_URL", "")
    AZURE_STORAGE_CONNECTION_STRING: str = get_secret("AZURE_STORAGE_CONNECTION_STRING", "")
    AZURE_STORAGE_CONTAINER: str = get_secret("AZURE_STORAGE_CONTAINER", "schoolflow-documents")

    REDIS_URL: str = get_secret("REDIS_URL", "redis://localhost:6379/0")
    # ARQ worker queue polling interval (seconds). Each poll costs Redis
    # requests: ~2 per poll per worker replica, i.e. ~35,000/day at 5 s.
    # Managed Redis plans with a request cap (incident 2026-10-09: 500,000
    # requests) need a longer interval (30 s fits that cap); a queued job
    # then starts at most this many seconds later. Bounded to [1, 60].
    WORKER_POLL_DELAY_SECONDS: float = 5.0

    DEBUG: bool = os.getenv("DEBUG", "False").lower() == "true"
    APP_NAME: str = "Academy Guinéenne API"
    APP_VERSION: str = "1.0.0"

    # OBSERVABILITY (Azure probes pass — docs/AZURE_OBSERVABILITY.md): the
    # exact full Git SHA this process was built from, per #264's release
    # manifest (release.git_sha). Not a secret — set as a plain container
    # env var by infra/azure/modules/container-apps.bicep (RELEASE_SHA),
    # sourced from the same manifest that already pins backendImage/
    # frontendImage. Defaults to "unknown" for local dev/tests, where no
    # release manifest exists. Surfaced on /health/live, /health/ready,
    # /health/deep and in startup log lines so "which commit is actually
    # running" is answerable without SSHing in or trusting a deploy
    # ticket — the same question #264's docs "HOW TO PROVE DEV == REC ==
    # PROD" answers for images, this answers for a running process.
    RELEASE_SHA: str = os.getenv("RELEASE_SHA", "unknown")

    # P2 (no 503 window during migrations — app/core/schema_compat.py):
    # "ahead_compatible" (default) lets the running code serve a database
    # that is ahead of it ONLY through migrations recorded as backward
    # compatible; "strict" restores exact head equality (emergency switch,
    # an App Service setting change, no redeploy). Any other value is
    # treated as strict by decide_schema_status().
    SCHEMA_COMPAT_MODE: str = "ahead_compatible"

    # Environnement PayTech envoyé à chaque initiation : "test" (bac à sable,
    # aucun débit réel) par défaut ; "prod" uniquement quand l'encaissement
    # réel est autorisé. Toute autre valeur fait refuser le démarrage.
    PAYTECH_ENV: str = "test"
    # Orange Money Web Payment (connexion directe) : "test" = environnement de
    # développement d'Orange (URL « dev », monnaie fictive OUV, aucun débit
    # réel, défaut) ; "prod" = encaissement réel dans le pays configuré par
    # l'établissement. Toute autre valeur fait refuser le démarrage.
    ORANGE_MONEY_ENV: str = "test"
    # Wave Checkout (connexion directe) : la documentation publique de Wave ne
    # décrit pas d'environnement de test séparé ; une clé Wave Business
    # débite réellement. Désactivé par défaut : tant que WAVE_ENABLED n'est
    # pas explicitement vrai, aucune initiation Wave n'est possible, même si
    # un établissement a saisi ses clés.
    WAVE_ENABLED: bool = False
    # Export des encaissements vers la comptabilité (lots préparés, approuvés à deux, téléchargés).
    # Désactivé par défaut : les routes répondent 404 et l'écran n'apparaît pas.
    ACCOUNTING_EXPORT_ENABLED: bool = False

    ADMIN_DEFAULT_EMAIL: str = get_secret("ADMIN_DEFAULT_EMAIL", "admin@schoolflow.local")
    ADMIN_DEFAULT_PASSWORD: str = get_secret("ADMIN_DEFAULT_PASSWORD", "")
    BOOTSTRAP_SECRET: str = get_secret("BOOTSTRAP_SECRET", "")
    SECRET_KEY: str = get_secret("SECRET_KEY", "")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    # Session bounds enforced by /auth/refresh/ (which accepts an expired
    # access token): refused once the token has been expired for longer than
    # SESSION_IDLE_TIMEOUT_HOURS (inactivity), or once the original login
    # (`auth_time` claim) is older than SESSION_MAX_AGE_DAYS, however active
    # the session. Without them a stolen or forgotten token refreshed forever.
    SESSION_IDLE_TIMEOUT_HOURS: int = 8
    SESSION_MAX_AGE_DAYS: int = 7

    # Abonnement échu (essai terminé, période payée écoulée, annulation) :
    # lecture seule pendant SUBSCRIPTION_READ_ONLY_DAYS, puis blocage hors
    # connexion et facturation (get_current_user). SUBSCRIPTION_ENFORCEMENT=false
    # coupe le contrôle sans redéploiement (retour arrière).
    SUBSCRIPTION_ENFORCEMENT: bool = True
    SUBSCRIPTION_READ_ONLY_DAYS: int = 15

    # RGPD Phase 5: how long a public contact-form message is kept before
    # the nightly purge job deletes it. 365 days by default — long enough
    # for a school to follow up on an admissions inquiry, short enough to
    # not accumulate visitor data indefinitely. Configurable per deployment,
    # not per tenant (a platform-wide retention policy, same as other
    # RGPD/backup settings in this app).
    PUBLIC_FORM_RETENTION_DAYS: int = parse_int_env("PUBLIC_FORM_RETENTION_DAYS", 365)
    # P15-L7 : passages aux bornes et identités de visiteurs, un an (30 jours au minimum).
    SCAN_RETENTION_DAYS: int = parse_int_env("SCAN_RETENTION_DAYS", 365)

    # Load-test rate-limit bypass (Phase "national/international scale" —
    # see docs/runbooks/load-testing.md). POST /auth/login/ is rate-limited
    # 5/minute per IP as an anti-brute-force control; that same control
    # makes bulk/simulated-tenant login impossible for a real load campaign
    # (10 tenants already needs 13s of spacing between logins — 100+ makes
    # setup() itself take longer than the campaign). A request presenting
    # header X-Load-Test-Token equal to this secret is exempted from that
    # ONE rate limit, nothing else. Empty by default — completely inert
    # unless a deployment operator deliberately sets it for a scheduled,
    # authorized campaign, and should be unset again immediately after.
    # NEVER set this in a long-lived production environment variable.
    LOAD_TEST_BYPASS_SECRET: str = get_secret("LOAD_TEST_BYPASS_SECRET", "")

    # Audit finding (round 2, Low): LOAD_TEST_BYPASS_SECRET itself had no
    # automated expiry — if an operator forgot to unset it after a
    # campaign (the one thing its own docstring says to never forget),
    # the bypass silently stayed live indefinitely with no code-level
    # guard, relying purely on operator discipline. LOAD_TEST_BYPASS_
    # EXPIRES_AT (ISO 8601, e.g. "2026-08-20T00:00:00Z") makes that
    # discipline enforced rather than assumed: the bypass in
    # auth.py::_login_rate_limit_key only activates when this is set AND
    # in the future. A secret configured without an expiry, or past one,
    # is treated as expired — inert, same as if LOAD_TEST_BYPASS_SECRET
    # itself were empty.
    LOAD_TEST_BYPASS_EXPIRES_AT: str = get_secret("LOAD_TEST_BYPASS_EXPIRES_AT", "")

    @field_validator("SECRET_KEY", mode="after")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        is_debug = os.getenv("DEBUG", "False").lower() == "true"
        env = os.getenv("ENVIRONMENT", "").lower()
        # SECURITY: Even if DEBUG=true, refuse to start in production/staging environments
        is_prod = is_strict_environment()
        if is_prod:
            if not v or len(v) < 32:
                logger.critical(
                    "SECRET_KEY not set or too short. Refusing to start in %s environment.",
                    env,
                )
                os._exit(1)
        elif not is_debug:
            if not v or len(v) < 32:
                logger.critical(
                    "SECRET_KEY not set or too short. Refusing to start.",
                )
                os._exit(1)
        elif not v:
            import secrets
            generated = secrets.token_hex(32)
            logger.warning(
                "SECRET_KEY not set. Using a temporary key for this session. "
                "Set SECRET_KEY in your .env file for persistence."
            )
            return generated
        return v

    # Security — MFA enforcement for privileged accounts
    # Set ENFORCE_MFA=true in production to require MFA for SUPER_ADMIN/TENANT_ADMIN/DIRECTOR.
    # In non-debug environments this defaults to True; override with ENFORCE_MFA=false only
    # during the initial rollout window.
    ENFORCE_MFA: bool = os.getenv("ENFORCE_MFA", "false" if os.getenv("DEBUG", "False").lower() == "true" else "true").lower() == "true"

    # SECURITY (P0 — differentiated JWT-revocation policy): when Redis (the
    # blacklist / logout-all backend) cannot be reached, the revocation status
    # of a token cannot be verified. For PRIVILEGED accounts and PRIVILEGED
    # operations, an unverifiable revocation status must NOT fail open — access
    # is refused with a controlled 503 rather than silently trusting a
    # possibly-revoked token. Non-privileged traffic still fails open so a
    # transient Redis blip never causes a platform-wide outage.
    # Same rollout convention as ENFORCE_MFA: strict (True) in production,
    # relaxed (False) under DEBUG so local/dev/CI without Redis stays usable.
    AUTH_PRIVILEGED_FAIL_CLOSED: bool = os.getenv(
        "AUTH_PRIVILEGED_FAIL_CLOSED",
        "false" if os.getenv("DEBUG", "False").lower() == "true" else "true",
    ).lower() == "true"

    # Stripe Billing
    STRIPE_SECRET_KEY: str = get_secret("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY: str = get_secret("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = get_secret("STRIPE_WEBHOOK_SECRET", "")
    # Price IDs créés dans le dashboard Stripe (mode test ou live)
    STRIPE_PRICE_STARTER: str = get_secret("STRIPE_PRICE_STARTER", "")   # gratuit / essai
    STRIPE_PRICE_PRO: str = get_secret("STRIPE_PRICE_PRO", "")           # ~29 $/mois
    STRIPE_PRICE_ENTERPRISE: str = get_secret("STRIPE_PRICE_ENTERPRISE", "")  # ~99 $/mois

    # Email (Resend API + SMTP fallback)
    RESEND_API_KEY: str = get_secret("RESEND_API_KEY", "")
    SMTP_HOST: str = get_secret("SMTP_HOST", "")
    SMTP_PORT: int = 587
    SMTP_USER: str = get_secret("SMTP_USER", "")
    SMTP_PASS: str = get_secret("SMTP_PASS", "")
    FROM_EMAIL: str = get_secret("FROM_EMAIL", "noreply@schoolflow.pro")
    FROM_NAME: str = get_secret("FROM_NAME", "Academy Guinéenne")
    # URL base utilisée dans les emails (lien de reset, etc.)
    FRONTEND_URL: str = get_secret("FRONTEND_URL", "http://localhost:3000")

    # Adresse support/technique recevant les alertes automatiques
    # (webhook paiement rejeté, etc.). Vide par défaut = alertes désactivées,
    # jamais une erreur bloquante — voir docs/TENANT_MONITORING.md.
    ALERT_EMAIL: str = get_secret("ALERT_EMAIL", "")

    # Groq AI
    GROQ_API_KEY: str = get_secret("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    GROQ_MAX_TOKENS: int = 4096

    # OpenRouter AI (alternative / fallback provider)
    OPENROUTER_API_KEY: str = get_secret("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct")
    OPENROUTER_BASE_URL: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    # Google Gemini (OpenAI-compatible endpoint — fallback provider)
    GEMINI_API_KEY: str = get_secret("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    GEMINI_BASE_URL: str = os.getenv(
        "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"
    )

    # Zhipu GLM (OpenAI-compatible endpoint — fallback provider)
    GLM_API_KEY: str = get_secret("GLM_API_KEY", "")
    GLM_MODEL: str = os.getenv("GLM_MODEL", "glm-4.6")
    GLM_BASE_URL: str = os.getenv("GLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")

    # Passerelle IA DSIG (GSP-AI-01) — inférence locale, sans fournisseur externe.
    # « external » (défaut) : comportement historique (Groq puis replis ci-dessus).
    # « dsig_only » : SEULE la passerelle DSIG est appelée, aucun repli externe ;
    # exige l'URL, la clé (secret) et DSIG_AI_SYNTHETIC_DATA=1 tant que la DPIA
    # (données de mineurs) n'est pas validée — refus de démarrer sinon.
    AI_PROVIDER_MODE: str = os.getenv("AI_PROVIDER_MODE", "external")
    DSIG_AI_GATEWAY_URL: str = os.getenv("DSIG_AI_GATEWAY_URL", "")
    DSIG_AI_GATEWAY_KEY: str = get_secret("DSIG_AI_GATEWAY_KEY", "")
    # Lus et validés par pydantic-settings (pas de float()/bool() à l'import).
    DSIG_AI_SYNTHETIC_DATA: bool = False
    DSIG_AI_TIMEOUT_SECONDS: float = 60.0

    # Observabilité — Sentry
    SENTRY_DSN: str = get_secret("SENTRY_DSN", "")
    SENTRY_ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    SENTRY_TRACES_SAMPLE_RATE: float = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.05"))

    @field_validator("SESSION_IDLE_TIMEOUT_HOURS", "SESSION_MAX_AGE_DAYS", "SUBSCRIPTION_READ_ONLY_DAYS", mode="after")
    @classmethod
    def _bound_session_lifetime(cls, v: int, info) -> int:
        if not 1 <= v <= 90:
            raise ValueError(f"{info.field_name} doit être compris entre 1 et 90.")
        return v

    @field_validator("PAYTECH_ENV", mode="before")
    @classmethod
    def _validate_paytech_env(cls, v) -> str:
        value = str(v or "").strip().lower()
        if value not in ("test", "prod"):
            raise ValueError("PAYTECH_ENV doit valoir « test » ou « prod ».")
        return value

    @field_validator("ORANGE_MONEY_ENV", mode="before")
    @classmethod
    def _validate_orange_money_env(cls, v) -> str:
        value = str(v or "").strip().lower()
        if value not in ("test", "prod"):
            raise ValueError("ORANGE_MONEY_ENV doit valoir « test » ou « prod ».")
        return value

    @field_validator("WORKER_POLL_DELAY_SECONDS", mode="after")
    @classmethod
    def _bound_worker_poll_delay(cls, v: float) -> float:
        if not 1 <= v <= 60:
            raise ValueError("WORKER_POLL_DELAY_SECONDS doit être compris entre 1 et 60 secondes.")
        return v

    @field_validator("AI_PROVIDER_MODE", mode="before")
    @classmethod
    def _validate_ai_provider_mode(cls, v) -> str:
        value = str(v or "external").strip().lower()
        if value not in ("external", "dsig_only"):
            raise ValueError("AI_PROVIDER_MODE doit valoir « external » ou « dsig_only ».")
        return value

    @field_validator("DSIG_AI_SYNTHETIC_DATA", mode="before")
    @classmethod
    def _empty_synthetic_data_means_no(cls, v):
        """Ligne laissée vide, comme dans les modèles d'environnement : « non déclaré », pas un refus de démarrer (#677)."""
        return False if isinstance(v, str) and not v.strip() else v

    @field_validator("DSIG_AI_TIMEOUT_SECONDS", mode="after")
    @classmethod
    def _bound_dsig_ai_timeout(cls, v: float) -> float:
        if not 5 <= v <= 180:
            raise ValueError("DSIG_AI_TIMEOUT_SECONDS doit être compris entre 5 et 180 secondes.")
        return v

    @model_validator(mode="after")
    def _require_dsig_gateway_when_exclusive(self):
        """dsig_only sans passerelle utilisable = refus de démarrer (jamais de
        repli silencieux vers un fournisseur externe)."""
        if self.AI_PROVIDER_MODE != "dsig_only":
            return self
        if not self.DSIG_AI_GATEWAY_URL.startswith(("https://", "http://")):
            raise ValueError("AI_PROVIDER_MODE=dsig_only exige DSIG_AI_GATEWAY_URL (http:// ou https://).")
        if len(self.DSIG_AI_GATEWAY_KEY) < 32:
            raise ValueError("AI_PROVIDER_MODE=dsig_only exige DSIG_AI_GATEWAY_KEY (32 caractères minimum).")
        if not self.DSIG_AI_SYNTHETIC_DATA:
            # Catalogue de la passerelle : gestion-scolaire-pro = données synthétiques
            # uniquement tant que la DPIA (données de mineurs) n'est pas validée.
            raise ValueError(
                "AI_PROVIDER_MODE=dsig_only exige DSIG_AI_SYNTHETIC_DATA=1 (environnement "
                "de démonstration déclaré) tant que la DPIA n'est pas validée."
            )
        return self

    @field_validator("GROQ_MAX_TOKENS", mode="before")
    @classmethod
    def _parse_groq_tokens(cls, v):
        """Accept empty strings and coerce to int."""
        if isinstance(v, str) and v.strip() == "":
            return None
        if isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                return None
        return v

    @property
    def is_sqlite(self) -> bool:
        """Return True if the configured database is SQLite."""
        return is_sqlite_url(self.DATABASE_URL_SYNC)

    @property
    def effective_migrations_url(self) -> str:
        """The connection string alembic/env.py actually runs DDL with.

        DATABASE_URL_MIGRATIONS when an operator has set it (the admin
        login, needed for CREATE/ALTER TABLE — see
        infra/azure/sql/create_app_role.sql), else DATABASE_URL_SYNC
        (today's behavior, and what local dev/tests/CI still use)."""
        return self.DATABASE_URL_MIGRATIONS or self.DATABASE_URL_SYNC

    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=".env",
        extra="ignore",
    )


settings = Settings()


def enforce_bootstrap_secret() -> None:
    """Refuse to start the API without a strong BOOTSTRAP_SECRET (DEBUG off).

    Called by app/main.py — the API is the only process that serves the
    bootstrap endpoint. This check used to run at import of this module,
    which killed the ARQ worker too (it imports the same settings but never
    serves /auth/bootstrap/): the production worker exited with code 1 at
    every start because it has, rightly, no BOOTSTRAP_SECRET of its own.
    """
    if not settings.BOOTSTRAP_SECRET:
        if not settings.DEBUG:
            logger.critical(
                "BOOTSTRAP_SECRET is empty and DEBUG is False — refusing to start. "
                "The bootstrap endpoint could be used to create a super-admin account "
                "without authentication. Set BOOTSTRAP_SECRET in your environment."
            )
            raise SystemExit(1)
        logger.warning("BOOTSTRAP_SECRET is empty — bootstrap endpoint will reject all requests")
    elif len(settings.BOOTSTRAP_SECRET) < 32:
        if not settings.DEBUG:
            logger.critical(
                "BOOTSTRAP_SECRET is too short (%d chars, minimum 32 required) and DEBUG is False — refusing to start. "
                "Set a strong BOOTSTRAP_SECRET (at least 32 characters) in your environment.",
                len(settings.BOOTSTRAP_SECRET),
            )
            raise SystemExit(1)
        logger.warning(
            "BOOTSTRAP_SECRET is too short (%d chars, minimum 32 required). "
            "Set a stronger secret for production.",
            len(settings.BOOTSTRAP_SECRET),
        )

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
