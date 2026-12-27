"""WhatsApp Cloud API webhook — GET (Meta's verify-token handshake) and
POST (message/status delivery). No JWT: Meta can never obtain one for this
platform, and the tenant isn't known until the payload is parsed (see
whatsapp_service.resolve_tenant_settings_by_phone_id). Exempted from
TenantMiddleware's JWT/tenant-context requirement in app/middlewares/tenant.py.

Authenticity is checked two different ways for the two methods, both
inside this handler rather than via a shared dependency:
  - GET: the `hub.verify_token` query param must match some tenant's
    configured `whatsappVerifyToken`.
  - POST: signature verification (`X-Hub-Signature-256`, HMAC-SHA256 over
    the raw request body) is ALWAYS mandatory, in every environment. It used
    to depend on ENVIRONMENT, which a server can leave unset without noticing:
    unsigned payloads were then accepted. A resolved tenant with no
    `whatsappAppSecret`, or a missing/invalid signature, gets a 403. See
    docs/WHATSAPP_NOTIFICATIONS.md.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import text as sql_text

from app.core.database import platform_db_session, switch_tenant_context
from app.services import whatsapp_service

logger = logging.getLogger(__name__)
router = APIRouter()


def _fetch_all_tenant_settings(db) -> list[dict]:
    rows = db.execute(sql_text("SELECT id, settings FROM tenants")).mappings().all()
    result = []
    for row in rows:
        raw = row["settings"]
        settings = raw if isinstance(raw, dict) else (json.loads(raw) if raw else {})
        result.append({"tenant_id": str(row["id"]), **settings})
    return result


@router.get("/webhook/")
@router.get("/webhook")
async def whatsapp_webhook_verify(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
):
    """Meta's one-time subscription handshake. Must return the raw
    `hub.challenge` value as plain text (not JSON) on success, or a 403
    on any mismatch — never guess or accept a default token."""
    with platform_db_session() as db:
        candidate_tokens = {
            t["whatsappVerifyToken"] for t in _fetch_all_tenant_settings(db) if t.get("whatsappVerifyToken")
        }

    for expected_token in candidate_tokens:
        challenge = whatsapp_service.verify_webhook(hub_mode, hub_verify_token, hub_challenge, expected_token)
        if challenge is not None:
            return Response(content=challenge, media_type="text/plain")

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verification failed")


@router.post("/webhook/")
@router.post("/webhook")
async def whatsapp_webhook_receive(request: Request):
    """Meta delivers message/status events here. Always returns 200 once
    the payload has been parsed and processed (even for unmatched/unknown
    messages) — a non-200 response makes Meta retry the same event
    repeatedly, which is not what an "unmatched event" should trigger.
    A truly malformed body (not even valid JSON) still returns 200 with a
    zeroed summary rather than 400 — same reasoning."""
    raw_body = await request.body()
    try:
        payload = json.loads(raw_body) if raw_body else {}
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("WhatsApp webhook: received non-JSON body")
        return {"processed": False}

    phone_number_id = _extract_phone_number_id(payload)
    # SECURITY (worker RLS tenant-context propagation, docs/POSTGRES_APP_ROLE.md):
    # Meta never identifies the tenant up front (see this module's own
    # docstring), so resolving it is genuinely platform-scoped - but once
    # resolved, everything process_webhook_event() writes below
    # (message_threads/message_items, notification_events) IS tenant-scoped
    # and must run with that tenant's context explicitly set, not with no
    # context at all as before.
    with platform_db_session() as db:
        resolved = (
            whatsapp_service.resolve_tenant_settings_by_phone_id(db, phone_number_id)
            if phone_number_id else None
        )
        if resolved:
            tenant_id, tenant_settings = resolved
            switch_tenant_context(db, tenant_id)
            app_secret = tenant_settings.get("whatsappAppSecret")
            signature = request.headers.get("x-hub-signature-256", "")

            if not app_secret:
                logger.warning("WhatsApp webhook: REJECTED — tenant %s has no whatsappAppSecret configured", tenant_id)
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="App secret not configured")
            if not signature:
                logger.warning("WhatsApp webhook: REJECTED — missing X-Hub-Signature-256 header for tenant %s", tenant_id)
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing signature")
            if not _valid_signature(raw_body, app_secret, signature):
                logger.warning("WhatsApp webhook: REJECTED — invalid signature for tenant %s", tenant_id)
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid signature")
        else:
            # Acknowledge unknown Meta numbers to avoid an endless provider
            # retry loop, but never process their unverified payload. Without
            # this guard a caller could supply any known provider_message_id
            # and mutate another tenant through the platform session below.
            logger.warning(
                "WhatsApp webhook: ignored payload because no tenant matches phone_number_id"
            )
            return {"processed": False}

        summary = whatsapp_service.process_webhook_event(db, payload, tenant_id=tenant_id)

    return {"processed": True, **summary}


def _extract_phone_number_id(payload: dict) -> str | None:
    try:
        entries = payload.get("entry") or []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes") or []:
                if not isinstance(change, dict):
                    continue
                value = change.get("value")
                if not isinstance(value, dict):
                    continue
                metadata = value.get("metadata") or {}
                phone_id = metadata.get("phone_number_id")
                if phone_id:
                    return phone_id
    except Exception:
        pass
    return None


def _valid_signature(raw_body: bytes, app_secret: str, signature_header: str) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=")
    # En octets : compare_digest lève TypeError sur une chaîne non ASCII (500 au lieu de 403).
    return hmac.compare_digest(expected.encode(), provided.encode())
