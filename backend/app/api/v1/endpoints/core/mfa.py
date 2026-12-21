"""MFA / Backup Codes endpoints"""
import secrets
import hashlib
import hmac
import uuid
import logging
from datetime import datetime, timezone
import jwt
import pyotp
from jwt.exceptions import InvalidTokenError as JWTError
from fastapi import APIRouter, Depends, HTTPException, status, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import text
from slowapi import Limiter
from app.core.client_ip import get_client_ip

from app.core.config import settings
from app.core.database import find_user_in_owner_tenant, get_db, reset_tenant_context, switch_tenant_context
from app.core.security import get_current_user, verify_password
from app.models.user import User
from app.models.user_role import UserRole
from app.services.notifications import EmailSender, Templates

logger = logging.getLogger(__name__)
router = APIRouter()
limiter = Limiter(key_func=get_client_ip)

TOTP_ISSUER = "Academy Guinéenne"
EMAIL_OTP_TTL_MINUTES = 15

NUM_CODES = 10
CODE_LENGTH = 8  # characters per segment (format: XXXX-XXXX)


class VerifyCodeRequest(BaseModel):
    code: str


class DisableMfaRequest(BaseModel):
    current_password: str


def _require_current_password(db: Session, user_id: str, current_password: str) -> None:
    # SECURITY FIX (institutional-readiness audit, 2026-09, 7th sweep):
    # disable_totp/toggle_mfa(enabled=False) required nothing but a valid
    # access token — no password, current TOTP code, or backup code — to
    # permanently strip MFA from an account. Anyone who obtains a live
    # bearer token by any means (XSS, a leaked/logged token, an
    # unattended device) could disable MFA in a single request with no
    # step-up check at all, mirroring the current_password re-check
    # already required by POST /auth/change-password/.
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not verify_password(current_password, getattr(user, "password_hash", None)):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")


def _use_own_tenant_context(db: Session, user_id: str) -> User:
    """Load the caller's own row and position the session's RLS context on
    the caller's OWN tenant (or "no tenant" for a platform account).

    MFA data belongs to the account, not to the tenant being viewed: a
    SUPER_ADMIN browsing /<slug>/admin/ sends that tenant's X-Tenant-ID, so
    get_db() runs under it — and under the restricted role
    (NOSUPERUSER NOBYPASSRLS) the SUPER_ADMIN's own `users` row (tenant_id
    NULL) is then invisible: `UPDATE users SET mfa_enabled` touched 0 rows
    while the endpoint answered "TOTP activé avec succès". Every MFA
    self-service endpoint calls this first.
    """
    user = find_user_in_owner_tenant(
        db, lambda _db: _db.query(User).filter(User.id == user_id).first(), by="user_id", value=user_id,
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if not settings.is_sqlite:
        if user.tenant_id:
            switch_tenant_context(db, str(user.tenant_id))
        else:
            reset_tenant_context(db)
    return user


def _set_mfa_enabled(db: Session, user_id: str, enabled: bool) -> None:
    """UPDATE users.mfa_enabled, failing loudly if the row was not reached
    (an RLS context mismatch must never pass for a success)."""
    result = db.execute(
        text("UPDATE users SET mfa_enabled = :enabled WHERE id = :user_id"),
        {"enabled": enabled, "user_id": user_id},
    )
    if result.rowcount != 1:
        raise RuntimeError(f"users.mfa_enabled update matched {result.rowcount} row(s) for user {user_id}")


def _email_sender() -> EmailSender:
    return EmailSender(
        resend_api_key=settings.RESEND_API_KEY,
        smtp_host=settings.SMTP_HOST,
        smtp_port=settings.SMTP_PORT,
        smtp_user=settings.SMTP_USER,
        smtp_pass=settings.SMTP_PASS,
        from_email=settings.FROM_EMAIL,
        from_name=settings.FROM_NAME,
    )


def _generate_raw_code() -> str:
    """Generate a random backup code in XXXX-XXXX format."""
    raw = secrets.token_hex(4).upper()  # 8 hex chars
    return f"{raw[:4]}-{raw[4:]}"


def _hash_code(code: str) -> str:
    """SHA-256 hash of the normalized (uppercase, no dash) code."""
    normalized = code.upper().replace("-", "").strip()
    return hashlib.sha256(normalized.encode()).hexdigest()


# ARCHITECTURE (Azure one-shot migrations, P0 — docs/AZURE_ONE_SHOT_MIGRATIONS.md):
# mfa_backup_codes/email_otps/mfa_totp_secrets/users.mfa_enabled used to be
# lazily CREATE TABLE IF NOT EXISTS'd here on first use via a now-removed
# _ensure_mfa_tables(db) call at the top of every route below. That is DDL,
# and schoolflow_app (the role the API connects as) has no DDL privileges at
# all. All four are now adopted into Alembic migration
# 20260930_0001_adopt_operational_tables_into_alembic.py (mfa_backup_codes/
# email_otps/mfa_enabled were already covered by
# 20260406_add_mfa_and_perf_indexes.py) — this file must never create tables
# at request time again.


# ─── Routes ──────────────────────────────────────────────────────────────────

@router.post("/backup-codes/generate/")
def generate_backup_codes(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Generate 10 new backup recovery codes for the current user.
    Invalidates all existing codes first.
    Returns the plain-text codes (only shown once).
    """
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    # The codes belong to the account: stored under its OWN tenant (NULL for
    # a platform account), never under a tenant a SUPER_ADMIN is viewing.
    user = _use_own_tenant_context(db, user_id)
    tenant_id = str(user.tenant_id) if user.tenant_id else None

    try:
        # Invalidate existing codes
        db.execute(
            text("DELETE FROM mfa_backup_codes WHERE user_id = :user_id"),
            {"user_id": user_id}
        )

        plain_codes = []
        for _ in range(NUM_CODES):
            code = _generate_raw_code()
            code_hash = _hash_code(code)
            db.execute(
                text("""
                    INSERT INTO mfa_backup_codes (id, user_id, tenant_id, code_hash, used, created_at)
                    VALUES (:id, :user_id, :tenant_id, :code_hash, FALSE, :created_at)
                """),
                {
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "tenant_id": tenant_id,
                    "code_hash": code_hash,
                    "created_at": datetime.now(timezone.utc)
                }
            )
            plain_codes.append(code)

        db.commit()
        return {"codes": plain_codes}
    except Exception as e:
        db.rollback()
        logger.error("Failed to generate backup codes: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/backup-codes/verify/")
@limiter.limit("10/minute")  # SECURITY: Rate limit to prevent brute-force
def verify_backup_code(
    request: Request,
    body: VerifyCodeRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Verify a backup recovery code. Marks the code as used if valid."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    _use_own_tenant_context(db, user_id)

    try:
        code_hash = _hash_code(body.code)

        row = db.execute(
            text("""
                SELECT id, used FROM mfa_backup_codes
                WHERE user_id = :user_id AND code_hash = :code_hash
                LIMIT 1
            """),
            {"user_id": user_id, "code_hash": code_hash}
        ).fetchone()

        if not row:
            return {"valid": False, "message": "Code invalide"}

        if row.used:
            return {"valid": False, "message": "Code déjà utilisé"}

        db.execute(
            text("UPDATE mfa_backup_codes SET used = TRUE, used_at = :used_at WHERE id = :id"),
            {"id": row.id, "used_at": datetime.now(timezone.utc)}
        )
        db.commit()
        return {"valid": True, "message": "Code vérifié avec succès"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to verify backup code: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/backup-codes/")
def list_backup_codes(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """List all backup codes for the current user (status only, no plain-text codes)."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    _use_own_tenant_context(db, user_id)

    try:
        rows = db.execute(
            text("""
                SELECT id, used, created_at, used_at
                FROM mfa_backup_codes
                WHERE user_id = :user_id
                ORDER BY created_at DESC
            """),
            {"user_id": user_id}
        ).fetchall()

        return [
            {
                "id": str(r.id),
                "used": r.used,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "used_at": r.used_at.isoformat() if r.used_at else None,
            }
            for r in rows
        ]
    except Exception as e:
        logger.error("Failed to list backup codes: %s", e)
        return []


@router.get("/backup-codes/count/")
def count_backup_codes(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Count remaining (unused) backup codes for the current user."""
    user_id = current_user.get("id")
    if not user_id:
        return {"count": 0}
    _use_own_tenant_context(db, user_id)

    try:
        row = db.execute(
            text("""
                SELECT COUNT(*) AS remaining
                FROM mfa_backup_codes
                WHERE user_id = :user_id AND used = FALSE
            """),
            {"user_id": user_id}
        ).fetchone()

        return {"count": int(row.remaining or 0)}
    except Exception as e:
        logger.error("Failed to count backup codes: %s", e)
        return {"count": 0}


# ─── Email OTP ────────────────────────────────────────────────────────────────

class OTPRequest(BaseModel):
    # Ignored: the code always goes to the account's own address (from the
    # database). Kept so existing clients that still send it are not rejected.
    email: str | None = None

class OTPVerifyRequest(BaseModel):
    code: str

@router.post("/otp/request/")
@limiter.limit("10/minute")
def request_otp(
    request: Request,
    body: OTPRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Generate an email OTP for the authenticated user and email it to the
    account's own address. Rate limited to 3 per hour.
    """
    # SECURITY FIX: Use cryptographically secure secrets module instead of random for OTP generation
    import string  # secrets is already imported at module level
    from datetime import timedelta

    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = _use_own_tenant_context(db, user_id)

    try:
        # Rate-limit check: max 3 OTPs in the past hour
        count_row = db.execute(
            text("""
                SELECT COUNT(*) AS cnt FROM email_otps
                WHERE user_id = :user_id AND created_at > NOW() - INTERVAL '1 hour'
            """),
            {"user_id": user_id}
        ).fetchone()
        used = int(count_row.cnt) if count_row else 0
        max_attempts = 3
        if used >= max_attempts:
            raise HTTPException(status_code=429, detail="Limite atteinte. Veuillez attendre 1 heure avant de demander un nouveau code.")

        # Generate 6-digit code using cryptographically secure secrets.choice
        code = "".join(secrets.choice(string.digits) for _ in range(6))
        code_hash = _hash_code(code)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=EMAIL_OTP_TTL_MINUTES)

        # Invalidate previous OTPs
        db.execute(
            text("UPDATE email_otps SET is_valid = false WHERE user_id = :user_id AND is_valid = true"),
            {"user_id": user_id}
        )

        # Store new OTP
        db.execute(
            text("""
                INSERT INTO email_otps (id, user_id, code_hash, expires_at, is_valid, created_at)
                VALUES (:id, :user_id, :code_hash, :expires_at, true, NOW())
            """),
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "code_hash": code_hash,
                "expires_at": expires_at
            }
        )

        # Sent BEFORE commit (this endpoint used to answer "success" without
        # ever sending anything): a code that never reached the inbox must
        # neither count against the hourly quota nor invalidate the previous
        # one, so a failed delivery rolls everything back.
        # Recipient = the account's own address, never the request body.
        if not (settings.RESEND_API_KEY or settings.SMTP_HOST):
            logger.error("Email OTP requested by user %s but no email provider is configured", user_id)
        message = Templates.email_otp(
            user_name=user.first_name or user.email,
            code=code,
            school_name=settings.FROM_NAME,
            expires_minutes=EMAIL_OTP_TTL_MINUTES,
        )
        if not _email_sender().send(user.email, message["subject"], message["html"], message["text"]):
            db.rollback()
            logger.error("Email OTP not delivered for user %s", user_id)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Impossible d'envoyer le code par email pour le moment. "
                "Réessayez plus tard ou utilisez votre application d'authentification.",
            )
        db.commit()
        return {"success": True, "remaining": max_attempts - used - 1}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to request OTP: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/otp/verify/")
@limiter.limit("10/minute")  # SECURITY: Rate limit to prevent OTP brute-force
def verify_otp(
    request: Request,
    body: OTPVerifyRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Verify an email OTP submitted by the user."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    _use_own_tenant_context(db, user_id)

    try:
        code_hash = _hash_code(body.code.strip())

        # Expiry compared by PostgreSQL itself: `expires_at` is a timestamp
        # WITHOUT time zone, so comparing the naive value it returns with an
        # aware datetime.now(timezone.utc) raised TypeError — swallowed below
        # into {"valid": False}: no email OTP could ever be verified.
        row = db.execute(
            text("""
                SELECT id, expires_at > NOW() AS unexpired FROM email_otps
                WHERE user_id = :user_id AND code_hash = :code_hash AND is_valid = true
                ORDER BY created_at DESC LIMIT 1
            """),
            {"user_id": user_id, "code_hash": code_hash}
        ).fetchone()

        if not row:
            return {"valid": False}

        if not row.unexpired:
            db.execute(text("UPDATE email_otps SET is_valid = false WHERE id = :id"), {"id": row.id})
            db.commit()
            return {"valid": False}

        db.execute(text("UPDATE email_otps SET is_valid = false WHERE id = :id"), {"id": row.id})
        db.commit()
        return {"valid": True}
    except Exception as e:
        db.rollback()
        logger.error("Failed to verify OTP: %s", e)
        return {"valid": False}


@router.get("/otp/remaining/")
def get_otp_remaining(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Get number of remaining OTP requests allowed in the current hour."""
    user_id = current_user.get("id")
    if not user_id:
        return {"remaining": 0}
    _use_own_tenant_context(db, user_id)

    try:
        count_row = db.execute(
            text("""
                SELECT COUNT(*) AS cnt FROM email_otps
                WHERE user_id = :user_id AND created_at > NOW() - INTERVAL '1 hour'
            """),
            {"user_id": user_id}
        ).fetchone()

        used = int(count_row.cnt) if count_row else 0
        return {"remaining": max(0, 3 - used)}
    except Exception:
        return {"remaining": 0}


# ─── TOTP (authenticator app) ──────────────────────────────────────────────
#
# SECURITY (national-readiness audit, 2026-09, P1-5): this is a genuine
# TOTP factor — the frontend's previous "2FA" enrollment screen
# (ProfileSettings.tsx) called the email-OTP endpoints above under a
# TOTP-branded UI (QR code, "scan with your authenticator app"), but those
# endpoints never returned a `totp.uri`/`totp.secret`, so the enrollment
# dialog crashed on `enrollmentData.totp.uri` for anyone who tried to turn
# 2FA on. These endpoints are what that UI actually needs.
#
# The secret is stored in plaintext (must be re-readable to verify future
# codes, unlike the hashed one-time backup codes/OTPs above) — this matches
# the codebase's existing convention of relying on DB access control/RLS
# rather than encryption-at-rest for stored secrets (see e.g. tenant
# payment-gateway credentials); there is no KMS/Fernet-style utility in this
# codebase yet to do better.

class TOTPVerifyRequest(BaseModel):
    code: str


@router.post("/totp/enroll/")
@limiter.limit("10/minute")
def enroll_totp(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Start TOTP enrollment: generate a new secret and provisioning URI.
    Not yet active — the user must prove possession via /totp/verify/
    before it replaces any existing verified factor."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    user = _use_own_tenant_context(db, user_id)

    try:
        secret = pyotp.random_base32()
        db.execute(
            text("""
                INSERT INTO mfa_totp_secrets (id, user_id, secret, verified, created_at)
                VALUES (:id, :user_id, :secret, FALSE, :created_at)
                ON CONFLICT (user_id) DO UPDATE
                    SET secret = EXCLUDED.secret, verified = FALSE, created_at = EXCLUDED.created_at
            """),
            {
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "secret": secret,
                "created_at": datetime.now(timezone.utc),
            },
        )
        db.commit()

        uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=TOTP_ISSUER)
        return {"secret": secret, "uri": uri}
    except Exception as e:
        db.rollback()
        logger.error("Failed to start TOTP enrollment: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/totp/verify/")
@limiter.limit("10/minute")  # SECURITY: rate limit to prevent brute-force
def verify_totp(
    request: Request,
    body: TOTPVerifyRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Confirm TOTP enrollment: verify a code against the pending secret,
    then mark it verified and enable MFA for the account."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    _use_own_tenant_context(db, user_id)

    try:
        row = db.execute(
            text("SELECT secret FROM mfa_totp_secrets WHERE user_id = :user_id"),
            {"user_id": user_id},
        ).fetchone()

        if not row:
            raise HTTPException(status_code=400, detail="Aucun enrôlement TOTP en cours. Démarrez l'enrôlement d'abord.")

        if not pyotp.TOTP(row.secret).verify(body.code.strip(), valid_window=1):
            return {"valid": False, "message": "Code invalide"}

        db.execute(
            text("UPDATE mfa_totp_secrets SET verified = TRUE WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
        _set_mfa_enabled(db, user_id, True)
        db.commit()
        return {"valid": True, "message": "TOTP activé avec succès"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to verify TOTP enrollment: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/totp/disable/")
def disable_totp(
    body: DisableMfaRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Remove the user's TOTP factor and disable MFA."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    _use_own_tenant_context(db, user_id)
    _require_current_password(db, user_id, body.current_password)

    try:
        db.execute(text("DELETE FROM mfa_totp_secrets WHERE user_id = :user_id"), {"user_id": user_id})
        _set_mfa_enabled(db, user_id, False)
        db.commit()
        return {"success": True, "enabled": False}
    except Exception as e:
        db.rollback()
        logger.error("Failed to disable TOTP: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/totp/status/")
def get_totp_status(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Whether the current user has a verified TOTP factor."""
    user_id = current_user.get("id")
    if not user_id:
        return {"enabled": False}
    _use_own_tenant_context(db, user_id)

    try:
        row = db.execute(
            text("SELECT verified FROM mfa_totp_secrets WHERE user_id = :user_id"),
            {"user_id": user_id},
        ).fetchone()
        return {"enabled": bool(row and row.verified)}
    except Exception as e:
        logger.error("Failed to get TOTP status: %s", e)
        return {"enabled": False}


# ─── Second-factor gate at login ────────────────────────────────────────────
#
# SECURITY (national-readiness audit, 2026-09, P1-5 follow-up): before this,
# `mfa_enabled=True` was checked only at login to REJECT accounts that never
# turned MFA on (see auth.py login()) — once it was true, the full access
# token was issued immediately, with no code of any kind ever verified
# server-side. The frontend's ProtectedRoute rendered a TwoFactorChallenge
# screen gating the SPA's own routes, but the JWT itself was already fully
# valid for the API — any direct caller holding that token (a stolen token,
# a replayed request, curl) bypassed "MFA" entirely, since the backend never
# checked a second factor. login() now issues a short-lived mfa_pending
# token instead of a real one when mfa_enabled=True; this endpoint is what
# exchanges that pending token plus a real code for the actual session.

class MFALoginVerifyRequest(BaseModel):
    mfa_token: str
    code: str


def _decode_mfa_pending_token(token: str) -> str:
    """Return the user_id encoded in a valid, unexpired mfa_pending token."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            audience="schoolflow-api",
            issuer="schoolflow-pro",
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="Session de vérification MFA invalide ou expirée. Reconnectez-vous.")

    if not payload.get("mfa_pending"):
        raise HTTPException(status_code=401, detail="Jeton invalide pour cette opération")

    sub = payload.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Jeton invalide")
    return sub


def _accepted_totp_step(secret: str, code: str) -> int | None:
    """Pas de temps (fenêtre de 30 s) auquel ``code`` correspond, avec la même
    tolérance qu'avant (±1 pas), ou None. Le pas est rendu pour que l'appelant
    puisse refuser un code déjà utilisé."""
    if not (len(code) == 6 and code.isdigit()):
        return None
    totp = pyotp.TOTP(secret)
    current = totp.timecode(datetime.now(timezone.utc))
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None


@router.post("/login/verify/")
@limiter.limit("10/minute")  # SECURITY: rate limit to prevent code brute-force
async def verify_login_mfa(request: Request, body: MFALoginVerifyRequest, db: Session = Depends(get_db)):
    """Complete a login that was gated by MFA: verify a TOTP or backup code
    against the pending session, then issue the real access token."""
    from app.api.v1.endpoints.core.auth import _issue_full_session_token

    user_id = _decode_mfa_pending_token(body.mfa_token)

    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # /mfa/login/verify/ is pre-authentication (TenantMiddleware-exempt, no
    # tenant context) and the mfa_pending token itself carries no tenant_id
    # (see get_current_user()'s docstring) - only `sub`. Same cross-tenant
    # search as /auth/login/'s fix; see find_user_across_all_tenants()'s
    # docstring. The session's context must then be repositioned to this
    # user's own tenant before the tenant-scoped mfa_totp_secrets/
    # mfa_backup_codes queries below run.
    user = find_user_in_owner_tenant(
        db, lambda _db: _db.query(User).filter(User.id == user_id).first(), by="user_id", value=user_id,
    )
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Compte introuvable ou désactivé")
    if not settings.is_sqlite and user.tenant_id:
        switch_tenant_context(db, str(user.tenant_id))

    try:
        code = body.code.strip()
        code_ok = False

        totp_row = db.execute(
            text("SELECT secret FROM mfa_totp_secrets WHERE user_id = :user_id AND verified = TRUE"),
            {"user_id": user_id},
        ).fetchone()
        step = _accepted_totp_step(totp_row.secret, code) if totp_row else None
        if step is not None:
            # SECURITY (QA FINAL99 V2, V2-013 ; RFC 6238 §5.2) : un code
            # accepté ne sert qu'une fois. Mise à jour conditionnelle atomique :
            # deux vérifications concurrentes du même code ne peuvent pas
            # réussir toutes les deux, et un code plus ancien que le dernier
            # accepté est refusé. Aucune ligne modifiée = code déjà utilisé.
            consumed = db.execute(
                text("""
                    UPDATE mfa_totp_secrets SET last_used_step = :step
                    WHERE user_id = :user_id AND verified = TRUE
                      AND (last_used_step IS NULL OR last_used_step < :step)
                """),
                {"user_id": user_id, "step": step},
            )
            if consumed.rowcount == 1:
                db.commit()
                code_ok = True
            else:
                db.rollback()
                if not settings.is_sqlite and user.tenant_id:
                    switch_tenant_context(db, str(user.tenant_id))

        if not code_ok:
            code_hash = _hash_code(code)
            backup_row = db.execute(
                text("""
                    SELECT id FROM mfa_backup_codes
                    WHERE user_id = :user_id AND code_hash = :code_hash AND used = FALSE
                    LIMIT 1
                """),
                {"user_id": user_id, "code_hash": code_hash},
            ).fetchone()
            if backup_row:
                db.execute(
                    text("UPDATE mfa_backup_codes SET used = TRUE, used_at = :used_at WHERE id = :id"),
                    {"id": backup_row.id, "used_at": datetime.now(timezone.utc)},
                )
                db.commit()
                code_ok = True

        if not code_ok:
            from app.utils.audit import AUTH_MFA_FAILED, record_auth_event
            record_auth_event(
                db, request=request, user_id=str(user.id),
                tenant_id=str(user.tenant_id) if user.tenant_id else None,
                action=AUTH_MFA_FAILED, severity="WARNING", details={"step": "login"},
            )
            return {"valid": False, "message": "Code invalide"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to verify login MFA code: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

    roles = [role for (role,) in db.query(UserRole.role).filter(UserRole.user_id == user.id).all()]
    return await _issue_full_session_token(db, user, roles, request)


# ─── Forced MFA enrollment at login ─────────────────────────────────────────
#
# With ENFORCE_MFA=true, /auth/login/ used to answer a bare 403 to a
# privileged account without MFA: no session, hence no way to ever reach the
# enrollment screen — every new TENANT_ADMIN/DIRECTOR was locked out for
# good. login() now returns a short-lived mfa_setup token (password proven,
# nothing else); these two endpoints exchange it for a TOTP enrollment and,
# once a valid code proves possession of the authenticator, the real
# session. The token is refused as a bearer/refresh/WebSocket credential
# (RESTRICTED_TOKEN_CLAIMS) and becomes useless as soon as MFA is enabled.

class MFASetupTokenRequest(BaseModel):
    mfa_token: str


class MFASetupVerifyRequest(BaseModel):
    mfa_token: str
    code: str


def _decode_mfa_setup_token(token: str) -> str:
    """Return the user_id encoded in a valid, unexpired mfa_setup token."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            audience="schoolflow-api",
            issuer="schoolflow-pro",
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="Session d'activation MFA invalide ou expirée. Reconnectez-vous.")

    if not payload.get("mfa_setup"):
        raise HTTPException(status_code=401, detail="Jeton invalide pour cette opération")

    sub = payload.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Jeton invalide")
    return sub


def _load_setup_user(db: Session, token: str) -> User:
    """Resolve the mfa_setup token's account (own RLS context) and refuse it
    once MFA is already enabled: the token only ever bootstraps a first factor,
    it can never replace an existing one."""
    user = _use_own_tenant_context(db, _decode_mfa_setup_token(token))
    if not user.is_active:
        raise HTTPException(status_code=401, detail="Compte introuvable ou désactivé")
    if user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La MFA est déjà active sur ce compte. Reconnectez-vous et saisissez votre code.",
        )
    return user


@router.post("/setup/enroll/")
@limiter.limit("10/minute")
def setup_enroll_totp(request: Request, body: MFASetupTokenRequest, db: Session = Depends(get_db)):
    """Forced enrollment, step 1: new pending TOTP secret + provisioning URI."""
    user = _load_setup_user(db, body.mfa_token)
    try:
        secret = pyotp.random_base32()
        db.execute(
            text("""
                INSERT INTO mfa_totp_secrets (id, user_id, secret, verified, created_at)
                VALUES (:id, :user_id, :secret, FALSE, :created_at)
                ON CONFLICT (user_id) DO UPDATE
                    SET secret = EXCLUDED.secret, verified = FALSE, created_at = EXCLUDED.created_at
            """),
            {
                "id": str(uuid.uuid4()),
                "user_id": str(user.id),
                "secret": secret,
                "created_at": datetime.now(timezone.utc),
            },
        )
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Failed to start forced TOTP enrollment: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=TOTP_ISSUER)
    return {"secret": secret, "uri": uri}


@router.post("/setup/verify/")
@limiter.limit("10/minute")  # SECURITY: rate limit to prevent code brute-force
async def setup_verify_totp(request: Request, body: MFASetupVerifyRequest, db: Session = Depends(get_db)):
    """Forced enrollment, step 2: verify the code, enable MFA, open the session."""
    from app.api.v1.endpoints.core.auth import _issue_full_session_token

    user = _load_setup_user(db, body.mfa_token)
    user_id = str(user.id)
    try:
        row = db.execute(
            text("SELECT secret FROM mfa_totp_secrets WHERE user_id = :user_id AND verified = FALSE"),
            {"user_id": user_id},
        ).fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="Aucun enrôlement TOTP en cours. Recommencez l'activation.")
        if not pyotp.TOTP(row.secret).verify(body.code.strip(), valid_window=1):
            return {"valid": False, "message": "Code invalide"}

        db.execute(
            text("UPDATE mfa_totp_secrets SET verified = TRUE WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
        _set_mfa_enabled(db, user_id, True)
        db.commit()
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to complete forced TOTP enrollment: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

    logger.info("MFA enabled through forced enrollment at login for user %s", user_id)
    roles = [role for (role,) in db.query(UserRole.role).filter(UserRole.user_id == user.id).all()]
    return await _issue_full_session_token(db, user, roles, request)


@router.get("/status/")
def get_mfa_status(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Check if MFA is enabled for the current user."""
    user_id = current_user.get("id")
    if not user_id:
        return {"enabled": False}
    _use_own_tenant_context(db, user_id)

    try:

        row = db.execute(
            text("SELECT mfa_enabled FROM users WHERE id = :user_id"),
            {"user_id": user_id}
        ).fetchone()
        return {"enabled": bool(row.mfa_enabled) if row else False}
    except Exception as e:
        logger.error("Failed to get MFA status: %s", e)
        return {"enabled": False}


class MFAToggleRequest(BaseModel):
    enabled: bool
    current_password: str | None = None


@router.post("/toggle/")
@limiter.limit("5/minute")
def toggle_mfa(
    request: Request,
    body: MFAToggleRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Enable or disable MFA for the current user."""
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    _use_own_tenant_context(db, user_id)
    enabled = body.enabled
    if not enabled:
        # Only disabling needs step-up: turning MFA ON has no downside to
        # skip-checking. See _require_current_password's comment above.
        if not body.current_password:
            raise HTTPException(status_code=400, detail="Current password is required to disable MFA")
        _require_current_password(db, user_id, body.current_password)

    try:
        _set_mfa_enabled(db, user_id, enabled)
        db.commit()
        return {"success": True, "enabled": enabled}
    except Exception as e:
        db.rollback()
        logger.error("Failed to toggle MFA: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")
