import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel, ConfigDict
from slowapi import Limiter
from app.core.client_ip import get_client_ip
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy import text
from typing import List, Optional
from uuid import UUID

from app.core.cycle_scope import require_student_in_scope
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_resolution import resolve_current_tenant_id, resolve_optional_tenant_settings_context
from app.models import Notification, PushSubscription, User, NotificationPreference, Tenant
from app.schemas.push_subscription import PushSubscriptionCreate, PushSubscriptionInDB
from app.schemas.notification import NotificationResponse, NotificationCreate, NotificationBulkCreate, NotificationUpdate
from app.schemas.notification_preference import NotificationPreferenceInDB, NotificationPreferenceUpdate
from app.utils.audit import log_audit

router = APIRouter()
limiter = Limiter(key_func=get_client_ip)

# ─── Notification Preferences ────────────────────────────────────────────────
# Source of truth for which notification categories a user wants. Previously
# only kept in the browser's localStorage (src/hooks/usePushNotifications.ts),
# so preferences never synced across a user's devices. One row per user
# (not per device) — get-or-create on first read.

@router.get("/preferences/", response_model=NotificationPreferenceInDB)
def read_notification_preferences(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    user_id = current_user.get("id")
    # NotificationPreference.tenant_id is nullable — preferences belong to
    # the user, not the tenant. A SUPER_ADMIN browsing without a selected
    # tenant must still be able to read/set their own, so this uses the
    # optional resolver (returns None) rather than resolve_current_tenant_id
    # (raises 400 with no tenant context).
    tenant_id = resolve_optional_tenant_settings_context(request, current_user, db)
    tenant_id = str(tenant_id) if tenant_id else None
    prefs = db.query(NotificationPreference).filter(NotificationPreference.user_id == user_id).first()
    if not prefs:
        prefs = NotificationPreference(user_id=user_id, tenant_id=tenant_id)
        db.add(prefs)
        db.commit()
        db.refresh(prefs)
    return prefs

@router.put("/preferences/", response_model=NotificationPreferenceInDB)
def update_notification_preferences(
    request: Request,
    update_in: NotificationPreferenceUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    user_id = current_user.get("id")
    tenant_id = resolve_optional_tenant_settings_context(request, current_user, db)
    tenant_id = str(tenant_id) if tenant_id else None
    prefs = db.query(NotificationPreference).filter(NotificationPreference.user_id == user_id).first()
    if not prefs:
        prefs = NotificationPreference(user_id=user_id, tenant_id=tenant_id)
        db.add(prefs)

    for field, value in update_in.dict(exclude_unset=True).items():
        if value is not None:
            setattr(prefs, field, value)

    db.commit()
    db.refresh(prefs)
    return prefs

# ─── Push Subscriptions ──────────────────────────────────────────────────────

@router.get("/subscriptions/", response_model=List[PushSubscriptionInDB])
def read_subscriptions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """List only the authenticated user's devices in the active establishment."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return db.query(PushSubscription).filter(
        PushSubscription.user_id == user_id,
        PushSubscription.tenant_id == tenant_id,
    ).all()


@router.post("/subscriptions/", response_model=PushSubscriptionInDB)
def create_subscription(
    request: Request,
    subscription_in: PushSubscriptionCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Register or update a device in the authenticated establishment."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    existing = db.query(PushSubscription).filter(
        PushSubscription.user_id == user_id,
        PushSubscription.tenant_id == tenant_id,
        PushSubscription.endpoint == subscription_in.endpoint,
    ).first()

    if existing:
        for field, value in subscription_in.model_dump(exclude_unset=True).items():
            setattr(existing, field, value)
        db.commit()
        db.refresh(existing)
        return existing

    new_subscription = PushSubscription(
        **subscription_in.model_dump(),
        user_id=user_id,
        tenant_id=tenant_id,
    )
    db.add(new_subscription)
    db.commit()
    db.refresh(new_subscription)
    return new_subscription


@router.delete("/subscriptions/", status_code=status.HTTP_204_NO_CONTENT)
def delete_subscription(
    request: Request,
    endpoint: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Delete only one device; a missing endpoint must not delete all devices."""
    if not endpoint.strip():
        raise HTTPException(status_code=422, detail="Device endpoint is required")
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.query(PushSubscription).filter(
        PushSubscription.user_id == user_id,
        PushSubscription.tenant_id == tenant_id,
        PushSubscription.endpoint == endpoint,
    ).delete()
    db.commit()
    return None


# ─── Notifications History ───────────────────────────────────────────────────

@router.get("/")
def read_notifications(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100),
    unread_only: bool = False,
):
    """Get notification history for current user (raw SQL, avoids ORM UUID type issues)."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        where = "user_id = :user_id AND tenant_id = :tenant_id"
        params: dict = {"user_id": user_id, "tenant_id": tenant_id, "limit": limit}
        if unread_only:
            where += " AND is_read = FALSE"
        rows = db.execute(text(f"""
            SELECT id, user_id, tenant_id, title, message, type, link,
                   is_read, created_at, updated_at
            FROM notifications
            WHERE {where}
            ORDER BY created_at DESC
            LIMIT :limit
        """), params).mappings().all()
        return [dict(r) for r in rows]
    except Exception as e:
        logging.getLogger(__name__).error("read_notifications failed: %s", e)
        raise HTTPException(status_code=500, detail="Unable to read notifications")

@router.post("/", response_model=NotificationResponse)
def create_notification(
    request: Request,
    notification_in: NotificationCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("notifications:write"))
):
    """Create a new notification (usually internal)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID missing")

    # SECURITY: Non-admin users can only create notifications for themselves.
    # Ignore any user_id supplied in the request body.
    user_roles = current_user.get("roles", [])
    is_admin = any(r in ("SUPER_ADMIN", "ADMIN", "MANAGER") for r in user_roles)
    notification_data = notification_in.dict()
    if not is_admin:
        notification_data["user_id"] = current_user.get("id")
    elif notification_data.get("user_id"):
        # SECURITY FIX (institutional-readiness audit, 2026-09): the bulk
        # sibling endpoint (create_bulk_notifications, below) already
        # checks this — an admin-role user could target a user_id from
        # another tenant here, creating a notification tagged with THIS
        # tenant_id for a victim in a different tenant. Missed when the
        # bulk endpoint was hardened.
        target_user = db.query(User).filter(User.id == notification_data["user_id"]).first()
        if target_user and str(target_user.tenant_id) != str(tenant_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"L'utilisateur cible {notification_data['user_id']} n'appartient pas à votre tenant.",
            )

    db_obj = Notification(
        **notification_data,
        tenant_id=tenant_id
    )
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj

@router.post("/bulk/", status_code=status.HTTP_201_CREATED)
def create_bulk_notifications(
    request: Request,
    bulk_in: NotificationBulkCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("notifications:write"))
):
    """Create multiple notifications at once."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID missing")
        
    # Match the single-notification authorization rule: non-admin writers
    # may only create notifications addressed to themselves. Validate the
    # entire batch before adding any ORM rows (no partial changes).
    user_id = str(current_user.get("id"))
    user_roles = current_user.get("roles", [])
    is_admin = any(r in ("SUPER_ADMIN", "ADMIN", "MANAGER") for r in user_roles)
    for n in bulk_in.notifications:
        if not is_admin and str(n.user_id) != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vous ne pouvez créer des notifications que pour vous-même.",
            )
        # Admins may target other users within their own tenant only.
        if is_admin and str(n.user_id) != user_id:
            target_user = db.query(User).filter(User.id == n.user_id).first()
            if not target_user or str(target_user.tenant_id) != str(tenant_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Le destinataire n'appartient pas à cet établissement.",
                )
    # All recipients are authorized: only now stage the batch for commit.
    # Do not add ORM objects inside the authorization loop: a rejected
    # second recipient must not leave a first notification staged.
    for n in bulk_in.notifications:
        db_obj = Notification(
            **n.model_dump(),
            tenant_id=tenant_id,
        )
        db.add(db_obj)

    db.commit()
    return {"status": "ok", "count": len(bulk_in.notifications)}

# ─── Notification channel settings (WhatsApp / Push / SMS) ───────────────────
# Config lives in tenant.settings using the exact flat keys NotificationService
# already reads (app/services/notifications.py) — no separate storage, no
# duplication. Secrets are never returned in full, only *Configured booleans,
# same pattern as GET /platform/email/health/.
#
# IMPORTANT: these must be registered BEFORE /{notification_id}/ below —
# otherwise FastAPI matches "settings"/"whatsapp" as a path parameter value
# for that route first (found via a failing test: PATCH /settings/ returned
# a 422 "invalid UUID" from update_notification, not from this endpoint).

_NOTIFICATION_SECRET_KEYS = {
    "whatsappAccessToken", "whatsappVerifyToken", "whatsappAppSecret",
    "oneSignalApiKey", "androidSmsGatewayToken", "africastalkingApiKey",
}


@router.get("/settings/")
async def get_notification_channel_settings(
    request: Request,
    db: Session = Depends(get_db),
    # settings:read is deliberately NOT used here — it's shared with public
    # branding settings and granted to nearly every role (teachers, parents,
    # students...). WhatsApp configuration status is admin-only, so this
    # reuses settings:write (TENANT_ADMIN/DIRECTOR/SUPER_ADMIN) for both
    # reading and writing.
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Notification channel configuration for the current tenant. Never
    returns a secret value — only whether each credential is configured."""
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    settings = (tenant.settings if tenant else None) or {}

    return {
        "whatsappEnabled": bool(settings.get("whatsappEnabled")),
        "whatsappConfigured": bool(settings.get("whatsappAccessToken") and settings.get("whatsappPhoneId")),
        "whatsappPhoneId": settings.get("whatsappPhoneId") or None,  # not secret — useful to display as-is
        "whatsappBusinessAccountId": settings.get("whatsappBusinessAccountId") or None,
        "whatsappVerifyTokenConfigured": bool(settings.get("whatsappVerifyToken")),
        "whatsappAppSecretConfigured": bool(settings.get("whatsappAppSecret")),
        "whatsappDefaultLanguage": settings.get("whatsappDefaultLanguage", "fr"),
        "notificationChannels": settings.get("notificationChannels", ["whatsapp", "push", "sms", "email"]),
        "oneSignalConfigured": bool(settings.get("oneSignalAppId") and settings.get("oneSignalApiKey")),
        "smsConfigured": bool(settings.get("smsProvider")),
    }


class NotificationChannelSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    whatsappEnabled: Optional[bool] = None
    whatsappAccessToken: Optional[str] = None
    whatsappPhoneId: Optional[str] = None
    whatsappBusinessAccountId: Optional[str] = None
    whatsappVerifyToken: Optional[str] = None
    whatsappAppSecret: Optional[str] = None
    whatsappDefaultLanguage: Optional[str] = None
    notificationChannels: Optional[List[str]] = None


@router.patch("/settings/")
async def update_notification_channel_settings(
    body: NotificationChannelSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement introuvable")

    updates = body.model_dump(exclude_unset=True)
    tenant.settings = {**(tenant.settings or {}), **updates}
    flag_modified(tenant, "settings")
    db.commit()

    log_audit(
        db, user_id=current_user.get("id"), tenant_id=str(tenant_id),
        action="UPDATE_NOTIFICATION_SETTINGS", resource_type="TENANT", resource_id=str(tenant_id),
        details={k: ("***" if k in _NOTIFICATION_SECRET_KEYS else v) for k, v in updates.items()},
    )
    # log_audit() only flushes (see app/utils/audit.py) — without an explicit
    # commit here the audit row is silently lost when this request's session
    # closes uncommitted. Found by test_patch_is_audited.
    db.commit()

    return await get_notification_channel_settings(request, db, current_user)


class WhatsAppTestSendRequest(BaseModel):
    to_phone: str


@router.post("/whatsapp/test/")
@limiter.limit("5/hour")
async def send_whatsapp_test_message(
    request: Request,
    body: WhatsAppTestSendRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    """Send a real WhatsApp text message to `to_phone` to verify this
    tenant's configuration end-to-end. Logged both as a NotificationEvent
    (whatsapp_service — same as any other send) and as an audit log entry."""
    from app.services.whatsapp_service import send_text_message

    tenant_id = resolve_current_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement introuvable")

    event = send_text_message(
        db, tenant_id=str(tenant_id), tenant_settings=tenant.settings or {},
        to_phone=body.to_phone,
        body=f"Message de test Academy Guinéenne — configuration WhatsApp validée pour {tenant.name}.",
        event_type="config_test", user_id=current_user.get("id"),
    )

    log_audit(
        db, user_id=current_user.get("id"), tenant_id=str(tenant_id),
        action="WHATSAPP_TEST_SEND", resource_type="TENANT", resource_id=str(tenant_id),
        details={"status": event.status},
    )
    db.commit()  # log_audit() only flushes — see note above in update_notification_channel_settings

    if event.status != "SENT":
        raise HTTPException(status_code=502, detail=event.error_reason or "Échec de l'envoi WhatsApp")
    return {"sent": True, "notification_event_id": str(event.id)}


@router.patch("/{notification_id}/", response_model=NotificationResponse)
def update_notification(
    request: Request,
    notification_id: UUID,
    update_in: NotificationUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Update notification status (mark as read)."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    notification = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
        Notification.tenant_id == tenant_id,
    ).first()
    
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found")
        
    for field, value in update_in.dict(exclude_unset=True).items():
        setattr(notification, field, value)
    
    db.commit()
    db.refresh(notification)
    return notification

@router.post("/mark-all-read/")
def mark_all_as_read(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Mark all notifications as read for current user."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.tenant_id == tenant_id,
        Notification.is_read == False
    ).update({"is_read": True})
    db.commit()
    return {"status": "ok"}

# Static route must precede /{notification_id}/ to avoid a UUID validation 422.
@router.delete("/clear-read/", status_code=status.HTTP_204_NO_CONTENT)
def clear_read_notifications(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Delete all read notifications for current user."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.tenant_id == tenant_id,
        Notification.is_read == True
    ).delete()
    db.commit()
    return None

@router.delete("/{notification_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification(
    request: Request,
    notification_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Delete a specific notification."""
    user_id = current_user.get("id")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
        Notification.tenant_id == tenant_id,
    ).delete()
    db.commit()
    return None


# ─── Parent Alerts (replaces Supabase Edge Function 'send-parent-alert') ──────

from pydantic import BaseModel
from typing import Any, Dict
import logging

logger = logging.getLogger(__name__)

class ParentAlertRequest(BaseModel):
    type: str  # 'absence' | 'low_grade'
    student_id: str
    student_name: str
    details: Dict[str, Any] = {}

# SECURITY (institutional-readiness audit, 2026-09): had no permission
# check at all — any authenticated tenant user (STUDENT, PARENT, ALUMNI
# included) could send an arbitrary "absence"/"low_grade"/custom alert,
# with attacker-controlled content, to the parents of ANY student in the
# tenant — a harassment/social-engineering vector impersonating the
# school's own notification system. Gated on school_life:write, already
# held by TEACHER/TENANT_ADMIN/DIRECTOR (who legitimately trigger these
# alerts from attendance/grading workflows).
@router.post("/send-parent-alert/")
def send_parent_alert(
    request: Request,
    body: ParentAlertRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("school_life:write")),
):
    """
    Send a notification to parents of a student.
    Replaces Supabase Edge Function 'send-parent-alert'.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Un enseignant n'alerte que les familles des élèves de ses classes.
    require_student_in_scope(db, tenant_id, current_user, body.student_id)
    if body.type == "absence":
        title = f"Absence signalée — {body.student_name}"
        message = f"{body.student_name} a été absent(e) le {body.details.get('date', '?')}."
    elif body.type == "low_grade":
        pct = round((body.details.get("score", 0) / max(body.details.get("max_score", 1), 1)) * 100)
        title = f"Note insuffisante — {body.student_name}"
        message = (f"{body.student_name} a obtenu {body.details.get('score')}/{body.details.get('max_score')} "
                   f"({pct}%) en {body.details.get('subject_name', '?')} — {body.details.get('assessment_name', '')}.")
    else:
        title = f"Alerte — {body.student_name}"
        message = str(body.details)

    # Find parents of this student
    parent_users = db.execute(text("""
        SELECT DISTINCT u.id FROM parent_students ps
        JOIN users u ON u.id = ps.parent_id
        WHERE ps.student_id = :student_id AND ps.tenant_id = :tenant_id
    """), {"student_id": body.student_id, "tenant_id": tenant_id}).fetchall()

    count = 0
    for pu in parent_users:
        # BUG (found while adding the permission-check fix above, 2026-09):
        # Notification.id has no server-side default (default=uuid.uuid4
        # is Python/ORM-side only — see app/models/notification.py) but
        # this raw INSERT never supplied one, so every call has always
        # raised NotNullViolation on real Postgres. Never caught by a test
        # before, since no test exercised this endpoint's actual insert.
        db.execute(text("""
            INSERT INTO notifications (id, tenant_id, user_id, type, title, message, is_read, created_at)
            VALUES (gen_random_uuid(), :tenant_id, :user_id, :type, :title, :message, false, NOW())
        """), {
            "tenant_id": tenant_id, "user_id": str(pu.id),
            "type": body.type.upper(), "title": title, "message": message
        })
        count += 1

    db.commit()
    return {"sent": count, "type": body.type, "student": body.student_name}

