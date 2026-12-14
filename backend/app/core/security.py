import logging
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordBearer
import jwt
from jwt.exceptions import InvalidTokenError as JWTError
from passlib.context import CryptContext

from app.core.config import settings
from app.services.plan_catalog import (
    ACCESS_BLOCKED,
    ACCESS_FULL,
    ACCESS_READ_ONLY,
    PLAN_WEIGHT as _PLAN_WEIGHT,
    subscription_access,
)

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login/")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    if not hashed_password:
        return False
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """Create a signed JWT access token.

    SECURITY NOTES:
    - Uses HS256 (symmetric) signing with SECRET_KEY
    - For high-security deployments, consider RS256 (asymmetric) signing
    - Key rotation: Set SECRET_KEY_ROTATION env var with comma-separated old keys
      to accept tokens signed with previous keys during grace period
    - Always use a minimum 32-character SECRET_KEY in production
    """
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    # SECURITY: Add issuer and audience claims for token binding to this deployment
    to_encode.update({"iss": "schoolflow-pro", "aud": "schoolflow-api"})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

# Claims marking a pre-session token: it proves the password only and is
# accepted exclusively by its own MFA endpoint — never as a bearer token,
# a refresh token or a WebSocket credential.
#   mfa_pending → POST /mfa/login/verify/ (account with MFA enabled)
#   mfa_setup   → POST /mfa/setup/enroll|verify/ (privileged account without
#                 MFA while ENFORCE_MFA=true: forced enrollment at login)
RESTRICTED_TOKEN_CLAIMS = ("mfa_pending", "mfa_setup")


TENANT_DEACTIVATED_DETAIL = "Votre établissement est désactivé. Contactez un administrateur."

# ─── Abonnement échu : lecture seule puis blocage ─────────────────────────────
# Chemins (après API_V1_STR) toujours ouverts : se connecter, payer, gérer
# son MFA. En blocage, seules quelques lectures nécessaires à l'interface
# (profil, configuration de l'établissement) restent permises.
_SUBSCRIPTION_EXEMPT_PREFIXES = ("/auth/", "/billing/", "/mfa/")
_SUBSCRIPTION_BLOCKED_READABLE = re.compile(
    r"^/(users/me/?|tenants/(settings|security-settings|slug/[^/]+|[0-9a-fA-F-]{36})/?)$"
)
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def _enforce_subscription_access(request: Request, tenant) -> None:
    """402 si l'abonnement de l'établissement est échu (voir subscription_access).

    Lecture seule : méthodes de lecture permises, écritures refusées.
    Blocage : tout refusé hors chemins exemptés et lectures d'interface.
    """
    path = request.url.path
    prefix = settings.API_V1_STR
    sub_path = path[len(prefix):] if path.startswith(prefix) else path
    if sub_path.startswith(_SUBSCRIPTION_EXEMPT_PREFIXES):
        return

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    level, read_only_until = subscription_access(tenant, now, settings.SUBSCRIPTION_READ_ONLY_DAYS)
    if level == ACCESS_FULL:
        return
    is_read = request.method.upper() in _READ_METHODS
    if level == ACCESS_READ_ONLY and is_read:
        return
    if level == ACCESS_BLOCKED and is_read and _SUBSCRIPTION_BLOCKED_READABLE.match(sub_path):
        return

    until = read_only_until.date().isoformat() if read_only_until else None
    if level == ACCESS_READ_ONLY:
        code = "SUBSCRIPTION_READ_ONLY"
        message = (
            "L'abonnement de votre établissement a expiré : accès en lecture seule"
            + (f" jusqu'au {until}" if until else "")
            + ". Renouvelez l'abonnement pour modifier les données."
        )
    else:
        code = "SUBSCRIPTION_EXPIRED"
        message = "L'abonnement de votre établissement a expiré. Renouvelez-le pour retrouver l'accès."
    raise HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail={
            "error_code": code,
            "message": message,
            "access": level,
            "read_only_until": until,
            "upgrade_url": "/admin/billing",
        },
    )


def is_restricted_token(payload: dict) -> bool:
    """True for a pre-session token (see RESTRICTED_TOKEN_CLAIMS)."""
    return any(payload.get(claim) for claim in RESTRICTED_TOKEN_CLAIMS)


def verify_token(token: str = Depends(oauth2_scheme)) -> dict:
    """Decode and validate a JWT access token (with expiry check)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"verify_sub": True, "verify_iss": True, "verify_aud": True},
            issuer="schoolflow-pro",
            audience="schoolflow-api",
        )
    except JWTError as exc:
        logger.info("JWT validation failed: %s", exc)
        raise credentials_exception

    # SECURITY (national-readiness audit, 2026-09, P1-5 follow-up): a
    # mfa_pending token (minted by /auth/login/ when the account has MFA
    # enabled, see auth.py) proves only that the password was correct — it
    # carries no roles/tenant_id and is meant to be exchanged for a real
    # session exclusively via POST /mfa/login/verify/. Nothing else in this
    # function's checks distinguishes a mfa_pending token from a full one:
    # both are just a signed JWT with a valid `sub`, and get_current_user()
    # below re-derives roles/tenant_id from the database using that `sub`
    # alone. Without this check, anyone holding a mfa_pending token (e.g.
    # captured from the login response before a code is ever entered) could
    # use it directly as a full bearer token, skipping the second factor
    # entirely — the exact bypass this whole gate exists to close. Same for
    # a mfa_setup token (forced enrollment, see RESTRICTED_TOKEN_CLAIMS).
    if is_restricted_token(payload):
        raise credentials_exception

    return payload


def verify_token_raw(token: str) -> dict:
    """Decode a JWT token WITHOUT checking expiry.

    Used by the refresh endpoint to accept an expired access token
    and issue a new one.  Still validates the signature and subject.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"verify_sub": True, "verify_exp": False},
            audience="schoolflow-api",
            issuer="schoolflow-pro",
        )
    except JWTError as exc:
        logger.info("JWT raw decode failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or malformed token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # SECURITY (national-readiness audit, 2026-09, P1-5 follow-up): without
    # this, POST /auth/refresh/ (the caller of this function) would happily
    # exchange a mfa_pending token — which only proves password correctness,
    # not a completed second factor — for a full, real access token, the
    # same bypass closed on verify_token() above.
    if is_restricted_token(payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or malformed token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


async def _get_token_version_from_redis(user_id: str) -> int:
    """Async helper to check current token version from Redis.

    SECURITY (audit 2026-08): fails open (returns 0, i.e. "no logout-all in
    effect") if Redis is unavailable — same documented trade-off as the
    blacklist check in is_token_blacklisted()/auth.py, which already logs a
    warning on this path. This one previously failed silently, so a Redis
    outage disabled logout-all enforcement platform-wide with no signal
    anywhere. Logging now so it shows up in log-based alerting instead of
    only being discoverable by reading this comment.
    """
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        current = await client.get(f"sfp:user_token_version:{user_id}")
        return int(current) if current else 0
    except Exception as exc:
        logger.warning(
            "Redis unavailable during token-version check (fail-open, "
            "logout-all enforcement disabled for this request): %s", exc
        )
        return 0


# ─── Differentiated JWT-revocation policy (P0) ───────────────────────────────
#
# Accounts whose EVERY request must be revocation-verified: if Redis (the
# blacklist / logout-all backend) is unreachable, these are refused with a
# controlled 503 rather than fail-open. Institutional/admin roles only.
#
# DIRECTOR/ACCOUNTANT added (institutional-readiness audit, 2026-09): both
# are already documented as privileged, MFA-mandatory roles alongside
# SUPER_ADMIN/TENANT_ADMIN (this same set is also what auth.py's login
# handler checks against to require MFA — see the note below) — their
# absence here meant a DIRECTOR or ACCOUNTANT whose token was blacklisted
# (logout, password change, logout-all) was fail-OPEN during a Redis
# outage, the exact class of bypass this differentiated-revocation policy
# exists to close for every other privileged role.
#
# NATIONAL_INSPECTOR added (national-readiness audit, 2026-09): platform-
# level like MINISTRY_ADMIN (tenant_id NULL), same class of institutional
# role — docs/INSTITUTIONAL_ROLES.md listed it as "not implemented yet"
# until now; added with the same rigor called for there (dedicated
# permission, scoped endpoint, MFA, tests, doc update in the same change).
#
# auth.py's login handler imports this exact set to gate mandatory MFA —
# it used to keep its own hand-maintained copy (PRIVILEGED_ROLES_REQUIRING_MFA),
# which silently fell out of sync with this one three separate times
# (MINISTRY_ADMIN, then REGIONAL_DIRECTOR/PREFECTURE_ADMIN/COMMUNE_ADMIN,
# were each added here without the other copy being updated). Deduplicated
# (2026-09) so a new privileged role only needs to be added once, here.
PRIVILEGED_ROLES: set[str] = {
    "SUPER_ADMIN",
    "TENANT_ADMIN",
    "DIRECTOR",
    "ACCOUNTANT",
    "MINISTRY_ADMIN",
    "NATIONAL_INSPECTOR",
    "REGIONAL_DIRECTOR",
    "PREFECTURE_ADMIN",
    "COMMUNE_ADMIN",
}

# Operations that must be revocation-verified regardless of the caller's role
# (e.g. an ACCOUNTANT posting a payment, a DIRECTOR editing users). Keyed by
# the `resource:action` string passed to require_permission().
SENSITIVE_PERMISSIONS: set[str] = {
    # user & role administration
    "users:write", "users:delete", "auth:manage",
    # tenant administration
    "tenants:write", "tenants:delete",
    # sensitive financial operations
    "finance:write", "payments:write", "invoices:write", "fees:write",
    # security / compliance administration
    "mfa:manage", "audit:write", "rgpd:write", "rgpd:delete",
    # paie, coordonnées bancaires et salaires du personnel
    "hr_payroll:read", "hr_payroll:write", "hr_contracts:write",
}


def _privileged_fail_closed() -> bool:
    """Indirection over settings.AUTH_PRIVILEGED_FAIL_CLOSED so tests can flip
    the policy deterministically without mutating the pydantic settings object."""
    return settings.AUTH_PRIVILEGED_FAIL_CLOSED


async def _evaluate_revocation(
    user_id: str, token_jti: str | None, token_version: int, session_id: str | None = None
) -> bool:
    """Perform the two revocation checks (per-token blacklist + logout-all
    token-version) against Redis.

    Returns True when the revocation status was verified reliably (Redis
    reachable), False when Redis was unavailable for either check so the
    status is UNKNOWN. Raises HTTP 401 when the token is actually revoked
    (blacklisted or a stale logout-all version). It never raises on Redis
    unavailability — the caller applies the differentiated fail-open (normal
    accounts) / fail-closed (privileged) policy based on this return value.

    This replaces the previous unconditional fail-open, which returned the
    same "not revoked" signal whether the token was verified-clean or simply
    unverifiable — collapsing exactly the distinction this policy needs.
    """
    reliable = True

    # 1) Per-token blacklist (logout / password change). A token with no jti
    #    predates per-token revocation and can only be covered by logout-all
    #    below; its absence is not a Redis failure, so it doesn't flip reliable.
    if token_jti:
        try:
            from app.core.cache import redis_client
            blacklisted = await redis_client.exists(f"token_blacklist:{token_jti}")
        except Exception as exc:
            logger.warning(
                "Redis unavailable during blacklist check (revocation status UNVERIFIED): %s", exc
            )
            reliable = False
            blacklisted = False
        if blacklisted:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # 1b) Session révoquée (app/core/sessions.py) : couvre tous les jetons
    #     successifs d'un même appareil, y compris ceux émis par refresh.
    #     Un jeton sans `sid` (émis avant ce mécanisme) n'est couvert que par
    #     la blacklist et la déconnexion globale, jusqu'à son expiration.
    if session_id:
        from app.core.sessions import REVOKED_MARKER_UNPREFIXED
        try:
            from app.core.cache import redis_client
            session_revoked = await redis_client.exists(REVOKED_MARKER_UNPREFIXED.format(sid=session_id))
        except Exception as exc:
            logger.warning(
                "Redis unavailable during session revocation check (revocation status UNVERIFIED): %s", exc
            )
            reliable = False
            session_revoked = False
        if session_revoked:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session révoquée. Reconnectez-vous.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # 2) logout-all (global token-version counter). redis_client.get() prefixes
    #    "sfp:", matching the key blacklist_all_user_tokens() increments
    #    (sfp:user_token_version:{user_id}).
    try:
        from app.core.cache import redis_client
        raw = await redis_client.get(f"user_token_version:{user_id}")
        current_version = int(raw) if raw else 0
    except Exception as exc:
        logger.warning(
            "Redis unavailable during token-version check (revocation status UNVERIFIED): %s", exc
        )
        return False  # cannot evaluate logout-all → status unknown

    # Reliable read: apply the same stale-token logic as validate_token_version.
    if current_version > 0 and (not token_version or token_version <= 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated (logged out from all devices)",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if token_version and token_version > 0 and current_version > token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated (logged out from all devices)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return reliable


async def get_current_user(
    request: Request,
    token: dict = Depends(verify_token),
) -> dict:
    """
    Dependency that returns the current authenticated user from the native JWT payload.
    Enriched with database roles and tenant_id for authorization.

    For SUPER_ADMIN users without a tenant_id, the X-Tenant-ID header from the
    frontend is injected as tenant_id so that all tenant-scoped endpoints work
    when a super admin accesses a specific tenant's dashboard.

    Note: Token version validation (logout-all) is handled by the calling
    async endpoint via ``validate_token_version()`` since Redis access is async.

    SECURITY: Rejects tokens blacklisted via /auth/logout/, /auth/logout-all/,
    or a password change. Previously the blacklist was only checked in
    /auth/refresh/, so a logged-out token stayed valid on every other
    authenticated route until it naturally expired.

    ARCHITECTURE (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    this opens its own session independent of get_db() — deliberately kept
    that way rather than switching to Depends(get_db), because a large
    number of existing tests (tests/test_auth_revocation_fail_closed.py,
    tests/test_auth_roles_db_source_of_truth.py) call this function
    directly as a plain coroutine (`await get_current_user(request=...,
    token=...)`), bypassing FastAPI's dependency-injection machinery
    entirely — a `db: Session = Depends(get_db)` parameter would receive
    the literal `Depends(...)` sentinel object in that call pattern, not a
    real session, breaking every one of those tests. It used to
    unconditionally reset this independent session's RLS context to NULL
    before looking the user up by id — under a role that actually enforces
    RLS (NOSUPERUSER NOBYPASSRLS, schoolflow_app), that made every
    tenant-scoped user invisible to their own authentication query (users'
    RLS policy has no platform-wide bypass; a NULL context only ever
    matches a platform-level account's tenant_id IS NULL row). Fixed by
    using resolve_authenticated_user_row() with the JWT's OWN tenant_id
    claim (set at login from this same user's user_db.tenant_id — see
    auth.py, and never client-suppliable since the JWT is signed) as the
    first context to try, falling back to NULL only when that fails —
    correct for both a tenant-scoped user (found immediately, under their
    own tenant) and a platform-level one (JWT tenant_id claim is already
    None, so the first attempt IS the NULL attempt) — see that function's
    docstring for the full reasoning.
    """
    from app.core.database import AuthSessionLocal, resolve_authenticated_user_row
    from app.models.user_role import UserRole

    user_id = token.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # SECURITY (P0 — differentiated revocation policy): run the blacklist
    # (logout / password change) and logout-all (token-version) checks and
    # learn whether Redis could be reached. A genuinely revoked token still
    # raises 401 here. If Redis was UNREACHABLE the status is unknown; the
    # fail-open (normal accounts) vs fail-closed (privileged) decision is
    # taken AFTER roles are loaded, below. `token_version` (tv claim) is read
    # here so an outage on the version read is reflected in reliability.
    revocation_verified = await _evaluate_revocation(
        user_id, token.get("jti"), token.get("tv", 0), token.get("sid")
    )

    # DB-POOL-DEADLOCK-01 (REC 2026-12-07) : cette dépendance est async ; une
    # attente de connexion du pool exécutée ici gelait la boucle d'événements,
    # empêchant les requêtes terminées de rendre leur connexion (fin de get_db
    # planifiée sur cette boucle) : interblocage jusqu'au délai du pool.
    # Le bloc SQL synchrone s'exécute donc dans le pool de threads, sur le
    # pool d'authentification dédié (voir database.AuthSessionLocal).
    def _load_user_from_db() -> dict:
        with AuthSessionLocal() as db:
            user_db = resolve_authenticated_user_row(db, user_id, token.get("tenant_id"))
            if not user_db:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authenticated user not found",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            # SECURITY (institutional-readiness audit, 2026-09): a deactivated
            # user's already-issued access token used to keep authenticating on
            # every endpoint gated by get_current_user()/require_permission()
            # until token expiry (ACCESS_TOKEN_EXPIRE_MINUTES, default 30) —
            # is_active was only checked at /auth/login/ and /auth/refresh/, not
            # here. A TENANT_ADMIN deactivating a compromised or terminated
            # account (toggle_user_status, users.py) had zero immediate effect:
            # the deactivated user could keep reading/writing tenant data for up
            # to the full token lifetime with no way to cut it off short of a
            # separate logout-all call the deactivation path never makes.
            if not user_db.is_active:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Compte désactivé",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            db_roles = [
                role
                for (role,) in db.query(UserRole.role)
                .filter(UserRole.user_id == user_db.id)
                .all()
            ]

            # SECURITY (audit P0-2): the database is the single source of truth
            # for a user's roles. Roles are NOT unioned with the token's own
            # "roles" claim any more — that union let a role REVOKED in the DB
            # keep granting access until the (attacker-uncontrollable but still
            # lingering) token expired. The token's roles claim is issued from
            # this very same user_roles table at login/refresh, so db_roles is
            # always the authoritative, current set: a role added in the DB is
            # already picked up here, and a role removed in the DB now takes
            # effect immediately on the very next request.
            roles = list(dict.fromkeys(db_roles))

            # SECURITY (P0 — differentiated revocation policy): a PRIVILEGED account
            # must never be admitted on an unverifiable revocation status. If the
            # blacklist/logout-all checks could not reach Redis and this user holds
            # a privileged role, refuse with a controlled 503 (retryable) instead of
            # fail-open. Non-privileged accounts fall through (fail-open) so a Redis
            # blip never causes a platform-wide outage. Gated by
            # AUTH_PRIVILEGED_FAIL_CLOSED (strict in production, relaxed under DEBUG).
            if (
                not revocation_verified
                and _privileged_fail_closed()
                and any(r in PRIVILEGED_ROLES for r in roles)
            ):
                logger.error(
                    "Revocation status unverifiable (Redis down) for privileged user %s roles=%s "
                    "— refusing with 503 (fail-closed).", user_id, roles,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Le contrôle de révocation du jeton est momentanément indisponible pour un compte privilégié. Réessayez plus tard.",
                    headers={"Retry-After": "5"},
                )

            resolved_tenant_id = str(user_db.tenant_id) if user_db.tenant_id else None

            # SUPER_ADMIN without a tenant: inject X-Tenant-ID header if present
            if resolved_tenant_id is None and "SUPER_ADMIN" in roles:
                header_tid = request.headers.get("X-Tenant-ID")
                if header_tid:
                    # SECURITY: Validate the header is a proper UUID format
                    try:
                        UUID(header_tid)
                    except ValueError:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid X-Tenant-ID format: must be a valid UUID",
                        )
                    # Verify the tenant exists in the database
                    from app.models.tenant import Tenant
                    tenant_obj = db.query(Tenant).filter(Tenant.id == header_tid).first()
                    if not tenant_obj:
                        # Tenant doesn't exist — don't block SUPER_ADMIN, just ignore the header
                        logger.warning("X-Tenant-ID %s does not exist, ignoring for SUPER_ADMIN", header_tid)
                    else:
                        resolved_tenant_id = header_tid

            # Resolve tenant name for AI branding (used by chat/audit endpoints)
            tenant_name = None
            if resolved_tenant_id:
                from app.models.tenant import Tenant
                tenant_obj = db.query(Tenant).filter(Tenant.id == resolved_tenant_id).first()
                if tenant_obj:
                    tenant_name = tenant_obj.name
                    # SECURITY: a deactivated institution used to be blocked at
                    # /auth/login/ only — its users' existing sessions kept
                    # working (and refreshing) indefinitely. SUPER_ADMIN keeps
                    # access to manage it.
                    if not tenant_obj.is_active and "SUPER_ADMIN" not in roles:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail=TENANT_DEACTIVATED_DETAIL,
                        )
                    # Abonnement échu : lecture seule puis blocage. SUPER_ADMIN et
                    # sessions d'impersonation (support plateforme) non concernés.
                    if (
                        settings.SUBSCRIPTION_ENFORCEMENT
                        and "SUPER_ADMIN" not in roles
                        and not token.get("impersonated_by")
                    ):
                        _enforce_subscription_access(request, tenant_obj)

                    # A menu is presentation only. This shared authentication
                    # boundary covers canonical HTTP routes and aliases alike.
                    # Resolve the tenant from the database, never a caller's role
                    # claim or an untrusted cycle/header supplied for another school.
                    from app.core.education_paths import module_for_path
                    module_id = module_for_path(request.url.path, settings.API_V1_STR)
                    if module_id and tenant_obj.education_modules_configured is True:
                        from app.core.database import switch_tenant_context
                        from app.services.education_modules import require_enabled_module
                        switch_tenant_context(db, resolved_tenant_id)
                        require_enabled_module(db, tenant_obj, module_id)

            # Périmètre par cycle (lot B2a) : refus par défaut pour un compte du
            # personnel restreint à des cycles. Opt-in : sans affectation, rien
            # ne change. Le périmètre est relu en base à chaque requête (jamais
            # depuis le jeton ni un en-tête), sous le contexte RLS du tenant.
            cycle_ids = None
            from app.core.cycle_scope import allowed_cycle_ids, needs_cycle_lookup
            if resolved_tenant_id and needs_cycle_lookup(roles):
                from app.core.database import switch_tenant_context
                switch_tenant_context(db, resolved_tenant_id)
                cycles = allowed_cycle_ids(
                    db, tenant_id=resolved_tenant_id, user={"id": str(user_db.id), "roles": roles}
                )
                if cycles is not None:
                    from app.core.cycle_routes import Policy, policy_for, resolve_route_template
                    template = resolve_route_template(request)
                    if policy_for(request.method, template) == Policy.DENY:
                        # Aucune PII : identifiant d'utilisateur, gabarit de route, méthode.
                        logger.warning(
                            "CYCLE_SCOPE_DENIED user=%s method=%s route=%s",
                            user_db.id, request.method, template or "<unresolved>",
                        )
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail={
                                "error_code": "CYCLE_SCOPE_DENIED",
                                "message": (
                                    "Votre compte est limité à certains cycles pédagogiques : "
                                    "cette fonctionnalité n'est pas encore disponible pour votre périmètre."
                                ),
                            },
                        )
                    cycle_ids = sorted(cycles)

            return {
                "id": str(user_db.id),
                "email": user_db.email,
                "first_name": user_db.first_name,
                "last_name": user_db.last_name,
                "username": user_db.username,
                "roles": roles,
                "tenant_id": resolved_tenant_id,
                "tenant_name": tenant_name,
                "_token_version": token.get("tv", 0),
                "_session_id": token.get("sid"),
                "_own_tenant_id": str(user_db.tenant_id) if user_db.tenant_id else None,
                # Whether the JWT revocation status was verified reliably this
                # request. Consumed by require_permission() to fail-close
                # SENSITIVE_PERMISSIONS operations regardless of the caller's role.
                "_revocation_verified": revocation_verified,
                # Cycles autorisés (liste triée d'identifiants) ou None = non restreint.
                "_cycle_ids": cycle_ids,
            }

    return await run_in_threadpool(_load_user_from_db)


async def validate_token_version(user_id: str, token_version: int) -> None:
    """Validate that the token's version matches the current Redis version.

    Call this from async endpoints that need to enforce logout-all.
    Raises HTTPException 401 if the token version is stale.
    """
    current_version = await _get_token_version_from_redis(user_id)

    # If logout-all was used (current_version > 0), reject legacy tokens
    # that don't carry a version claim — they were issued before the
    # logout-all and must not be accepted.
    if current_version > 0 and (not token_version or token_version <= 0):
        logger.info(
            "Token rejected: legacy token without version for user %s (current_version=%d)",
            user_id, current_version,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated (logged out from all devices)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not token_version or token_version <= 0:
        return  # No logout-all has ever been used, legacy token is fine

    if current_version > token_version:
        logger.info(
            "Token rejected: version mismatch (token=%d, current=%d) for user %s",
            token_version, current_version, user_id,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been invalidated (logged out from all devices)",
            headers={"WWW-Authenticate": "Bearer"},
        )

ROLE_PERMISSIONS: dict = {
    "SUPER_ADMIN": ["*"],
    "TENANT_ADMIN": [
        # Users & Auth
        "users:read", "users:write", "users:delete",
        "auth:manage",
        # Academic
        "students:read", "students:write", "students:delete",
        "grades:read", "grades:write",
        "attendance:read", "attendance:write",
        "homework:read", "homework:write",
        "assessments:read", "assessments:write",
        # Academic structure
        "academic_years:read", "academic_years:write",
        "terms:read", "terms:write",
        "levels:read", "levels:write",
        "subjects:read", "subjects:write",
        "departments:read", "departments:write",
        # Institutional "module université" build-out (2026-09): Faculty
        # sits above Department (LMD hierarchy) — same read/write split as
        # departments:*.
        "faculties:read", "faculties:write",
        "campuses:read", "campuses:write",
        "classrooms:read", "classrooms:write",
        # Institutional-readiness audit (2026-09): infrastructure.py's
        # rooms/programs/classrooms/enrollments write endpoints had NO
        # require_permission() at all (see that file's own comment) — any
        # authenticated tenant user could create/delete them. programs:* is
        # new (higher-ed "filières"); rooms/classrooms/enrollments:write
        # already existed and are reused as-is.
        "programs:read", "programs:write",
        # Finance
        "payments:read", "payments:write",
        "invoices:read", "invoices:write",
        "fees:read", "fees:write",
        # Infrastructure
        "rooms:read", "rooms:write",
        "schedule:read", "schedule:write",
        # Operational
        "hr:read", "hr:write",
        # Droits RH par donnée (LOT-03, matrice validée le 2026-11-30).
        "hr_directory:read", "hr_directory:write", "hr_leave:read", "hr_leave:write", "hr_contracts:read", "hr_contracts:write", "hr_payroll:read", "hr_payroll:write",
        # Permissions audit (2026-09): frontend already grants
        # "teacher_progress:read" to this role (src/lib/permissions.ts) for
        # the /admin/teacher-hours nav item, but no backend permission of
        # that name existed at all — nor did the GET/POST
        # /hr/teacher-work-hours/ endpoints themselves, a 404 for every
        # role. See hr.py's teacher-work-hours section.
        "teacher_progress:read", "teacher_progress:write",
        "school_life:read", "school_life:write",
        "communications:read", "communications:write",
        "notifications:read", "notifications:write",
        "library:read", "library:write",
        "inventory:read", "inventory:write",
        "clubs:read", "clubs:write",
        "surveys:read", "surveys:write",
        "incidents:read", "incidents:write",
        "parents:read", "parents:write", "parents:link",
        "admissions:read", "admissions:write",
        "enrollments:read", "enrollments:write",
        "certificates:read", "certificates:write",
        "analytics:read",
        "audit:read", "audit:write",
        # AI audit report (/ai/audit): sends tenant data to the external LLM
        # and spends the shared Groq quota — management only.
        "ai:audit",
        # Settings (but NOT RGPD deletion)
        "settings:read", "settings:write",
        # MFA
        "mfa:manage",
        # Décision du 2026-12-13 : lecture seule de la page RGPD, déjà dans le menu de ce rôle et
        # affichée à zéro faute de droit. Le traitement des demandes (rgpd:write) reste à la direction.
        "rgpd:read",
        # EXPLICITLY EXCLUDED: "rgpd:write", "rgpd:delete", "tenants:write", "tenants:delete"
    ],
    "DIRECTOR": [
        "users:read", "users:write",
        # Audit de recette CI (2026-11-12) : le directeur gère les clubs et
        # leurs membres (settings:write) mais GET /clubs/memberships/ exigeait
        # clubs:read, réservé à TENANT_ADMIN — la page Clubs de son menu
        # répondait 403 et il ne voyait jamais les membres qu'il ajoutait.
        "clubs:read",
        "ai:audit",
        "students:read", "students:write",
        "enrollments:read", "enrollments:write",
        "grades:read", "grades:write",
        "attendance:read", "attendance:write",
        "settings:read", "settings:write",
        # Permissions audit (2026-09), same sweep as the finance fix above:
        # frontend shows DIRECTOR "/admin/schedule" (schedule:read) — GET
        # /schedule/ is gated on schedule:read/write, which this role never
        # had, despite already managing levels/subjects/classrooms/rooms.
        # Also "/admin/elearning" (homework:read) — GET
        # /analytics/elearning/courses/ and .../enrollments/ are gated on
        # homework:read, also missing. Both 403'd on their own sidebar link.
        "schedule:read", "schedule:write",
        "homework:read",
        # Academic structure — frontend already shows DIRECTOR these as
        # levels:manage/subjects:manage/academic_years:manage/terms:manage/
        # classrooms:manage (src/lib/permissions.ts); backend previously had
        # no matching write permission, so those buttons 403'd on save.
        "levels:read", "levels:write",
        "subjects:read", "subjects:write",
        "academic_years:read", "academic_years:write",
        "terms:read", "terms:write",
        "classrooms:read", "classrooms:write",
        # Institutional-readiness audit (2026-09): frontend already shows
        # DIRECTOR "departments:manage" (src/lib/permissions.ts) — backend
        # had no matching grant, and academic/departments.py itself was
        # gated on the wrong permission (settings:write) instead of this
        # one; both fixed together (see that file).
        "departments:read", "departments:write",
        "faculties:read", "faculties:write",
        # Institutional-readiness audit (2026-09): frontend already shows
        # DIRECTOR "rooms:manage" (src/lib/permissions.ts) and infrastructure.py
        # had no permission check at all on room/program writes (see that
        # file), so this gap only surfaced now that the endpoints are
        # actually gated — without this, DIRECTOR would 403 on a save it
        # could previously (accidentally) make.
        "rooms:read", "rooms:write",
        "programs:read", "programs:write",
        "analytics:read", "reports:read", "finance:read",
        # Permissions audit (2026-09): frontend shows DIRECTOR the
        # /admin/finances nav item (fees:read) and read-only invoices/
        # payment_status — but every finance endpoint (payments.py,
        # aliases.py's /invoices/ mirror) is actually gated on
        # "payments:read"/"payments:write", never "finance:read" (dead
        # permission, checked nowhere in the backend). Without this,
        # DIRECTOR 403s on their own Finances page. Read-only, matching
        # what the frontend grants (no fees:manage/invoices:create/
        # payments:create for this role).
        "payments:read",
        "audit:read", "audit:write",
        "rgpd:read", "rgpd:write",
        "admissions:read", "admissions:write",
        "inventory:read", "inventory:write",
        "hr:read", "hr:write",
        # Droits RH par donnée (LOT-03, matrice validée le 2026-11-30).
        "hr_directory:read", "hr_directory:write", "hr_leave:read", "hr_leave:write", "hr_contracts:read", "hr_contracts:write", "hr_payroll:read",
        # Permissions audit (2026-09), same gap as TENANT_ADMIN above:
        # frontend grants DIRECTOR "teacher_progress:read" for
        # /admin/teacher-hours, but the backend permission and the
        # /hr/teacher-work-hours/ endpoints themselves didn't exist.
        "teacher_progress:read", "teacher_progress:write",
        # Permissions audit (2026-09): frontend grants DIRECTOR "rooms:read"
        # for /admin/bookings, but GET/POST /school-life/bookable-resources/
        # and /school-life/bookings/ are gated on school_life:read/write,
        # which only TENANT_ADMIN and TEACHER had — a 404 for DIRECTOR
        # (the endpoints themselves didn't exist at all until this fix).
        "school_life:read", "school_life:write",
        # Institutional-readiness audit (2026-09): DIRECTOR already has
        # route-level access to /admin/announcements (src/App.tsx,
        # AdminLayout allowedRoles) — added while closing the
        # create_announcement/delete_announcement authorization hole in
        # communication.py (see that file), same pattern as the hr.py fix.
        "communications:read", "communications:write",
        # Institutional-readiness audit (2026-09): DIRECTOR links parents to
        # students via LinkParentDialog/StudentForm (same students:write
        # gated UI) but GET /parents/ had no permission check at all — see
        # the fix in operational/parents.py::list_parents.
        "parents:read", "parents:link",
    ],
    "DEPARTMENT_HEAD": [
        "users:read",
        "students:read",
        "grades:read", "grades:write",
        "attendance:read", "attendance:write",
        "subjects:read", "subjects:write",
        "settings:read",
        "schedule:read", "schedule:write",
        "admissions:read",
        # Permissions audit (2026-09), continuing the DIRECTOR/finance fix:
        # frontend shows DEPARTMENT_HEAD the "/admin/elearning" nav item
        # (homework:read) — GET /analytics/elearning/courses/ and
        # .../enrollments/ are gated on homework:read, which this role
        # never had. Also shows "/admin/enrollments" (enrollments:read) —
        # GET /enrollments/ (aliases.py) is gated on enrollments:read,
        # also missing. Both 403'd on their own sidebar link.
        "homework:read",
        "enrollments:read",
        # Institutional-readiness audit (2026-09): frontend already
        # describes this role as "Gestion complète du département"
        # (src/lib/permissions.ts, "department:own") but academic/
        # departments.py had no matching backend permission — DEPARTMENT_HEAD
        # held neither departments:write nor settings:write, so they could
        # view departments (via settings:read) but never edit even their
        # own. departments:write is deliberately NOT granted here (that
        # would let them edit or delete ANY department in the tenant, not
        # just their own) — read_department's update endpoint instead
        # allows a departments:read holder to edit only the department
        # they head (Department.head_id), see that endpoint's own comment.
        "departments:read",
        "faculties:read",
        # Permissions audit (2026-09), same gap as TENANT_ADMIN/DIRECTOR
        # above: frontend grants DEPARTMENT_HEAD "teacher_progress:read"
        # for /admin/teacher-hours, but neither the backend permission nor
        # the /hr/teacher-work-hours/ endpoints existed at all.
        "teacher_progress:read", "teacher_progress:write",
        # Permissions audit (2026-09), same gap as TENANT_ADMIN/DIRECTOR
        # above: frontend grants DEPARTMENT_HEAD "rooms:read" for
        # /admin/bookings, but school_life:read/write (what those endpoints
        # are actually gated on) was missing.
        "school_life:read", "school_life:write",
    ],
    "TEACHER": [
        "users:read",
        "students:read", "grades:read", "grades:write",
        "attendance:read", "attendance:write",
        "subjects:read", "settings:read",
        "schedule:read",
        "homework:read", "homework:write",
        "school_life:read", "school_life:write",
    ],
    "STUDENT": ["me:read", "grades:read", "attendance:read", "schedule:read", "settings:read",
                "homework:read"],
    "PARENT": ["me:read", "students:read", "grades:read", "attendance:read", "settings:read",
               "payments:read", "homework:read",
               # Réinscription de SES enfants uniquement (contrôle d'appartenance
               # dans admissions.create_my_reenrollment) — 2026-11-03.
               "admissions:reenroll"],
    # SECURITY FIX (institutional-readiness audit, 2026-09): "students:read"
    # and "attendance:read" removed — neither was ever granted to ALUMNI on
    # the frontend (src/lib/permissions.ts), no legitimate ALUMNI workflow
    # calls GET /students/, /students/{id}/ or any attendance:read-gated
    # route, and without any ownership scoping on those endpoints they let
    # any alumnus enumerate every current student's profile, or every
    # attendance record, tenant-wide via a direct API call. grades:read is
    # kept (the frontend does grant it, for the alumnus's own historical
    # grades/report card) but is now scoped to the caller's own student
    # record, like STUDENT — see _allowed_student_ids_for_caller callers.
    "ALUMNI": ["grades:read", "schedule:read", "subjects:read"],
    "STAFF": ["users:read", "students:read", "students:write", "attendance:read",
              "settings:read",
              "admissions:read", "admissions:write", "inventory:read", "inventory:write",
              # Permissions audit (2026-09), same sweep as the finance fix
              # above: frontend shows STAFF "/admin/enrollments"
              # (enrollments:read) — GET /enrollments/ (aliases.py) is
              # gated on enrollments:read — and frontend also grants STAFF
              # enrollments:create/update/manage (src/lib/permissions.ts),
              # implying the UI exposes write actions on that same page,
              # so enrollments:write is granted too rather than leaving a
              # second, subtler 403 on save.
              "enrollments:read", "enrollments:write",
              # Institutional-readiness audit (2026-09): STAFF already has
              # route-level access to /admin/hr (src/App.tsx AdminLayout
              # allowedRoles) but no matching backend permission — added
              # here as part of closing the hr.py authorization hole (see
              # that file's module docstring) rather than removing access
              # this role's UI already exposes.
              "hr:read", "hr:write",
              # Droits RH par donnée (LOT-03, matrice validée le 2026-11-30).
              "hr_directory:read",
              # Permissions audit (2026-09), same gap as TENANT_ADMIN/
              # DIRECTOR/DEPARTMENT_HEAD above: frontend grants STAFF
              # "teacher_progress:read" for /admin/teacher-hours, but
              # neither the backend permission nor the
              # /hr/teacher-work-hours/ endpoints existed at all.
              "teacher_progress:read", "teacher_progress:write",
              "communications:read", "communications:write",  # announcements fix, see communication.py
              "parents:read",  # links parents to students, see parents.py::list_parents fix
              # Institutional-readiness audit (2026-09): the student
              # create/edit form (useStudentForm.ts) fetches GET
              # /departments/{id}/ to auto-generate a registration number —
              # STAFF holds students:write (can create/edit students) but
              # academic/departments.py used to be gated on settings:read,
              # which STAFF also holds; switching that endpoint to the
              # dedicated departments:read permission would have silently
              # broken this form for STAFF without this grant.
              "departments:read",
              # Permissions audit (2026-09): frontend grants STAFF
              # "schedule:read" for /admin/schedule (AdminLayout.tsx), but
              # schedule.py's GET/PUT routes are gated on schedule:read/
              # write, neither of which STAFF held — a 403 on the STAFF's
              # own visible nav link.
              "schedule:read", "schedule:write",
              # Permissions audit (2026-09): frontend grants STAFF
              # "attendance:read" for /admin/scan (QR check-in scanning),
              # but the actual POST /school-life/check-ins/ the page
              # submits to is gated on school_life:write via
              # _can_access_checkin_for_student() — STAFF held neither
              # school_life:read nor school_life:write, so every scan
              # 403'd despite the nav link and page being visible.
              "school_life:read", "school_life:write",
              # Permissions audit (2026-09): frontend grants STAFF
              # "dashboard:admin" for /admin/analytics, /admin/decision-
              # support and /admin/ministry-reporting, but every KPI call
              # those pages make is gated on analytics:read, which STAFF
              # never held.
              "analytics:read"],
    "ACCOUNTANT": ["finance:read", "finance:write", "students:read", "payments:read", "payments:write",
                    "inventory:read", "settings:read",
                    "hr:read", "hr:write",
                    # Droits RH par donnée (LOT-03, matrice validée le 2026-11-30).
                    "hr_directory:read", "hr_leave:read", "hr_contracts:read", "hr_payroll:read", "hr_payroll:write",
                    "communications:read", "communications:write",  # same fix as STAFF above
                    # Permissions audit (2026-09): frontend grants
                    # ACCOUNTANT "dashboard:admin" for the same analytics
                    # pages as STAFF above; same missing analytics:read gap.
                    "analytics:read"],
    "SECRETARY": ["users:read", "students:read", "students:write", "attendance:read", "attendance:write",
                  "grades:read", "settings:read",
                  "admissions:read", "admissions:write",
                  "enrollments:read", "enrollments:write",
                  "certificates:read", "certificates:write",
                  "inventory:read", "inventory:write",
                  "hr:read", "hr:write",
                  # Droits RH par donnée (LOT-03, matrice validée le 2026-11-30).
                  "hr_directory:read", "hr_directory:write", "hr_leave:read", "hr_leave:write",
                  "teacher_progress:read", "teacher_progress:write",  # same fix as STAFF above
                  # Permissions audit (2026-09): frontend grants SECRETARY
                  # "rooms:read" for /admin/bookings, but school_life:read/
                  # write (what those endpoints are actually gated on) was
                  # missing — same gap as DIRECTOR/DEPARTMENT_HEAD above.
                  "school_life:read", "school_life:write",
                  "communications:read", "communications:write",  # same fix as STAFF above
                  "parents:read",  # same fix as STAFF above
                  # Relier un parent existant à un élève (2026-12-14). Ni création de
                  # fiche parent, ni retrait d'un lien : settings:write.
                  "parents:link",
                  "departments:read",  # same student-form fix as STAFF above
                  # Permissions audit (2026-09): frontend grants SECRETARY
                  # "schedule:read" for /admin/schedule and "dashboard:admin"
                  # for /admin/analytics etc. — same two gaps as STAFF above.
                  "schedule:read", "schedule:write",
                  "analytics:read"],
    # National audit Phase 2 — first institutional role above TENANT_ADMIN.
    # Deliberately narrow: a single permission for cross-tenant AGGREGATE
    # counts only (app/api/v1/endpoints/core/ministry.py). MINISTRY_ADMIN
    # never gets "*" or per-tenant permissions like students:read — it must
    # never be able to read one establishment's actual student/financial
    # records, only how many establishments/students exist per region/type.
    # Platform-level like SUPER_ADMIN (tenant_id NULL on its UserRole row).
    "MINISTRY_ADMIN": ["ministry:read"],
    # National-readiness audit, 2026-09 — third institutional role, same
    # class as MINISTRY_ADMIN (platform-level, tenant_id NULL, ministry:read
    # only, full national visibility on /ministry/overview/ — see
    # _institutional_scope() in ministry.py). Distinct from MINISTRY_ADMIN
    # in intent (audit/inspection rather than administration) but identical
    # in access today; a narrower or different permission set is a decision
    # for whenever inspector-specific endpoints exist, not before.
    "NATIONAL_INSPECTOR": ["ministry:read"],
    # National audit Phase 7 — second institutional role. Unlike
    # MINISTRY_ADMIN, a REGIONAL_DIRECTOR is NOT platform-level: they keep
    # their normal tenant_id (they run one establishment) but are also
    # granted ministry:read so the /ministry/overview/ endpoint can identify
    # them and narrow the aggregate to their own tenant's region only —
    # enforced in ministry.py, not by this permission alone.
    "REGIONAL_DIRECTOR": ["ministry:read"],
    # National audit Phase 5 (préfecture/commune roadmap) — same pattern as
    # REGIONAL_DIRECTOR, one step narrower each: PREFECTURE_ADMIN keeps
    # their own tenant_id and is narrowed to their own tenant's prefecture,
    # COMMUNE_ADMIN to their own tenant's commune. Enforced in ministry.py,
    # not by this permission alone.
    "PREFECTURE_ADMIN": ["ministry:read"],
    "COMMUNE_ADMIN": ["ministry:read"],
}

def user_has_permission(current_user: dict, permission: str) -> bool:
    """Same grant logic as require_permission()'s dependency, exposed as a
    plain function for endpoints that need to branch on a permission
    in-line (e.g. redacting a field) rather than 403ing the whole request."""
    user_roles = current_user.get("roles", [])
    user_permissions: set[str] = set()

    for role in user_roles:
        perms = ROLE_PERMISSIONS.get(role, [])
        user_permissions.update(perms)

    resource = permission.split(":")[0]
    return (
        "*" in user_permissions
        or permission in user_permissions
        or f"{resource}:*" in user_permissions
    )


def require_permission(permission: str):
    def decorator(current_user: dict = Depends(get_current_user)):
        granted = user_has_permission(current_user, permission)

        if not granted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission refusée: {permission}",
            )

        # SECURITY (P0 — differentiated revocation policy): a SENSITIVE
        # operation must never proceed on an unverifiable revocation status,
        # even for a non-privileged role (e.g. an ACCOUNTANT posting a payment,
        # a DIRECTOR editing users). If the blacklist/logout-all check could
        # not reach Redis this request, refuse with a controlled 503 instead of
        # trusting a possibly-revoked token. Privileged ACCOUNTS are already
        # blocked upstream in get_current_user; this covers privileged
        # OPERATIONS performed by otherwise-normal accounts.
        if (
            permission in SENSITIVE_PERMISSIONS
            and _privileged_fail_closed()
            and not current_user.get("_revocation_verified", True)
        ):
            logger.error(
                "Revocation status unverifiable (Redis down) for sensitive operation %s "
                "by user %s — refusing with 503 (fail-closed).",
                permission, current_user.get("id"),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Le contrôle de révocation du jeton est momentanément indisponible pour cette opération sensible. Réessayez plus tard.",
                headers={"Retry-After": "5"},
            )

        return current_user

    return decorator


# ─── Feature Gating — Plan hierarchy ─────────────────────────────────────────

# Numeric weight per plan level (higher = more features) : _PLAN_WEIGHT,
# importé de app/services/plan_catalog.py (grille du 2026-10-26 ; pas d'offre
# gratuite, « starter » / « free » valent 0).

# Statuses that count as "access granted" for a paid or trial period
_ACTIVE_STATUSES = {"active", "trialing"}


def require_plan(min_plan: str):
    """FastAPI dependency factory: enforce a minimum subscription plan.

    Usage::

        @router.post("/ai/chat/")
        async def chat(
            _plan: None = Depends(require_plan("standard")),
            current_user: dict = Depends(get_current_user),
        ):
            ...

    Rules
    -----
    * SUPER_ADMIN always passes (platform-level).
    * Tenants with ``subscription_status`` in {"active", "trialing"} AND
      ``subscription_plan`` weight >= ``min_plan`` weight are allowed.
    * Everyone else gets HTTP 402 with an upgrade prompt.
    * Fail-closed : tenant introuvable -> HTTP 403 ``TENANT_NOT_FOUND`` ;
      erreur base de données -> HTTP 503 ; toute autre exception se propage
      (jamais d'accès accordé par défaut). ``Retry-After: 5`` est posé sur
      l'exception mais ``http_exception_handler`` ne le transmet pas
      actuellement au client (ticket séparé).

    Note : la table ``tenants`` n'a pas de RLS (exclue par la migration
    659b47b029bd), d'où l'usage de ``SessionLocal()`` sans contexte tenant.
    ``test_auth_rls_restricted_role.py`` fige cet invariant.
    """
    min_weight = _PLAN_WEIGHT.get(min_plan.lower(), 0)
    if min_weight == 0:
        # Une offre inconnue (ex. ancien « pro » renommé) donnerait un seuil 0
        # que tout établissement franchirait : refus dès l'import du module.
        raise ValueError(f"require_plan: offre inconnue ou gratuite '{min_plan}'")

    def _check(current_user: dict = Depends(get_current_user)) -> dict:
        # SUPER_ADMIN bypasses all plan checks
        roles = current_user.get("roles", [])
        if "SUPER_ADMIN" in roles:
            return current_user

        # tenant_id issu de la base pour les non-SUPER_ADMIN (get_current_user) ;
        # SUPER_ADMIN déjà court-circuité. Garde de facturation, pas un endpoint :
        # pas de resolve_current_tenant_id.
        tenant_id = current_user.get("tenant_id")
        if not tenant_id:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "error": "PLAN_REQUIRED",
                    "required_plan": min_plan,
                    "message": (
                        f"Cette fonctionnalité nécessite le plan '{min_plan}' ou supérieur. "
                        "Passez à un plan supérieur pour y accéder."
                    ),
                    "upgrade_url": "/billing",
                },
            )

        from sqlalchemy.exc import SQLAlchemyError

        try:
            from app.core.database import AuthSessionLocal
            from app.models.tenant import Tenant as _Tenant

            # Pool d'authentification : cette dépendance s'exécute alors que la
            # requête tient déjà sa connexion du pool principal (DB-POOL-DEADLOCK-01).
            with AuthSessionLocal() as db:
                tenant = db.query(_Tenant).filter(_Tenant.id == tenant_id).first()
                if not tenant:
                    logger.error("require_plan: tenant %s introuvable — accès refusé (fail-closed)", tenant_id)
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "error": "TENANT_NOT_FOUND",
                            # error_code : seule clé propagée au client par http_exception_handler
                            "error_code": "TENANT_NOT_FOUND",
                            "message": "Établissement introuvable ou inaccessible.",
                        },
                    )

                plan = (tenant.subscription_plan or "starter").lower()
                sub_status = (tenant.subscription_status or "trialing").lower()

                # Essai : borné par trial_ends_at. Sans date de fin, il n'y a
                # plus d'essai illimité (pas d'offre gratuite) : expiré.
                if sub_status == "trialing":
                    from datetime import datetime, timezone
                    if (
                        tenant.trial_ends_at is None
                        or tenant.trial_ends_at < datetime.now(timezone.utc).replace(tzinfo=None)
                    ):
                        sub_status = "expired"

                plan_weight = _PLAN_WEIGHT.get(plan, 0)

                if sub_status in _ACTIVE_STATUSES and plan_weight >= min_weight:
                    return current_user

                # Build friendly upgrade message
                if sub_status not in _ACTIVE_STATUSES:
                    message = (
                        f"Votre abonnement est '{sub_status}'. "
                        "Renouvelez votre abonnement pour accéder à cette fonctionnalité."
                    )
                else:
                    message = (
                        f"Cette fonctionnalité nécessite le plan '{min_plan}' ou supérieur "
                        f"(plan actuel : '{plan}'). Passez à un plan supérieur pour y accéder."
                    )

                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail={
                        "error": "PLAN_REQUIRED",
                        "required_plan": min_plan,
                        "current_plan": plan,
                        "current_status": sub_status,
                        "message": message,
                        "upgrade_url": "/billing",
                    },
                )

        except HTTPException:
            raise
        except SQLAlchemyError:
            logger.exception("require_plan: contrôle du plan impossible (erreur base de données) — refus 503 (fail-closed)")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Le contrôle de l'abonnement est momentanément indisponible. Réessayez plus tard.",
                headers={"Retry-After": "5"},
            )

    return _check
