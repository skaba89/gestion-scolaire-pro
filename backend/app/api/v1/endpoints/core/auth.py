import logging
import os
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordRequestForm
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator
from slowapi import Limiter
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from app.core.client_ip import get_client_ip
from app.core.config import settings
from app.core.database import (
    find_user_in_owner_tenant,
    get_db,
    resolve_authenticated_user_row,
    switch_tenant_context,
)
from app.core.security import PRIVILEGED_ROLES, TENANT_DEACTIVATED_DETAIL, create_access_token, get_current_user, require_permission, validate_token_version, verify_password, verify_token_raw
from app.models.user import User
from app.models.user_role import UserRole
from app.services.plan_catalog import start_trial

logger = logging.getLogger(__name__)
router = APIRouter()


def _login_rate_limit_key(request: Request) -> str:
    """Rate-limit key for this module's `limiter` — shared by every
    @limiter.limit(...) route below (login, refresh, logout, change-
    password, register, register-school, bootstrap, forgot/reset-password).

    Delegates to app.core.client_ip.get_client_ip_or_load_test_bypass
    (national-readiness audit, 2026-09 — extracted from here so the
    app-wide default limiter in app/main.py can share the exact same,
    already-audited X-Load-Test-Token bypass instead of each limiter
    needing its own copy; see that function's docstring for the full
    rationale and docs/runbooks/load-testing.md for how a campaign uses
    it)."""
    from app.core.client_ip import get_client_ip_or_load_test_bypass
    return get_client_ip_or_load_test_bypass(request)


limiter = Limiter(key_func=_login_rate_limit_key)


# ─── Token Blacklist Helpers ─────────────────────────────────────────────

async def blacklist_token(token_jti: str, expires_in_seconds: int) -> None:
    """Add a token to the blacklist in Redis until it naturally expires.

    Uses the token's JTI (or a hash if JTI is absent) as the key, with an
    expiry matching the remaining token lifetime so Redis auto-cleans.
    """
    try:
        from app.core.cache import redis_client
        key = f"token_blacklist:{token_jti}"
        await redis_client.set(key, "1", expire=expires_in_seconds)
    except Exception as exc:
        # Redis unavailable — log but don't block the request
        logger.warning("Failed to blacklist token (Redis unavailable): %s", exc)


async def is_token_blacklisted(token_jti: str) -> bool:
    """Check if a token has been blacklisted."""
    try:
        from app.core.cache import redis_client
        key = f"token_blacklist:{token_jti}"
        return await redis_client.exists(key)
    except Exception as exc:
        # Redis unavailable — log WARNING and fail-open to avoid blocking all requests
        logger.warning("Redis unavailable during blacklist check (fail-open): %s", exc)
        return False


async def blacklist_all_user_tokens(user_id: str, except_jti: str = None) -> int:
    """Blacklist all active tokens for a user by incrementing their token version.

    Instead of tracking individual tokens, we use a 'token_version' counter.
    Each time a token is created, it includes the current version.
    When logout-all is called, we increment the version, invalidating
    all tokens with older versions.

    Returns the new token version number.
    """
    try:
        from app.core.cache import redis_client
        key = f"user_token_version:{user_id}"
        # Atomically increment the version
        import asyncio
        client = await redis_client.client
        new_version = await client.incr(f"sfp:{key}")
        # Set a long expiry so it doesn't disappear
        await client.expire(f"sfp:{key}", 86400 * 30)  # 30 days
        logger.info("Token version for user %s bumped to %d", user_id, new_version)
        await _revoke_registered_sessions(user_id)
        return new_version
    except Exception as exc:
        logger.warning("Failed to bump token version (Redis unavailable): %s", exc)
        return 0


async def _revoke_registered_sessions(user_id: str) -> list[str]:
    """Retire du registre toutes les sessions de l'utilisateur (déconnexion
    globale, mot de passe changé, compte désactivé). Les jetons eux-mêmes
    sont déjà invalidés par le changement de token_version ; ceci empêche
    seulement qu'ils restent listés comme « connectés »."""
    from app.core.sessions import SessionStoreUnavailable, revoke_all_sessions
    try:
        return await revoke_all_sessions(str(user_id))
    except SessionStoreUnavailable as exc:
        logger.error("Session registry unavailable, sessions of user %s still listed: %s", user_id, exc)
        return []


class Token(BaseModel):
    access_token: str = ""
    token_type: str = "bearer"
    refresh_token: str | None = None
    expires_in: int = 0
    token_version: int | None = None
    # Set instead of the fields above when MFA must be verified before a
    # real session token can be issued — see _issue_full_session_token()
    # and POST /mfa/login/verify/.
    mfa_required: bool = False
    mfa_token: str | None = None
    # Set instead when a privileged account has no MFA while ENFORCE_MFA=true:
    # mfa_setup_token only allows enrolling a TOTP factor through
    # POST /mfa/setup/enroll/ + /mfa/setup/verify/, which then issues the
    # real session.
    mfa_setup_required: bool = False
    mfa_setup_token: str | None = None


async def _issue_full_session_token(db: Session, user: "User", roles: list[str], request: Request) -> Token:
    """Open a server-side session and mint the real access token for a login
    that has fully completed (password, and MFA code if the account requires
    one). Shared by login() and the two MFA completion routes (mfa.py) so
    every path keeps identical session/token semantics (session id, cap,
    jti, token version, audit)."""
    from app.core.sessions import create_session
    from app.utils.audit import AUTH_LOGIN_SUCCESS, AUTH_SESSION_EVICTED, record_auth_event

    token_version = 0
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        version_str = await client.get(f"sfp:user_token_version:{user.id}")
        if version_str:
            token_version = int(version_str)
    except Exception as exc:
        # Same fail-open as the revocation checks: a token minted with tv=0
        # while a logout-all is in effect is refused by get_current_user()
        # as soon as Redis answers again.
        logger.warning("Redis unavailable while reading token version at login (tv=0 issued): %s", exc)

    import hashlib
    token_jti = hashlib.sha256(f"{user.id}:{datetime.now(timezone.utc).timestamp()}".encode()).hexdigest()[:16]

    tenant_id = str(user.tenant_id) if user.tenant_id else None
    user_agent = request.headers.get("user-agent")
    # Plafond de sessions simultanées : les plus anciennes sont fermées
    # (jamais de refus de connexion), chacune journalisée.
    session_id, evicted = await create_session(str(user.id), tenant_id, get_client_ip(request), user_agent)
    for evicted_sid in evicted:
        record_auth_event(
            db, request=request, user_id=str(user.id), tenant_id=tenant_id,
            action=AUTH_SESSION_EVICTED, severity="WARNING",
            details={"session_id": evicted_sid, "reason": "max_concurrent_sessions"},
        )
    record_auth_event(
        db, request=request, user_id=str(user.id), tenant_id=tenant_id,
        action=AUTH_LOGIN_SUCCESS,
        details={"session_id": session_id, "login": user.email, "mfa": bool(getattr(user, "mfa_enabled", False))},
    )

    try:
        access_token = create_access_token(
            {
                "sub": str(user.id),
                "email": user.email,
                "preferred_username": user.username,
                "tenant_id": str(user.tenant_id) if user.tenant_id else None,
                "roles": roles,
                "jti": token_jti,
                "sid": session_id,
                "tv": token_version,
                # Original login time, carried unchanged by every refresh:
                # bounds the whole session to SESSION_MAX_AGE_DAYS.
                "auth_time": int(datetime.now(timezone.utc).timestamp()),
            }
        )
    except Exception as tok_err:
        logger.error("Token creation failed: %s", tok_err, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token generation error. The server may be misconfigured (check SECRET_KEY).",
        )

    return Token(
        access_token=access_token,
        token_type="bearer",
        refresh_token=None,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        token_version=token_version,
    )


class UserInfo(BaseModel):
    id: str
    email: str
    username: str
    roles: list[str]
    tenant_id: str | None


# ─── Login Rate Limiting Constants ────────────────────────────────────────
MAX_LOGIN_ATTEMPTS = 5          # Max failed attempts before lockout
LOGIN_LOCKOUT_DURATION = 900    # Lockout duration in seconds (15 minutes)


async def _check_account_lockout(user_id: str) -> tuple[bool, int]:
    """Check if an account is locked due to too many failed login attempts.

    Returns (is_locked, remaining_attempts).
    Uses Redis to track per-account failed attempts.
    """
    try:
        from app.core.cache import redis_client
        client = await redis_client.client

        key = f"sfp:login_attempts:{user_id}"
        attempts_str = await client.get(key)

        if attempts_str:
            attempts = int(attempts_str)
            if attempts >= MAX_LOGIN_ATTEMPTS:
                # Check if lockout has expired
                ttl = await client.ttl(key)
                if ttl and ttl > 0:
                    return True, 0  # Account is locked
                else:
                    # Lockout expired — reset counter
                    await client.delete(key)
                    return False, MAX_LOGIN_ATTEMPTS
            return False, MAX_LOGIN_ATTEMPTS - attempts
        return False, MAX_LOGIN_ATTEMPTS
    except Exception:
        # Redis unavailable — skip lockout check (fail-open)
        logger.warning("Redis unavailable during lockout check (fail-open)")
        return False, MAX_LOGIN_ATTEMPTS


async def _record_failed_login(user_id: str) -> int:
    """Record a failed login attempt. Returns the new attempt count."""
    try:
        from app.core.cache import redis_client
        client = await redis_client.client

        key = f"sfp:login_attempts:{user_id}"
        new_count = await client.incr(key)
        if new_count == 1:
            # First failure — set expiry
            await client.expire(key, LOGIN_LOCKOUT_DURATION)
        return new_count
    except Exception:
        return 0


async def _reset_login_attempts(user_id: str) -> None:
    """Clear failed login attempts after a successful login."""
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        # SECURITY: Use raw key with sfp: prefix to match _record_failed_login key format
        await client.delete(f"sfp:login_attempts:{user_id}")
    except Exception:
        pass


def _own_tenant_id(current_user: dict) -> str | None:
    """Tenant PROPRE du compte (jamais celui consulté par un SUPER_ADMIN via
    X-Tenant-ID) : un événement d'authentification appartient au compte.
    Repli sur tenant_id pour les dépendances simulées des tests."""
    if "_own_tenant_id" in current_user:
        return current_user["_own_tenant_id"]
    return current_user.get("tenant_id")


def _audit_login_failure(db: Session, request: Request, user: "User", reason: str, **extra) -> None:
    """Échec de connexion d'un compte EXISTANT, journalisé dans son
    établissement. Un identifiant inconnu n'a pas de tenant où l'écrire : il
    reste dans les journaux applicatifs (WARNING ci-dessus)."""
    from app.utils.audit import AUTH_LOGIN_FAILED, record_auth_event

    record_auth_event(
        db, request=request, user_id=str(user.id),
        tenant_id=str(user.tenant_id) if user.tenant_id else None,
        action=AUTH_LOGIN_FAILED, severity="WARNING",
        details={"reason": reason, "login": user.email, **extra},
    )


@router.post("/login/", response_model=Token)
@limiter.limit("5/minute")
async def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    try:
        # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
        # /auth/login/ is pre-authentication - no tenant is known yet, and
        # `users.email`/`users.username` are globally unique (one account
        # per identity, not per tenant), so this lookup is inherently a
        # search across every tenant. A plain query here found NOTHING for
        # a tenant-scoped user under a role that actually enforces RLS
        # (NOSUPERUSER NOBYPASSRLS) - confirmed empirically - since `users`
        # deliberately carries no platform-wide RLS bypass. See
        # find_user_across_all_tenants()'s docstring for the full
        # reasoning and why this is not a bypass added to the RLS policy.
        # PERFORMANCE (20261009_0001): the owning tenant is resolved in one
        # call instead of a tenant-by-tenant sweep — constant cost on this
        # unauthenticated endpoint, whatever the number of tenants.
        # Normalize surrounding whitespace for BOTH login identifiers.
        # Previously only emails were trimmed; usernames with trailing spaces
        # failed even though the corresponding account existed.
        login_identifier = form_data.username.strip()
        user = find_user_in_owner_tenant(
            db,
            lambda _db: _db.query(User)
            .filter(or_(User.email == login_identifier.lower(), User.username == login_identifier))
            .first(),
            by="login",
            value=login_identifier,
        )

        if not user:
            # SECURITY: Perform a dummy password hash to prevent timing-based
            # user enumeration. Without this, "user not found" returns faster
            # than "wrong password" because bcrypt verification is skipped.
            # PERFORMANCE (P606 L2): bcrypt off the event loop — called inline
            # in this async endpoint it froze the whole worker for every attempt.
            await run_in_threadpool(
                verify_password, form_data.password, "$2b$12$V2NPLcxm.TXE23pmyVwOKORVvLb7Fwt6prAeWA4nfhdYjoltWYDdy"
            )
            logger.warning("Login failed: no user found for '%s'", form_data.username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check per-account lockout (prevents distributed brute-force)
        is_locked, remaining = await _check_account_lockout(str(user.id))
        if is_locked:
            logger.warning("Login blocked: account %s is locked due to too many failed attempts", user.email)
            _audit_login_failure(db, request, user, "account_locked")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account temporarily locked due to too many failed login attempts. Please try again later.",
                headers={"WWW-Authenticate": "Bearer", "Retry-After": str(LOGIN_LOCKOUT_DURATION)},
            )

        # Check user is active
        if not user.is_active:
            logger.warning("Login failed: user '%s' (id=%s) is inactive", user.email, user.id)
            _audit_login_failure(db, request, user, "account_disabled")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Account is disabled. Contact an administrator.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check password_hash is set
        stored_hash = getattr(user, "password_hash", None)
        if not stored_hash:
            logger.error(
                "Login failed: user '%s' (id=%s) has NULL/empty password_hash. "
                "This user cannot log in until a password is set. "
                "Use ADMIN_DEFAULT_PASSWORD env var or /auth/bootstrap/ endpoint.",
                user.email, user.id,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="No password set for this account. Contact an administrator to reset it.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Verify password (wrap in try/except to handle malformed hashes gracefully)
        try:
            password_ok = await run_in_threadpool(verify_password, form_data.password, stored_hash)
        except Exception as pw_err:
            logger.error("Password verification crashed for user '%s': %s", user.email, pw_err, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Password verification error. Contact an administrator.",
            )

        if not password_ok:
            attempts = await _record_failed_login(str(user.id))
            logger.info("Login failed: wrong password for '%s' (attempt %d/%d)", user.email, attempts, MAX_LOGIN_ATTEMPTS)
            _audit_login_failure(db, request, user, "invalid_password", attempts=attempts)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
        # find_user_in_owner_tenant() above always leaves this session's
        # RLS context reset to "no tenant" once it returns (see its
        # docstring) - correct for the search itself, but every query below
        # this point (user_roles, and anything a future change adds) is
        # this now-identified user's OWN tenant-scoped data, so the context
        # must be repositioned to their tenant before any of it runs.
        if not settings.is_sqlite and user.tenant_id:
            switch_tenant_context(db, str(user.tenant_id))

        # Verify the user's tenant is active (if they belong to one)
        if user.tenant_id:
            from app.models.tenant import Tenant
            tenant_obj = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
            if not tenant_obj or not getattr(tenant_obj, "is_active", True):
                logger.info("Login denied: tenant %s is inactive for user '%s'", user.tenant_id, form_data.username)
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your institution is currently deactivated. Please contact an administrator.",
                )

        roles = [role for (role,) in db.query(UserRole.role).filter(UserRole.user_id == user.id).all()]

        # SECURITY: Clear failed login attempts as soon as the password is
        # verified correct — lockout tracks password-guessing attempts, a
        # separate concern from the MFA code checked below (rate-limited on
        # its own endpoint).
        await _reset_login_attempts(str(user.id))

        # SECURITY: Enforce MFA check for privileged roles before issuing token.
        #
        # This used to be its own locally-defined set, maintained by hand in
        # parallel with app/core/security.py::PRIVILEGED_ROLES (used for
        # fail-closed token revocation) — the exact same set of roles for a
        # closely related security purpose, kept in two places. That
        # duplication caused three real, separate gaps over time
        # (institutional-readiness / national-readiness audits, 2026-09):
        # MINISTRY_ADMIN, then REGIONAL_DIRECTOR/PREFECTURE_ADMIN/
        # COMMUNE_ADMIN, were each added to PRIVILEGED_ROLES and granted
        # "ministry:read" without anyone remembering to add them here too,
        # so each held privileged, ministry-scoped access with no MFA
        # requirement until the gap was found and patched by hand. Importing
        # the same set directly removes the possibility of it happening a
        # fourth time — the next privileged role only needs to be added
        # once, in app/core/security.py.
        user_privileged_roles = [r for r in roles if r in PRIVILEGED_ROLES]
        mfa_enabled = getattr(user, "mfa_enabled", False)

        if user_privileged_roles and not mfa_enabled:
            enforce_mfa = settings.ENFORCE_MFA
            if enforce_mfa:
                # Used to be a bare 403: with no session the account could
                # never reach the enrollment screen, i.e. it was locked out
                # for good. Hand out a short-lived, roleless mfa_setup token
                # instead — it is refused everywhere except the two
                # /mfa/setup/ endpoints (see RESTRICTED_TOKEN_CLAIMS), so the
                # password alone still grants no access.
                logger.warning(
                    "Login gated: user '%s' has privileged role(s) %s but MFA is not enabled "
                    "(ENFORCE_MFA=true) — forced MFA enrollment required",
                    user.email, user_privileged_roles
                )
                mfa_setup_token = create_access_token(
                    {"sub": str(user.id), "mfa_setup": True},
                    expires_delta=timedelta(minutes=10),
                )
                return Token(mfa_setup_required=True, mfa_setup_token=mfa_setup_token)
            else:
                logger.warning(
                    "MFA not enabled for user '%s' with privileged roles %s. "
                    "Set ENFORCE_MFA=true to require MFA for privileged accounts.",
                    user.email, user_privileged_roles
                )

        # SECURITY (national-readiness audit, 2026-09, P1-5 follow-up): until
        # this fix, `mfa_enabled=True` only gated whether login was allowed
        # to proceed at all — the moment it was true, the code below issued
        # a fully valid access token with no second factor ever verified.
        # The SPA's own TwoFactorChallenge screen (ProtectedRoute.tsx) was
        # the only thing standing in the way, and it doesn't protect a
        # direct API caller holding that token. When MFA is enabled, issue
        # a short-lived, roleless "pending" token instead — the real
        # session token is only minted after /mfa/login/verify/ confirms a
        # TOTP or backup code (see mfa.py).
        if mfa_enabled:
            mfa_pending_token = create_access_token(
                {"sub": str(user.id), "mfa_pending": True},
                expires_delta=timedelta(minutes=5),
            )
            return Token(mfa_required=True, mfa_token=mfa_pending_token)

        return await _issue_full_session_token(db, user, roles, request)

    except HTTPException:
        raise
    except Exception as exc:
        # Catch ALL unhandled exceptions and log full traceback
        logger.error(
            "Unhandled login error for username='%s': [%s] %s",
            form_data.username, type(exc).__name__, exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Login error: {type(exc).__name__}. Check server logs for details.",
        )


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


@router.post("/refresh/", response_model=Token)
@limiter.limit("20/minute")
async def refresh_token(request: Request, db: Session = Depends(get_db)):
    """Refresh an access token.

    Accepts the (possibly expired) access token via Authorization header,
    decodes it WITHOUT checking expiry, validates the user still exists,
    and issues a new access token.
    """
    import hashlib

    # 1. Extract token from Authorization header
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token_str = auth_header.split(" ", 1)[1]

    # 2. Decode token WITHOUT expiry check
    payload = verify_token_raw(token_str)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # SECURITY: Check if token is blacklisted (logout was called)
    token_jti = payload.get("jti")
    if token_jti and await is_token_blacklisted(token_jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Session révoquée (par l'utilisateur, un administrateur ou l'éviction du
    # plafond) : ne peut plus être prolongée, quel que soit le jeton présenté.
    from app.core.sessions import is_session_revoked
    if await is_session_revoked(payload.get("sid")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session révoquée. Reconnectez-vous.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # SECURITY: session bounds. This endpoint accepts an EXPIRED token, and
    # used to accept one expired for any length of time: a token left in a
    # shared school computer's localStorage, or stolen, refreshed forever.
    now_ts = int(datetime.now(timezone.utc).timestamp())
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or now_ts - exp > settings.SESSION_IDLE_TIMEOUT_HOURS * 3600:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expirée après inactivité. Reconnectez-vous.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Tokens minted before `auth_time` existed get the current time once:
    # nobody is logged out by the deploy, and the cap applies from then on.
    auth_time = payload.get("auth_time")
    if not isinstance(auth_time, (int, float)):
        auth_time = now_ts
    elif now_ts - auth_time > settings.SESSION_MAX_AGE_DAYS * 86400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session trop ancienne. Reconnectez-vous.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # An impersonation token is deliberately short-lived (15 min, platform.py)
    # and refreshing it would mint a plain TENANT_ADMIN session that drops the
    # impersonated_by audit claim.
    if payload.get("impersonated_by"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Une session d'impersonation ne peut pas être prolongée.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # SECURITY: Reject refresh for a token invalidated by logout-all. Without
    # this, a token whose version was bumped stale by /auth/logout-all/ could
    # still refresh itself into a brand-new, fully valid token — silently
    # undoing the logout-all instead of being rejected by it.
    await validate_token_version(user_id, payload.get("tv", 0))

    # 3. Verify user still exists and is active
    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # /auth/refresh/ is a TenantMiddleware-exempt public path (no tenant
    # context set from THIS request), so a plain query here has the exact
    # same bug get_current_user() had - see resolve_authenticated_user_row()'s
    # docstring. The expired-but-still-signature-valid token being refreshed
    # already carries its own tenant_id claim (set at login from the DB),
    # which is what we use to position the RLS context for this lookup.
    user_db = resolve_authenticated_user_row(db, user_id, payload.get("tenant_id"))
    if not user_db or not user_db.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Same rule as /auth/login/ and get_current_user(): a deactivated
    # institution's sessions are not prolonged.
    if user_db.tenant_id:
        from app.models.tenant import Tenant
        tenant_obj = db.query(Tenant).filter(Tenant.id == user_db.tenant_id).first()
        if tenant_obj is not None and not tenant_obj.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=TENANT_DEACTIVATED_DETAIL)

    # 4. Fetch current roles from DB
    # SECURITY (audit P0-2): the DB is the single source of truth for roles.
    # The refreshed token carries ONLY the current DB roles — it is no longer
    # unioned with the old token's roles claim, so a role revoked in the DB
    # cannot be carried forward into a freshly minted token (which would keep
    # it alive for another full token lifetime, including on the WebSocket
    # path in realtime.py that trusts the token's roles claim).
    all_roles = list(dict.fromkeys(
        role for (role,) in db.query(UserRole.role).filter(UserRole.user_id == user_id).all()
    ))

    # 5. Generate new token
    token_jti = hashlib.sha256(f"{user_id}:{datetime.now(timezone.utc).timestamp()}".encode()).hexdigest()[:16]

    token_version = 0
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        version_str = await client.get(f"sfp:user_token_version:{user_id}")
        if version_str:
            token_version = int(version_str)
    except Exception as exc:
        logger.warning("Redis unavailable while reading token version at refresh: %s", exc)

    # Session serveur : le sid est CONSERVÉ — tous les jetons successifs d'un
    # appareil sont la même session (révoquée d'un coup, jamais comptée deux
    # fois dans le plafond). Un jeton antérieur au registre (sans sid) reçoit
    # sa session à son premier rafraîchissement.
    from app.core.sessions import create_session, touch_session
    session_tenant = str(user_db.tenant_id) if user_db.tenant_id else None
    session_id = payload.get("sid")
    if session_id:
        await touch_session(session_id, user_id, session_tenant, get_client_ip(request), request.headers.get("user-agent"))
    else:
        session_id, _evicted = await create_session(
            user_id, session_tenant, get_client_ip(request), request.headers.get("user-agent")
        )

    access_token = create_access_token(
        {
            "sub": user_id,
            "email": user_db.email,
            "preferred_username": user_db.username,
            "tenant_id": str(user_db.tenant_id) if user_db.tenant_id else None,
            "roles": all_roles,
            "jti": token_jti,
            "sid": session_id,
            "tv": token_version,
            "auth_time": int(auth_time),
        }
    )
    return Token(
        access_token=access_token,
        token_type="bearer",
        refresh_token=None,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        token_version=token_version,
    )


@router.post("/logout/")
@limiter.limit("20/minute")
async def logout(request: Request, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    # Blacklist the current token so it cannot be reused
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token_str = auth_header.split(" ")[1]
        # SECURITY: Extract JTI from the token payload (not from hash of token string).
        # The login sets JTI = sha256("user_id:timestamp")[:16], so we must match that.
        import hashlib
        try:
            import jwt as jwt_lib
            payload = jwt_lib.decode(
                token_str,
                settings.SECRET_KEY,
                algorithms=[settings.ALGORITHM],
                options={"verify_exp": False},
                audience="schoolflow-api",
                issuer="schoolflow-pro",
            )
            token_jti = payload.get("jti")
            if token_jti:
                await blacklist_token(token_jti, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        except Exception:
            # Fallback: blacklist by token hash if payload extraction fails
            token_jti = hashlib.sha256(token_str.encode()).hexdigest()[:16]
            await blacklist_token(token_jti, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)

    # Session serveur : révoquée, donc retirée de la liste des appareils et
    # inutilisable par tout autre jeton de la même session (refresh compris).
    from app.core.sessions import SessionStoreUnavailable, revoke_session
    from app.utils.audit import AUTH_LOGOUT, record_auth_event
    session_id = current_user.get("_session_id")
    if session_id:
        try:
            await revoke_session(current_user["id"], session_id)
        except SessionStoreUnavailable as exc:
            logger.error("Session %s could not be revoked at logout: %s", session_id, exc)
    record_auth_event(
        db, request=request, user_id=current_user["id"],
        tenant_id=_own_tenant_id(current_user), action=AUTH_LOGOUT,
        details={"session_id": session_id} if session_id else None,
    )

    logger.info("User '%s' logged out (token blacklisted)", current_user.get("email"))
    return {"message": "Successfully logged out"}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


def validate_password_strength(password: str) -> None:
    """Validate password meets minimum security requirements."""
    import re
    errors = []
    if len(password) < 8:
        errors.append("8+ chars")
    if not re.search(r'[A-Z]', password):
        errors.append("uppercase")
    if not re.search(r'[a-z]', password):
        errors.append("lowercase")
    if not re.search(r'[0-9]', password):
        errors.append("digit")
    if not re.search(r'[^A-Za-z0-9]', password):
        errors.append("special char")
    if errors:
        # Generic message — don't reveal exact policy to attackers
        raise HTTPException(
            status_code=422,
            detail="Le mot de passe ne respecte pas les critères de sécurité requis."
        )


@router.post("/change-password/")
@limiter.limit("5/minute")
async def change_password(
    request: Request,
    body: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change the authenticated user's password."""
    from app.core.security import verify_password, get_password_hash

    user_id = current_user.get("id")
    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # /auth/change-password/ is under the TenantMiddleware-exempt "/auth/"
    # prefix, so get_db()'s session here carries no tenant context at all -
    # same self-lookup bug as get_current_user() had, fixed the same way,
    # using the tenant_id get_current_user() already resolved.
    user = resolve_authenticated_user_row(db, user_id, current_user.get("tenant_id"))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if not await run_in_threadpool(verify_password, body.current_password, getattr(user, "password_hash", None)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")

    validate_password_strength(body.new_password)

    # SECURITY: Check password history to prevent reuse
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        import hashlib
        # Check last 5 password hashes
        for i in range(5):
            hist_key = f"sfp:pw_history:{user_id}:{i}"
            old_hash = await client.get(hist_key)
            if old_hash and await run_in_threadpool(verify_password, body.new_password, old_hash):
                raise HTTPException(
                    status_code=422,
                    detail="Ce mot de passe a été utilisé récemment. Veuillez en choisir un différent."
                )
        # Rotate password history
        # Shift entries: slot 4→delete, 3→4, 2→3, 1→2, 0→1
        for i in range(4, 0, -1):
            old = await client.get(f"sfp:pw_history:{user_id}:{i-1}")
            if old:
                await client.set(f"sfp:pw_history:{user_id}:{i}", old, ex=86400*365)
        # Store current hash in slot 0
        current_hash = getattr(user, "password_hash", None)
        if current_hash:
            await client.set(f"sfp:pw_history:{user_id}:0", current_hash, ex=86400*365)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Password history check failed (Redis unavailable): %s", exc)

    user.password_hash = await run_in_threadpool(get_password_hash, body.new_password)
    user.updated_at = datetime.now(timezone.utc)
    db.commit()

    # SECURITY: Invalidate all other sessions after password change
    await blacklist_all_user_tokens(str(user_id))

    from app.utils.audit import AUTH_PASSWORD_CHANGED, record_auth_event
    record_auth_event(
        db, request=request, user_id=str(user_id), tenant_id=_own_tenant_id(current_user),
        action=AUTH_PASSWORD_CHANGED, details={"method": "change_password"},
    )

    logger.info("User '%s' changed their password", current_user.get("email"))
    return {"message": "Password changed successfully"}


@router.post("/logout-all/")
@limiter.limit("5/minute")
async def logout_all_devices(request: Request, current_user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    """Logout from all devices by invalidating all tokens.

    Increments the user's token version in Redis. All future token
    validations will reject tokens with older version numbers.
    Also blacklists the current token immediately.
    """
    user_id = current_user.get("id")

    # Blacklist current token immediately
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token_str = auth_header.split(" ")[1]
        # SECURITY: Extract JTI from the token payload (not from a hash of the
        # raw token string) — the token was minted with jti = sha256("user_id:
        # timestamp")[:16] (see create_access_token/login), so hashing the
        # token string itself produces a different key and the blacklist
        # entry below silently never matches on lookup. Same fix already
        # applied in /auth/logout/ above; kept in sync here.
        import hashlib
        try:
            import jwt as jwt_lib
            payload = jwt_lib.decode(
                token_str,
                settings.SECRET_KEY,
                algorithms=[settings.ALGORITHM],
                options={"verify_exp": False},
                audience="schoolflow-api",
                issuer="schoolflow-pro",
            )
            token_jti = payload.get("jti")
            if token_jti:
                await blacklist_token(token_jti, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)
        except Exception:
            # Fallback: blacklist by token hash if payload extraction fails
            token_jti = hashlib.sha256(token_str.encode()).hexdigest()[:16]
            await blacklist_token(token_jti, settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)

    # Bump token version — invalidates all existing tokens for this user
    new_version = await blacklist_all_user_tokens(user_id)

    # blacklist_all_user_tokens() a aussi retiré toutes les sessions du registre.
    from app.utils.audit import AUTH_LOGOUT_ALL, record_auth_event
    record_auth_event(
        db, request=request, user_id=user_id, tenant_id=_own_tenant_id(current_user),
        action=AUTH_LOGOUT_ALL, details={"token_version": new_version},
    )

    logger.info("User '%s' logged out from all devices (token version bumped to %d)", current_user.get("email"), new_version)
    return {"message": "Logged out from all devices", "token_version": new_version}


@router.get("/sessions/")
@limiter.limit("30/minute")
async def list_my_sessions(request: Request, current_user: dict = Depends(get_current_user)):
    """Appareils connectés au compte courant (session courante signalée).

    Données propres au compte (comme /auth/logout/) : aucune permission
    d'établissement requise. Registre indisponible → 503, jamais une liste
    vide trompeuse."""
    from app.core.sessions import SessionStoreUnavailable, list_sessions

    try:
        sessions = await list_sessions(current_user["id"])
    except SessionStoreUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La liste des sessions est momentanément indisponible. Réessayez plus tard.",
            headers={"Retry-After": "5"},
        )
    current_sid = current_user.get("_session_id")
    return [s.to_public_dict(current_sid) for s in sessions]


@router.delete("/sessions/{session_id}/")
@limiter.limit("20/minute")
async def revoke_my_session(
    session_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Déconnecte l'un de MES appareils. Une session inconnue ou appartenant
    à un autre compte → 404 (aucune information sur son existence)."""
    from app.core.sessions import SessionStoreUnavailable, revoke_session
    from app.utils.audit import AUTH_SESSION_REVOKED, record_auth_event

    try:
        revoked = await revoke_session(current_user["id"], session_id)
    except SessionStoreUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La session n'a pas pu être révoquée (registre indisponible). Réessayez plus tard.",
            headers={"Retry-After": "5"},
        )
    if not revoked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session introuvable.")
    record_auth_event(
        db, request=request, user_id=current_user["id"], tenant_id=_own_tenant_id(current_user),
        action=AUTH_SESSION_REVOKED,
        details={"session_id": session_id, "by": "self", "current": session_id == current_user.get("_session_id")},
    )
    return {"message": "Session révoquée", "session_id": session_id}


class ForcedPasswordChangeRequest(BaseModel):
    new_password: str


@router.post("/reset-forced-password/")
@limiter.limit("5/minute")
async def reset_forced_password(
    request: Request,
    body: ForcedPasswordChangeRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reset password when forced change is required (no current password needed).

    Used when an admin has set must_change_password=True on a user account.
    The user must be authenticated but does not need to provide the old password.
    """
    from app.core.security import get_password_hash

    user_id = current_user.get("id")
    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # same "/auth/" TenantMiddleware-exempt self-lookup bug as
    # /auth/change-password/ above.
    user = resolve_authenticated_user_row(db, user_id, current_user.get("tenant_id"))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    validate_password_strength(body.new_password)

    # SECURITY: Check password history to prevent reuse
    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        import hashlib
        for i in range(5):
            hist_key = f"sfp:pw_history:{user_id}:{i}"
            old_hash = await client.get(hist_key)
            if old_hash and await run_in_threadpool(verify_password, body.new_password, old_hash):
                raise HTTPException(
                    status_code=422,
                    detail="Ce mot de passe a été utilisé récemment. Veuillez en choisir un différent."
                )
        for i in range(4, 0, -1):
            old = await client.get(f"sfp:pw_history:{user_id}:{i-1}")
            if old:
                await client.set(f"sfp:pw_history:{user_id}:{i}", old, ex=86400*365)
        current_hash = getattr(user, "password_hash", None)
        if current_hash:
            await client.set(f"sfp:pw_history:{user_id}:0", current_hash, ex=86400*365)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Password history check failed (Redis unavailable): %s", exc)

    user.password_hash = await run_in_threadpool(get_password_hash, body.new_password)
    # Clear the forced password change flag so the user is not prompted again
    if hasattr(user, "must_change_password"):
        user.must_change_password = False
    user.updated_at = datetime.now(timezone.utc)
    db.commit()

    # SECURITY: Invalidate all sessions after forced password change
    await blacklist_all_user_tokens(str(user_id))

    logger.info("User '%s' reset their forced password", current_user.get("email"))
    return {"message": "Password changed successfully"}


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    first_name: str = Field(default="", max_length=255)
    last_name: str = Field(default="", max_length=255)
    role: str = "PARENT"
    tenant_slug: Optional[str] = None

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        """Only allow safe, non-privileged roles for public registration."""
        ALLOWED_PUBLIC_ROLES = {"PARENT", "STUDENT", "ALUMNI"}
        if v not in ALLOWED_PUBLIC_ROLES:
            raise ValueError(
                f"Rôle non autorisé pour l'inscription publique. Rôles acceptés : {', '.join(sorted(ALLOWED_PUBLIC_ROLES))}"
            )
        return v


@router.post("/register/", status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def register(
    request: Request,
    body: RegisterRequest,
    db: Session = Depends(get_db),
):
    """Public registration endpoint — create a new user account."""
    import uuid
    from app.core.security import get_password_hash
    from app.models.tenant import Tenant

    # 1. Validate password strength
    validate_password_strength(body.password)

    # SECURITY FIX (institutional-readiness audit, 2026-09): this compared
    # User.email == body.email with no case normalization, while
    # /auth/forgot-password/, imports.py and users.py's invite/convert
    # endpoints all normalize with func.lower(User.email). "Foo@Bar.com"
    # and "foo@bar.com" could both self-register as two distinct,
    # unrelated accounts for the same real mailbox, one of which
    # forgot-password's lower-cased lookup could never reach.
    body.email = body.email.strip().lower()

    # 2. Check if email already exists
    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # /auth/register/ is pre-authentication (no tenant context), and
    # `users.email` is globally unique across every tenant - see
    # find_user_across_all_tenants()'s docstring (same reasoning as the
    # /auth/login/ fix above).
    existing = find_user_in_owner_tenant(
        db, lambda _db: _db.query(User).filter(func.lower(User.email) == body.email).first(),
        by="email_ci", value=body.email,
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un utilisateur avec cet email existe déjà.",
        )

    # 2b. Role is already validated by Pydantic field_validator on RegisterRequest
    safe_role = body.role

    # 3. Resolve tenant if tenant_slug is provided
    tenant_id = None
    if body.tenant_slug:
        tenant = db.query(Tenant).filter(Tenant.slug == body.tenant_slug).first()
        if not tenant:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Tenant '{body.tenant_slug}' not found.",
            )
        if not tenant.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Tenant '{body.tenant_slug}' is not active. Registration is disabled for this tenant.",
            )
        tenant_id = tenant.id

    # 4. Create user with hashed password
    new_id = str(uuid.uuid4())
    password_hash = await run_in_threadpool(get_password_hash, body.password)

    new_user = User(
        id=new_id,
        email=body.email,
        username=body.email,
        first_name=body.first_name,
        last_name=body.last_name,
        password_hash=password_hash,
        tenant_id=tenant_id,
        is_active=True,
    )
    db.add(new_user)
    db.flush()  # flush to get the id before creating role

    # 5. Assign validated role (safe — never from raw user input)
    user_role = UserRole(
        user_id=new_user.id,
        tenant_id=tenant_id,
        role=safe_role,
    )
    db.add(user_role)
    db.commit()

    logger.info("New user registered: %s (role=%s)", body.email, safe_role)

    return {
        "id": new_id,
        "email": body.email,
        "first_name": body.first_name,
        "last_name": body.last_name,
        "role": safe_role,
        "tenant_id": str(tenant_id) if tenant_id else None,
    }


# ─── Self-service school registration ────────────────────────────────────────

class RegisterSchoolRequest(BaseModel):
    # School info
    school_name: str = Field(..., min_length=2, max_length=255)
    school_type: str = Field(..., description="Profil d'établissement du catalogue pédagogique")
    country: str = Field(default="GN", max_length=2)
    # Admin account
    first_name: str = Field(..., min_length=1, max_length=255)
    last_name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    password: str
    # Optional
    phone: Optional[str] = None
    slug: Optional[str] = None   # auto-generated if omitted

    @field_validator("school_type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        from app.core.education_catalog import validate_institution_type
        return validate_institution_type(v)


def _slugify(text: str) -> str:
    """Convert school name to a URL-safe slug."""
    import re
    import unicodedata
    # Normalize accented characters
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text.lower())
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    return text[:50] or "school"


def _send_welcome_email_background(
    *, to_email: str, first_name: str, school_name: str, slug: str
) -> None:
    """Send the school welcome email outside the request path."""
    from app.services.notifications import EmailSender

    try:
        sender = EmailSender(
            resend_api_key=settings.RESEND_API_KEY,
            smtp_host=settings.SMTP_HOST,
            smtp_port=settings.SMTP_PORT,
            smtp_user=settings.SMTP_USER,
            smtp_pass=settings.SMTP_PASS,
            from_email=settings.FROM_EMAIL,
            from_name=settings.FROM_NAME,
        )
        dashboard_url = f"{settings.FRONTEND_URL}/{slug}/admin/onboarding"
        html = f"""
        <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:32px">
          <h2 style="color:#1a56db">🎉 Bienvenue sur Academy Guinéenne !</h2>
          <p>Bonjour <strong>{first_name}</strong>,</p>
          <p>Votre établissement <strong>{school_name}</strong> a bien été créé.</p>
          <p>Vous bénéficiez de <strong>30 jours d'essai gratuit Pro</strong> pour découvrir toutes les fonctionnalités.</p>
          <div style="margin:24px 0">
            <a href="{dashboard_url}" style="background:#1a56db;color:#fff;padding:14px 28px;
               text-decoration:none;border-radius:8px;font-weight:bold;display:inline-block">
              Configurer mon établissement →
            </a>
          </div>
          <p style="color:#6b7280;font-size:13px">Votre URL de connexion : <strong>{settings.FRONTEND_URL}/{slug}/admin</strong></p>
          <hr style="border:none;border-top:1px solid #e5e7eb;margin:24px 0">
          <p style="color:#9ca3af;font-size:12px">Academy Guinéenne — L'ERP scolaire pour l'Afrique francophone</p>
        </div>"""
        sent = sender.send(to=to_email, subject=f"🎉 Bienvenue sur Academy Guinéenne — {school_name}", html=html)
        if sent is not True:
            # Never claim success when the provider didn't confirm it — this
            # is the fire-and-forget fallback path (Redis unreachable), so
            # there's no job row to mark FAILED, only a log line to act on.
            logger.warning("Welcome email not confirmed sent for %s", to_email)
        else:
            logger.info("Welcome email sent for %s", to_email)
    except Exception as exc:
        logger.warning("Welcome email failed: %s", exc)


@router.post("/register-school/", status_code=status.HTTP_201_CREATED)
@limiter.limit("3/minute")
async def register_school(
    request: Request,
    body: RegisterSchoolRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Self-service school registration.

    Creates a new tenant + TENANT_ADMIN user in one atomic operation.
    Starts a 30-day trial (Standard limits) automatically.
    Returns a JWT so the user is immediately logged in.
    """
    import uuid as _uuid
    from datetime import timedelta
    from app.core.security import get_password_hash, create_access_token
    from app.models.tenant import Tenant

    # SECURITY FIX (institutional-readiness audit, 2026-09): same
    # case-sensitivity gap as /auth/register/ above.
    body.email = body.email.strip().lower()

    # 1. Check email uniqueness
    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # same cross-tenant search as /auth/register/ above - this endpoint
    # creates a brand-new tenant, so there is no tenant context to check
    # this email against even conceptually; it must search every EXISTING
    # tenant for a conflict.
    existing_user = find_user_in_owner_tenant(
        db, lambda _db: _db.query(User).filter(func.lower(User.email) == body.email).first(),
        by="email_ci", value=body.email,
    )
    if existing_user:
        raise HTTPException(status_code=409, detail="Un compte avec cet email existe déjà.")

    # 2. Validate password
    validate_password_strength(body.password)

    # 3. Build slug (auto or provided)
    base_slug = _slugify(body.slug or body.school_name)
    slug = base_slug
    suffix = 1
    while db.query(Tenant).filter(Tenant.slug == slug).first():
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    # 4. Create tenant
    tenant = Tenant(
        id=str(_uuid.uuid4()),
        name=body.school_name,
        slug=slug,
        type=body.school_type,
        country=body.country.upper(),
        email=body.email,
        phone=body.phone or "",
        is_active=True,
        billing_email=body.email,
        settings={
            "onboarding_step": 1,
            "onboarding_completed": False,
            "currency": "GNF",
            "timezone": "Africa/Conakry",
            "locale": "fr-GN",
        },
    )
    start_trial(tenant)  # 30 jours, limites Standard (pas d'offre gratuite)
    db.add(tenant)
    db.flush()

    # 5. Create TENANT_ADMIN user — under the new tenant's own RLS context:
    # /auth/* is middleware-exempt (no context), and the restricted runtime
    # role (NOBYPASSRLS) rejects tenant-scoped inserts made without one
    # (incident 2026-10-07: public self-registration failed).
    switch_tenant_context(db, str(tenant.id))
    user_id = str(_uuid.uuid4())
    new_user = User(
        id=user_id,
        email=body.email,
        username=body.email,
        first_name=body.first_name,
        last_name=body.last_name,
        password_hash=await run_in_threadpool(get_password_hash, body.password),
        tenant_id=tenant.id,
        is_active=True,
    )
    db.add(new_user)
    db.flush()
    from app.services.education_modules import initialize_new_tenant
    initialize_new_tenant(db, tenant, user_id)


    user_role = UserRole(
        user_id=user_id,
        tenant_id=tenant.id,
        role="TENANT_ADMIN",
    )
    db.add(user_role)
    db.commit()

    logger.info("New school registered: slug=%s, admin=%s", slug, body.email)

    # 6. Send welcome email outside the request path — via the persistent
    # Arq/Redis queue (app/workers/tasks.py:send_welcome_email) so a
    # restart or a second API replica doesn't lose it. Falls back to the
    # old in-process BackgroundTasks path (fire-and-forget, lost on
    # restart) only if enqueueing itself fails, e.g. Redis unreachable —
    # registration must never fail because of this (national audit Phase 5).
    from app.core.jobs import enqueue_job

    job_id = await enqueue_job(
        "send_welcome_email",
        tenant_id=str(tenant.id),
        to_email=body.email,
        first_name=body.first_name,
        school_name=body.school_name,
        slug=slug,
    )
    if job_id is None:
        background_tasks.add_task(
            _send_welcome_email_background,
            to_email=body.email,
            first_name=body.first_name,
            school_name=body.school_name,
            slug=slug,
        )

    # 7. Issue JWT so the user is immediately logged in
    token_data = {
        "sub": user_id,
        "email": body.email,
        "roles": ["TENANT_ADMIN"],
        "tenant_id": str(tenant.id),
        "tenant_slug": slug,
        "auth_time": int(datetime.now(timezone.utc).timestamp()),
    }
    access_token = create_access_token(data=token_data)

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "tenant_slug": slug,
        "tenant_id": str(tenant.id),
        "onboarding_url": f"/{slug}/admin/onboarding",
        "message": f"Établissement '{body.school_name}' créé avec succès. Essai Pro de 30 jours activé.",
    }


class BootstrapRequest(BaseModel):
    bootstrap_key: str
    new_password: Optional[str] = None


@router.post("/bootstrap/")
@limiter.limit("5/minute")
def bootstrap_admin(
    request: Request,
    body: BootstrapRequest,
    db: Session = Depends(get_db),
):
    """Create or reset the super admin account.

    Requires BOOTSTRAP_SECRET. Optionally accepts a new_password parameter
    to override ADMIN_DEFAULT_PASSWORD from env.

    SECURITY: Auto-désactivé si un SUPER_ADMIN existe déjà — empêche
    toute création non autorisée de compte platform admin.
    """
    import hmac

    # SECURITY: Vérification du secret en premier (timing-safe)
    if not body.bootstrap_key or not settings.BOOTSTRAP_SECRET or \
            not hmac.compare_digest(body.bootstrap_key, settings.BOOTSTRAP_SECRET):
        raise HTTPException(status_code=403, detail="Access denied")

    # SECURITY: Refuser si un SUPER_ADMIN existe déjà (bootstrap usage unique)
    # Roles live in user_roles (users has no role column).
    existing_superadmin = db.execute(
        text(
            "SELECT u.id FROM users u "
            "JOIN user_roles ur ON ur.user_id = u.id "
            "WHERE ur.role = 'SUPER_ADMIN' LIMIT 1"
        )
    ).first()
    if existing_superadmin:
        logger.warning(
            "Bootstrap attempt rejected: a SUPER_ADMIN already exists. "
            "Use the admin panel or direct DB access to manage admin accounts."
        )
        raise HTTPException(
            status_code=403,
            detail="Bootstrap disabled: platform admin already exists. "
                   "Contact your system administrator to manage admin accounts.",
        )

    import sqlalchemy
    import uuid as _uuid
    from app.core.security import get_password_hash

    admin_email = (settings.ADMIN_DEFAULT_EMAIL or "admin@schoolflow.local").strip().lower()
    # new_password param takes priority over env var
    admin_password = body.new_password or settings.ADMIN_DEFAULT_PASSWORD
    steps = []

    # SECURITY: Refuse to create admin with weak password
    if not admin_password or len(admin_password) < 8:
        logger.warning("Bootstrap rejected: admin password is empty or too short (min 8 chars)")
        raise HTTPException(
            status_code=400,
            detail="Password must be at least 8 characters. Provide new_password or set ADMIN_DEFAULT_PASSWORD.",
        )

    # SECURITY: Validate full password strength
    validate_password_strength(admin_password)

    try:
        # Le schéma (users.is_superuser, user_roles.tenant_id nullable) est
        # garanti par les migrations Alembic : le runtime ne fait plus de DDL
        # (rôle applicatif sans privilège DDL, cf. docs/AZURE_ONE_SHOT_MIGRATIONS.md).

        # Check if admin exists using raw SQL
        admin_row = db.execute(
            sqlalchemy.text("SELECT id FROM users WHERE email = :email"),
            {"email": admin_email}
        ).first()

        hashed_pw = get_password_hash(admin_password)

        if admin_row:
            # Admin exists — update password and ensure active
            admin_id = str(admin_row[0])
            db.execute(
                sqlalchemy.text(
                    "UPDATE users SET password_hash = :pw, is_active = TRUE, "
                    "is_superuser = TRUE WHERE email = :email"
                ),
                {"pw": hashed_pw, "email": admin_email}
            )
            db.commit()
            steps.append(f"updated password for existing admin {admin_email}")

            # Ensure SUPER_ADMIN role exists (ORM: UUID formats stay consistent)
            role_row = (
                db.query(UserRole)
                .filter(UserRole.user_id == admin_id, UserRole.role == "SUPER_ADMIN")
                .first()
            )
            if not role_row:
                db.add(UserRole(user_id=admin_id, tenant_id=None, role="SUPER_ADMIN"))
                db.commit()
                steps.append("added SUPER_ADMIN role")
        else:
            # Admin does NOT exist — create via ORM (robust to schema evolution:
            # a raw INSERT breaks whenever a NOT NULL column is added, e.g.
            # must_change_password).
            admin_id = str(_uuid.uuid4())
            new_admin = User(
                id=admin_id,
                email=admin_email,
                username="admin",
                password_hash=hashed_pw,
                first_name="Super",
                last_name="Admin",
                is_active=True,
                is_superuser=True,
                tenant_id=None,
            )
            db.add(new_admin)
            db.commit()
            steps.append(f"created admin {admin_email} with id {admin_id}")

            # Create SUPER_ADMIN role (ORM: UUID formats stay consistent)
            db.add(UserRole(user_id=admin_id, tenant_id=None, role="SUPER_ADMIN"))
            db.commit()
            steps.append("created SUPER_ADMIN role")

        # Verify the result
        verify = db.execute(
            sqlalchemy.text("SELECT id, email, username, is_active, is_superuser FROM users WHERE email = :email"),
            {"email": admin_email}
        ).first()

        return {
            "status": "ok",
            "message": f"Bootstrap complete for {admin_email}",
            "credentials": {"email": admin_email},
            "steps": steps,
            "user_in_db": {
                "id": str(verify[0]) if verify else None,
                "email": verify[1] if verify else None,
                "username": verify[2] if verify else None,
                "is_active": verify[3] if verify else None,
                "is_superuser": verify[4] if verify else None,
            } if verify else None,
        }

    except Exception as e:
        try:
            db.rollback()
        except Exception:
            pass
        # SECURITY: Log internal error details server-side only
        logger.error("Bootstrap failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred during bootstrap. Check server logs for details.",
        )


@router.get("/diag/")
def diagnostics(
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("*")),  # SUPER_ADMIN only
):
    """Diagnostic endpoint — returns aggregate counts only (no user PII)."""
    import sqlalchemy

    tables = db.execute(
        sqlalchemy.text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
    ).fetchall() if not settings.is_sqlite else db.execute(
        sqlalchemy.text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    ).fetchall()

    # SECURITY: Return only aggregate counts, never individual user PII
    total_users = db.query(User).count()
    active_users = db.query(User).filter(getattr(User, 'is_active', True) == True).count() if hasattr(User, 'is_active') else total_users
    total_roles = db.query(UserRole).count()
    tenants_count = db.query(db.query(User.tenant_id).distinct().subquery()).count() if hasattr(User, 'tenant_id') else 0

    return {
        "tables": [t[0] for t in tables],
        "stats": {
            "total_users": total_users,
            "active_users": active_users,
            "total_role_assignments": total_roles,
            "tenants_with_users": tenants_count,
        },
    }


# ─── Login Diagnostics (protected by BOOTSTRAP_SECRET) ─────────────────────
# Diagnostic opérateur des problèmes de connexion. SÉCURITÉ (2026-10) :
# - secret uniquement via l'en-tête X-Bootstrap-Secret (jamais en query string :
#   les URL finissent dans les journaux d'accès, proxys et historiques) ;
# - comparaison en temps constant (hmac.compare_digest) ;
# - réponse limitée à des statuts : aucune URL/identifiant de base, aucun texte
#   d'exception (peut contenir hôte/utilisateur), aucun email/identifiant
#   d'administrateur, aucune longueur de secret.

BOOTSTRAP_SECRET_HEADER = "X-Bootstrap-Secret"


def _bootstrap_secret_matches(provided: Optional[str]) -> bool:
    """Comparaison en temps constant avec BOOTSTRAP_SECRET ; False si l'un est vide."""
    import hmac

    expected = settings.BOOTSTRAP_SECRET or ""
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


@router.get("/login-diagnostics/")
@limiter.limit("5/minute")
async def login_diagnostics(
    request: Request,
    db: Session = Depends(get_db),
):
    """Diagnostic protégé des problèmes de connexion (base, tables, admin, Redis).

    Exige l'en-tête ``X-Bootstrap-Secret``. Ne renvoie que des statuts.
    """
    import sqlalchemy

    if not _bootstrap_secret_matches(request.headers.get(BOOTSTRAP_SECRET_HEADER)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    result = {"status": "ok", "components": {}, "errors": []}

    def _fail(component: str, exc: Exception) -> None:
        # Type d'erreur seulement : le message peut contenir hôte, utilisateur
        # ou fragment de requête. Le détail complet part dans les journaux serveur.
        logger.warning("login-diagnostics: %s en erreur", component, exc_info=exc)
        result["components"][component] = {"status": "error", "error_type": type(exc).__name__}
        result["errors"].append(component)
        result["status"] = "error"

    # 1. Connectivité base
    try:
        db.execute(sqlalchemy.text("SELECT 1"))
        result["components"]["database"] = {
            "status": "ok",
            "driver": "sqlite" if settings.is_sqlite else "postgresql",
        }
    except Exception as exc:
        _fail("database", exc)
        return result

    # 2. Tables critiques
    for table in ("users", "user_roles"):
        try:
            if settings.is_sqlite:
                found = db.execute(sqlalchemy.text(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=:t"), {"t": table}).first()
            else:
                found = db.execute(sqlalchemy.text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename=:t"), {"t": table}).first()
            result["components"][f"table_{table}"] = {"status": "ok" if found else "missing"}
        except Exception as exc:
            _fail(f"table_{table}", exc)

    # 3. Compte administrateur par défaut (présence et état seulement)
    admin_email = (settings.ADMIN_DEFAULT_EMAIL or "admin@schoolflow.local").strip().lower()
    try:
        admin = find_user_in_owner_tenant(
            db, lambda s: s.query(User).filter(User.email == admin_email).first(),
            by="login", value=admin_email,
        )
        if admin is None:
            result["components"]["admin_user"] = {"status": "not_found"}
            result["errors"].append("admin_user")
        else:
            password_check = "skipped"
            if settings.ADMIN_DEFAULT_PASSWORD and admin.password_hash:
                password_check = "ok" if await run_in_threadpool(verify_password, settings.ADMIN_DEFAULT_PASSWORD, admin.password_hash) else "mismatch"
            result["components"]["admin_user"] = {
                "status": "exists",
                "is_active": bool(admin.is_active),
                "has_password_hash": bool(admin.password_hash),
                "default_password_check": password_check,
            }
    except Exception as exc:
        _fail("admin_user", exc)

    # 4. Configuration (présence seulement, jamais de valeur ni de longueur)
    result["components"]["config"] = {
        "ADMIN_DEFAULT_EMAIL": "SET" if settings.ADMIN_DEFAULT_EMAIL else "NOT SET",
        "ADMIN_DEFAULT_PASSWORD": "SET" if settings.ADMIN_DEFAULT_PASSWORD else "NOT SET",
        "SECRET_KEY": "SET" if settings.SECRET_KEY and len(settings.SECRET_KEY) >= 32 else "INVALID",
        "BOOTSTRAP_SECRET": "SET",
        "DEBUG": settings.DEBUG,
        "DATABASE_URL": "SET" if settings.DATABASE_URL else "NOT SET",
    }

    # 5. Redis — via le wrapper préfixé uniquement (préfixe sfp: automatique,
    # expire= et non ex=).
    try:
        from app.core.cache import redis_client
        await redis_client.set("_diag_ping", "1", expire=10)
        pong = await redis_client.get("_diag_ping")
        await redis_client.delete("_diag_ping")
        pong_value = pong.decode() if isinstance(pong, bytes) else pong
        if pong_value != "1":
            raise RuntimeError("Redis ping mismatch")
        result["components"]["redis"] = {"status": "ok"}
    except Exception as exc:
        logger.warning("login-diagnostics: redis en erreur", exc_info=exc)
        result["components"]["redis"] = {
            "status": "error",
            "error_type": type(exc).__name__,
            "hint": "Redis is optional. Login will work without it (rate limiting disabled).",
        }

    return result


# ─── Forgot / Reset Password ─────────────────────────────────────────────────

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


async def _deliver_reset_link_background(
    *, user_id: str, email: str, user_name: str
) -> None:
    """Deliver the reset link outside the request path.

    SMTP/Resend latency must not delay the anti-enumeration 200 response:
    a slow send would make "email exists" measurably slower than "no user".
    """
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        deliver_password_setup_link,
    )

    try:
        await deliver_password_setup_link(
            user_id=user_id,
            email=email,
            user_name=user_name,
            purpose="reset",
            expires_in=900,
        )
        logger.info("Password reset requested for user %s", user_id)
    except PasswordSetupDeliveryError as exc:
        logger.error("Password reset link delivery failed for user %s: %s", user_id, exc)


@router.post("/forgot-password/", status_code=status.HTTP_200_OK)
@limiter.limit("3/minute")
async def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Request a password reset email.

    Always returns 200 regardless of whether the email exists to prevent
    user enumeration attacks.
    """
    # Lookup user — no error on miss (anti-enumeration)
    user = db.execute(
        text("""
            SELECT id, first_name, last_name, email
            FROM users
            WHERE lower(email) = :email AND is_active = true
            LIMIT 1
        """),
        {"email": str(body.email).strip().lower()},
    ).mappings().first()

    if user:
        user_name = f"{user['first_name'] or ''} {user['last_name'] or ''}".strip() or user["email"]
        # Persistent Arq/Redis queue (national audit Phase 5) — a reset
        # email is security-sensitive to lose silently, since this endpoint
        # always returns 200 (anti-enumeration) with no way for the caller
        # to know delivery failed. Falls back to the old in-process
        # BackgroundTasks path only if enqueueing itself fails, e.g. Redis
        # unreachable — same pattern as send_welcome_email in this file.
        from app.core.jobs import enqueue_job

        job_id = await enqueue_job(
            "send_password_reset_email",
            user_id=str(user["id"]),
            email=user["email"],
            user_name=user_name,
        )
        if job_id is None:
            background_tasks.add_task(
                _deliver_reset_link_background,
                user_id=str(user["id"]),
                email=user["email"],
                user_name=user_name,
            )

    # Always return the same message to prevent email enumeration
    return {"message": "Si cette adresse email existe, un lien de réinitialisation a été envoyé."}


@router.post("/reset-password/", status_code=status.HTTP_200_OK)
@limiter.limit("5/minute")
async def reset_password(
    request: Request,
    body: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    """Consume a password reset token and set a new password."""
    from app.core.security import get_password_hash
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        consume_password_setup_token,
        get_password_setup_user_id,
    )

    try:
        from app.core.cache import redis_client
        client = await redis_client.client
        user_id = await get_password_setup_user_id(body.token)
    except PasswordSetupDeliveryError:
        raise HTTPException(status_code=503, detail="Service temporairement indisponible. Réessayez dans quelques instants.")

    if not user_id:
        raise HTTPException(
            status_code=400,
            detail="Ce lien de réinitialisation est invalide ou a expiré. Veuillez faire une nouvelle demande."
        )

    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # this user_id comes from a Redis-stored password-setup token with no
    # tenant hint at all (same shape as the mfa_pending token) - see
    # find_user_across_all_tenants()'s docstring. The context must then be
    # repositioned to this user's own tenant before the UPDATE further
    # down: `users`' RLS WITH CHECK applies to UPDATE too, so committing
    # user.password_hash under the "no tenant" context this search leaves
    # behind would silently affect zero rows for a tenant-scoped user.
    user = find_user_in_owner_tenant(
        db, lambda _db: _db.query(User).filter(User.id == user_id).first(), by="user_id", value=user_id,
    )
    if not user or not user.is_active:
        raise HTTPException(status_code=404, detail="Compte introuvable.")
    if not settings.is_sqlite and user.tenant_id:
        switch_tenant_context(db, str(user.tenant_id))

    # Validate password strength (reuse existing function)
    validate_password_strength(body.new_password)

    # Check password history (last 5 passwords) — reuse existing logic
    try:
        for i in range(5):
            hist_key = f"sfp:pw_history:{user_id}:{i}"
            old_hash = await client.get(hist_key)
            if old_hash and await run_in_threadpool(verify_password, body.new_password, old_hash):
                raise HTTPException(
                    status_code=422,
                    detail="Ce mot de passe a été utilisé récemment. Veuillez en choisir un différent."
                )
        # Rotate history
        for i in range(4, 0, -1):
            old = await client.get(f"sfp:pw_history:{user_id}:{i-1}")
            if old:
                await client.set(f"sfp:pw_history:{user_id}:{i}", old, ex=86400 * 365)
        current_hash = getattr(user, "password_hash", None)
        if current_hash:
            await client.set(f"sfp:pw_history:{user_id}:0", current_hash, ex=86400 * 365)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Password history check failed (Redis unavailable): %s", exc)

    try:
        consumed_user_id = await consume_password_setup_token(body.token)
    except PasswordSetupDeliveryError:
        raise HTTPException(status_code=503, detail="Service temporairement indisponible. Réessayez dans quelques instants.")
    if not consumed_user_id or str(consumed_user_id) != str(user_id):
        raise HTTPException(
            status_code=400,
            detail="Ce lien de réinitialisation a déjà été utilisé ou a expiré.",
        )

    # Update password
    user.password_hash = await run_in_threadpool(get_password_hash, body.new_password)
    user.must_change_password = False
    user.updated_at = datetime.now(timezone.utc)
    db.commit()

    # Invalidate all existing sessions for this user
    await blacklist_all_user_tokens(str(user_id))

    logger.info("Password reset completed for user %s", user_id)
    return {"message": "Mot de passe réinitialisé avec succès. Vous pouvez maintenant vous connecter."}


@router.get("/validate-reset-token/", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def validate_reset_token(
    request: Request,
    token: str = Query(..., description="Reset token from the password reset email"),
):
    """Check if a password reset token is still valid (without consuming it).

    Used by the frontend to decide whether to show the reset form or an error message.
    """
    from app.services.account_provisioning import PasswordSetupDeliveryError, get_password_setup_user_id

    try:
        return {"valid": bool(await get_password_setup_user_id(token))}
    except PasswordSetupDeliveryError:
        raise HTTPException(status_code=503, detail="Service temporairement indisponible.")


# NOTE: /auth/me/ is deprecated — use /users/me/ instead.
# Kept for backward compatibility with older frontend versions.
@router.get("/me/", response_model=UserInfo, deprecated=True)
async def get_current_user_info(current_user: dict = Depends(get_current_user)):
    """Legacy endpoint — prefer GET /users/me/ which returns richer profile data."""
    return UserInfo(
        id=current_user.get("id", ""),
        email=current_user.get("email", ""),
        username=current_user.get("username", ""),
        roles=current_user.get("roles", []),
        tenant_id=current_user.get("tenant_id"),
    )
