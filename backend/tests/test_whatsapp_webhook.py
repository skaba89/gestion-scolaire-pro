"""GET/POST /api/v1/whatsapp/webhook/ — Meta Cloud API webhook endpoint.

No JWT (Meta can't obtain one) — these calls go through the real
TestClient with no Authorization header, exercising the actual
TenantMiddleware exemption (backend/app/middlewares/tenant.py) rather than
overriding get_current_user like the authenticated endpoint tests do.
"""
import hashlib
import hmac
import json
import uuid

import pytest

from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.models.message_item import MessageItem  # noqa: E402
from app.models.message_thread import MessageThread  # noqa: E402
from app.models.notification_event import NotificationEvent  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import whatsapp_service  # noqa: E402

WEBHOOK_URL = "/api/v1/whatsapp/webhook/"


def _make_tenant(**settings) -> str:
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(
            id=tenant_id, name="École Webhook Test", slug=f"waweb-{tenant_id[:8]}",
            type="primary", country="GN", is_active=True, settings=settings,
        ))
        db.commit()
    return tenant_id


class TestWebhookIsPublic:
    def test_get_verification_works_without_any_auth_header(self):
        """The core requirement: no Authorization header, no X-Tenant-ID,
        and it still isn't rejected by TenantMiddleware before reaching
        the handler."""
        _make_tenant(whatsappVerifyToken="my-verify-token")
        resp = client.get(WEBHOOK_URL, params={
            "hub.mode": "subscribe", "hub.verify_token": "my-verify-token", "hub.challenge": "12345",
        })
        assert resp.status_code == 200

    def test_post_delivery_works_without_any_auth_header(self):
        resp = client.post(WEBHOOK_URL, json={"entry": []})
        assert resp.status_code == 200


class TestVerifyHandshake:
    def test_correct_token_returns_challenge_as_plain_text(self):
        _make_tenant(whatsappVerifyToken="correct-token-abc")
        resp = client.get(WEBHOOK_URL, params={
            "hub.mode": "subscribe", "hub.verify_token": "correct-token-abc", "hub.challenge": "challenge-xyz",
        })
        assert resp.status_code == 200
        assert resp.text == "challenge-xyz"

    def test_wrong_token_returns_403(self):
        _make_tenant(whatsappVerifyToken="correct-token-def")
        resp = client.get(WEBHOOK_URL, params={
            "hub.mode": "subscribe", "hub.verify_token": "totally-wrong", "hub.challenge": "challenge-xyz",
        })
        assert resp.status_code == 403

    def test_missing_params_returns_403_not_500(self):
        resp = client.get(WEBHOOK_URL)
        assert resp.status_code == 403


class TestPostDelivery:
    def test_valid_status_update_is_processed(self):
        phone_number_id = f"pnid-{uuid.uuid4().hex}"
        tenant_id = _make_tenant(whatsappAccessToken="x", whatsappPhoneId=phone_number_id, whatsappAppSecret="s3")
        mid = f"wamid.{uuid.uuid4().hex}"
        with SessionLocal() as db:
            event = whatsapp_service.create_pending_event(
                db, tenant_id=tenant_id, event_type="absence_alert", channel="whatsapp",
            )
            whatsapp_service.mark_event_sent(db, event, mid)

        payload = {
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {"phone_number_id": phone_number_id},
                        "statuses": [{"id": mid, "status": "delivered", "timestamp": "1700000000"}],
                    }
                }]
            }]
        }
        raw = json.dumps(payload).encode()
        resp = client.post(WEBHOOK_URL, content=raw, headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": "sha256=" + hmac.new(b"s3", raw, hashlib.sha256).hexdigest()})
        assert resp.status_code == 200
        body = resp.json()
        assert body["processed"] is True
        assert body["statuses_processed"] == 1

    def test_unknown_phone_number_id_still_returns_200(self):
        """A message for a phone number this platform doesn't manage (or a
        tenant that was deleted) must not crash the webhook — Meta will
        keep retrying a non-200 response."""
        payload = {
            "entry": [{"changes": [{"value": {
                "metadata": {"phone_number_id": "0000000000-not-ours"},
                "statuses": [{"id": "wamid.orphan", "status": "sent", "timestamp": "1700000000"}],
            }}]}]
        }
        resp = client.post(WEBHOOK_URL, json=payload)
        assert resp.status_code == 200
        assert resp.json()["processed"] is False

    def test_unknown_phone_number_id_cannot_mutate_existing_records(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        tenant_id = _make_tenant(
            whatsappAccessToken="x", whatsappPhoneId=f"known-{uuid.uuid4().hex}",
            whatsappAppSecret="tenant-secret",
        )
        event_mid = f"wamid.event-{uuid.uuid4().hex}"
        item_mid = f"wamid.item-{uuid.uuid4().hex}"
        with SessionLocal() as db:
            event = whatsapp_service.create_pending_event(
                db, tenant_id=tenant_id, event_type="absence_alert", channel="whatsapp",
            )
            whatsapp_service.mark_event_sent(db, event, event_mid)
            thread = MessageThread(tenant_id=tenant_id, status="OPEN", source_channel="whatsapp")
            db.add(thread)
            db.flush()
            db.add(MessageItem(
                tenant_id=tenant_id, thread_id=thread.id, sender_type="school",
                direction="OUTBOUND", channel="whatsapp", body="Test",
                provider_message_id=item_mid, status="SENT",
            ))
            db.commit()

        payload = {"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": "unknown-phone-id"},
            "statuses": [
                {"id": event_mid, "status": "delivered", "timestamp": "1700000000"},
                {"id": item_mid, "status": "delivered", "timestamp": "1700000000"},
            ],
        }}]}]}
        resp = client.post(WEBHOOK_URL, json=payload)

        assert resp.status_code == 200
        assert resp.json() == {"processed": False}
        with SessionLocal() as db:
            event = db.query(NotificationEvent).filter_by(provider_message_id=event_mid).one()
            item = db.query(MessageItem).filter_by(provider_message_id=item_mid).one()
            assert event.status == "SENT"
            assert item.status == "SENT"

    def test_signed_tenant_a_webhook_cannot_update_tenant_b(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        tenant_a_phone_id = f"tenant-a-{uuid.uuid4().hex}"
        tenant_a_secret = "tenant-a-secret"
        _make_tenant(
            whatsappAccessToken="x", whatsappPhoneId=tenant_a_phone_id,
            whatsappAppSecret=tenant_a_secret,
        )
        tenant_b = _make_tenant(
            whatsappAccessToken="x", whatsappPhoneId=f"tenant-b-{uuid.uuid4().hex}",
            whatsappAppSecret="tenant-b-secret",
        )
        tenant_b_mid = f"wamid.tenant-b-{uuid.uuid4().hex}"
        tenant_b_item_mid = f"wamid.tenant-b-item-{uuid.uuid4().hex}"
        with SessionLocal() as db:
            event = whatsapp_service.create_pending_event(
                db, tenant_id=tenant_b, event_type="grade_alert", channel="whatsapp",
            )
            whatsapp_service.mark_event_sent(db, event, tenant_b_mid)
            thread = MessageThread(tenant_id=tenant_b, status="OPEN", source_channel="whatsapp")
            db.add(thread)
            db.flush()
            db.add(MessageItem(
                tenant_id=tenant_b, thread_id=thread.id, sender_type="school",
                direction="OUTBOUND", channel="whatsapp", body="Tenant B",
                provider_message_id=tenant_b_item_mid, status="SENT",
            ))
            db.commit()

        payload = {"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": tenant_a_phone_id},
            "statuses": [
                {"id": tenant_b_mid, "status": "delivered", "timestamp": "1700000000"},
                {"id": tenant_b_item_mid, "status": "delivered", "timestamp": "1700000000"},
            ],
        }}]}]}
        body_bytes = json.dumps(payload).encode()
        signature = "sha256=" + hmac.new(
            tenant_a_secret.encode(), body_bytes, hashlib.sha256,
        ).hexdigest()
        resp = client.post(
            WEBHOOK_URL, content=body_bytes,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
        )

        assert resp.status_code == 200
        assert resp.json()["statuses_processed"] == 0
        assert resp.json()["unmatched"] == 2
        with SessionLocal() as db:
            event = db.query(NotificationEvent).filter_by(provider_message_id=tenant_b_mid).one()
            item = db.query(MessageItem).filter_by(provider_message_id=tenant_b_item_mid).one()
            assert event.status == "SENT"
            assert item.status == "SENT"

    def test_malformed_json_body_returns_200_not_500(self):
        resp = client.post(
            WEBHOOK_URL,
            content=b"this is not json {{{",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 200
        assert resp.json()["processed"] is False

    def test_empty_entry_list_is_processed_without_error(self):
        resp = client.post(WEBHOOK_URL, json={"entry": []})
        assert resp.status_code == 200
        assert resp.json()["processed"] is False


class TestSignatureVerification:
    def _sign(self, body_bytes: bytes, secret: str) -> str:
        return "sha256=" + hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()

    def test_valid_signature_is_accepted(self):
        secret = "app-secret-123"
        tenant_id = _make_tenant(whatsappAccessToken="x", whatsappPhoneId="5551234567", whatsappAppSecret=secret)
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "5551234567"}, "statuses": []}}]}]}
        body_bytes = json.dumps(payload).encode()
        signature = self._sign(body_bytes, secret)

        resp = client.post(
            WEBHOOK_URL, content=body_bytes,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
        )
        assert resp.status_code == 200
        assert resp.json()["processed"] is True

    def test_invalid_signature_is_rejected(self):
        secret = "app-secret-456"
        _make_tenant(whatsappAccessToken="x", whatsappPhoneId="5551234568", whatsappAppSecret=secret)
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "5551234568"}, "statuses": []}}]}]}
        body_bytes = json.dumps(payload).encode()

        resp = client.post(
            WEBHOOK_URL, content=body_bytes,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=wrong-signature-entirely"},
        )
        assert resp.status_code == 403


class TestProductionSignatureEnforcement:
    """ENVIRONMENT=production (or staging) must never accept an unverified
    webhook payload — a resolved tenant with no whatsappAppSecret, or a
    request that's missing/fails signature verification, is rejected."""

    def _sign(self, body_bytes: bytes, secret: str) -> str:
        return "sha256=" + hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()

    def test_prod_app_secret_absent_returns_403(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        _make_tenant(whatsappAccessToken="x", whatsappPhoneId="7770001111")
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "7770001111"}, "statuses": []}}]}]}
        resp = client.post(WEBHOOK_URL, json=payload)
        assert resp.status_code == 403

    def test_prod_signature_absent_returns_403(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        _make_tenant(whatsappAccessToken="x", whatsappPhoneId="7770001112", whatsappAppSecret="a-real-secret")
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "7770001112"}, "statuses": []}}]}]}
        resp = client.post(WEBHOOK_URL, json=payload)
        assert resp.status_code == 403

    def test_prod_invalid_signature_returns_403(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        _make_tenant(whatsappAccessToken="x", whatsappPhoneId="7770001113", whatsappAppSecret="a-real-secret")
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "7770001113"}, "statuses": []}}]}]}
        resp = client.post(
            WEBHOOK_URL, json=payload,
            headers={"X-Hub-Signature-256": "sha256=not-even-close"},
        )
        assert resp.status_code == 403

    def test_prod_valid_signature_returns_200(self, monkeypatch):
        monkeypatch.setenv("ENVIRONMENT", "production")
        secret = "a-real-secret-2026"
        _make_tenant(whatsappAccessToken="x", whatsappPhoneId="7770001114", whatsappAppSecret=secret)
        payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "7770001114"}, "statuses": []}}]}]}
        body_bytes = json.dumps(payload).encode()
        signature = self._sign(body_bytes, secret)

        resp = client.post(
            WEBHOOK_URL, content=body_bytes,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": signature},
        )
        assert resp.status_code == 200
        assert resp.json()["processed"] is True

    @pytest.mark.parametrize("environment", [None, "development", "production"])
    @pytest.mark.parametrize("signature", [None, "sha256=faux", "sha256=\u00e9"])
    @pytest.mark.parametrize("secret", [None, "a-real-secret"])
    def test_unverified_payload_is_refused_and_writes_nothing(self, monkeypatch, environment, signature, secret):
        """Constaté en production le 2026-12-27 : ENVIRONMENT non défini, un envoi non signé était
        accepté pour un établissement sans App Secret. Le refus ne dépend plus de l'environnement."""
        if environment is None:
            monkeypatch.delenv("ENVIRONMENT", raising=False)
        else:
            monkeypatch.setenv("ENVIRONMENT", environment)
        phone_id = f"pnid-{uuid.uuid4().hex}"
        tenant_id = _make_tenant(whatsappAccessToken="x", whatsappPhoneId=phone_id,
                                 **({"whatsappAppSecret": secret} if secret else {}))
        mid = f"wamid.{uuid.uuid4().hex}"
        with SessionLocal() as db:
            event = whatsapp_service.create_pending_event(
                db, tenant_id=tenant_id, event_type="absence_alert", channel="whatsapp",
            )
            whatsapp_service.mark_event_sent(db, event, mid)
        payload = {"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": phone_id},
            "statuses": [{"id": mid, "status": "delivered", "timestamp": "1700000000"}],
        }}]}]}
        headers = {"X-Hub-Signature-256": signature.encode("latin-1")} if signature else {}
        resp = client.post(WEBHOOK_URL, json=payload, headers=headers)
        assert resp.status_code == 403
        with SessionLocal() as db:
            assert db.query(NotificationEvent).filter_by(provider_message_id=mid).one().status == "SENT"
