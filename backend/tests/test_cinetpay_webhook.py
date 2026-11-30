"""Webhook CinetPay (LOT-02) : seule la réponse de /payment/check fait foi.

Documentation CinetPay (checkout/notification, checkout/verification,
checkout/hmac, checkout/tableau — consultée par extraits le 2026-11-30) : la
notification ne porte PAS le statut du paiement et peut arriver plusieurs
fois ; il faut interroger /v2/payment/check.

L'API CinetPay est simulée ici : ces tests ne remplacent pas une recette en
sandbox (docs/ONLINE_PAYMENT_PILOT_CHECKLIST.md).
"""
import hashlib
import hmac
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from conftest import get_test_client
from sqlalchemy import text

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus  # noqa: E402
from app.models.payment_webhook_event import PaymentWebhookEvent  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import payment_gateways as gateways  # noqa: E402

postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="RLS et verrous : PostgreSQL")

URL = "/api/v1/parents/payments/webhook/cinetpay/"
PAYTECH_URL = "/api/v1/parents/payments/webhook/paytech/"
TOTAL = 150_000.0
HMAC_FIELDS = (
    "cpm_site_id", "cpm_trans_id", "cpm_trans_date", "cpm_amount", "cpm_currency", "signature",
    "payment_method", "cel_phone_num", "cpm_phone_prefixe", "cpm_language", "cpm_version",
    "cpm_payment_config", "cpm_page_action", "cpm_custom", "cpm_designation", "cpm_error_message",
)


def _check(code="00", status="ACCEPTED", amount="150000", currency="GNF", http=200, **extra):
    body = {"code": code, "message": "SUCCES",
            "data": {"amount": amount, "currency": currency, "status": status, **extra}}
    return httpx.Response(http, json=body, request=httpx.Request("POST", gateways.CinetPayGateway.CHECK_URL))


@pytest.fixture
def api(monkeypatch):
    """API CinetPay simulée : `api.answer` est une réponse ou une exception."""
    class Api:
        answer = _check()
        calls: list = []

    Api.calls = []

    def _post(url, **kwargs):
        Api.calls.append((url, kwargs.get("json")))
        if isinstance(Api.answer, Exception):
            raise Api.answer
        return Api.answer

    monkeypatch.setattr(gateways.httpx, "post", _post)
    return Api


def _school(settings=None, invoice_status=InvoiceStatus.PENDING, paid=0.0):
    tid, sid, iid = (str(uuid.uuid4()) for _ in range(3))
    settings = settings or {"cinetPayApiKey": "k", "cinetPaySiteId": "445160"}
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École CinetPay", slug=f"cp-{tid[:12]}", type="primary", country="GN",
                      is_active=True, settings=settings))
        db.flush()
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"CP-{tid[:12]}", first_name="Aïcha",
                       last_name="Sow", date_of_birth=date(2012, 1, 1), gender=Gender.FEMALE,
                       status=StudentStatus.ACTIVE))
        db.flush()
        db.add(Invoice(id=iid, tenant_id=tid, student_id=sid, invoice_number=f"CP-{tid[:12]}",
                       issue_date=date.today(), due_date=date.today(), subtotal=TOTAL, total_amount=TOTAL,
                       paid_amount=paid, status=invoice_status))
        db.commit()
    return {"tid": tid, "sid": sid, "iid": iid}


@pytest.fixture
def ctx():
    return _school()


def _pending(ctx, amount=TOTAL):
    ref = f"CP-{uuid.uuid4().hex[:16].upper()}"
    with SessionLocal() as db:
        db.add(Payment(id=str(uuid.uuid4()), tenant_id=ctx["tid"], student_id=ctx["sid"], invoice_id=ctx["iid"],
                       amount=amount, currency="GNF", payment_date=date.today(),
                       payment_method=PaymentMethod.MOBILE_MONEY, status=PaymentStatus.PENDING, reference=ref))
        db.commit()
    return ref


def _notification(ref, **over):
    """Notification au format documenté : aucun statut de paiement."""
    payload = {f: "" for f in HMAC_FIELDS}
    payload.update({"cpm_site_id": "445160", "cpm_trans_id": ref, "cpm_trans_date": "2026-11-30 10:00:00",
                    "cpm_amount": "150000", "cpm_currency": "GNF", "payment_method": "OM",
                    "cpm_error_message": "SUCCES"})
    return {**payload, **over}


def _token(payload, secret):
    return hmac.new(secret.encode(), "".join(payload[f] for f in HMAC_FIELDS).encode(), hashlib.sha256).hexdigest()


def _state(ctx, ref):
    with SessionLocal() as db:
        inv = db.query(Invoice).filter(Invoice.id == ctx["iid"]).one()
        pay = db.query(Payment).filter(Payment.reference == ref).one()
        return float(inv.paid_amount), inv.status.value, pay.status.value


def _last_event(ref):
    with SessionLocal() as db:
        return (db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.transaction_id == ref)
                .order_by(PaymentWebhookEvent.created_at.desc()).first())


@postgres_only
class TestConfirmation:
    def test_real_format_notification_credits_the_invoice(self, api, ctx):
        ref = _pending(ctx)
        assert client.post(URL, data=_notification(ref)).status_code == 200
        assert _state(ctx, ref) == (TOTAL, "PAID", "COMPLETED")
        assert api.calls == [(gateways.CinetPayGateway.CHECK_URL,
                              {"apikey": "k", "site_id": "445160", "transaction_id": ref})]

    def test_replay_credits_once(self, api, ctx):
        ref = _pending(ctx, 50_000)
        api.answer = _check(amount="50000")
        for _ in range(3):
            assert client.post(URL, data=_notification(ref)).status_code == 200
        assert _state(ctx, ref) == (50_000, "PARTIAL", "COMPLETED")

    def test_claimed_success_is_ignored_when_check_refuses(self, api, ctx):
        ref = _pending(ctx)
        api.answer = _check(code="627", status="REFUSED")
        resp = client.post(URL, json=_notification(ref, cpm_result="00", cpm_trans_status="ACCEPTED"))
        assert resp.status_code == 200
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")

    @pytest.mark.parametrize("amount", ["100", "", None, "abc", "NaN", "Infinity"])
    def test_amount_comes_from_check_not_from_the_body(self, api, ctx, amount):
        ref = _pending(ctx)
        api.answer = _check(amount=amount)
        client.post(URL, data=_notification(ref, cpm_amount="150000"))
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")

    def test_forged_body_amount_does_not_matter(self, api, ctx):
        ref = _pending(ctx)
        client.post(URL, data=_notification(ref, cpm_amount="999999"))
        assert _state(ctx, ref) == (TOTAL, "PAID", "COMPLETED")

    @pytest.mark.parametrize("currency", ["XOF", "", None])
    def test_other_currency_is_not_credited(self, api, ctx, currency):
        ref = _pending(ctx)
        api.answer = _check(currency=currency)
        client.post(URL, data=_notification(ref))
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")
        assert _last_event(ref).outcome == "rejected"

    @pytest.mark.parametrize("code,status", [
        ("662", "WAITING_FOR_CUSTOMER"), ("623", "WAITING_CUSTOMER_TO_VALIDATE"), ("663", ""),
        ("00", "WAITING_FOR_CUSTOMER"),
    ])
    def test_waiting_payment_stays_pending_then_succeeds(self, api, ctx, code, status):
        ref = _pending(ctx)
        api.answer = _check(code=code, status=status)
        assert client.post(URL, data=_notification(ref)).status_code == 200
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")
        api.answer = _check()
        client.post(URL, data=_notification(ref))
        assert _state(ctx, ref) == (TOTAL, "PAID", "COMPLETED")


@postgres_only
class TestTemporaryFailure:
    """Vérification impossible : 503 (nouvel essai), jamais un accusé définitif."""

    @pytest.mark.parametrize("answer", [
        httpx.ConnectTimeout("timeout"),
        httpx.Response(502, text="Bad gateway"),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=["inattendu"]),
        httpx.Response(200, json={"code": "00", "data": None}),
        _check(code="609", status=""),
    ], ids=["timeout", "502", "html", "liste", "sans-data", "identifiants"])
    def test_unverifiable_payment_can_be_retried(self, api, ctx, answer):
        ref = _pending(ctx)
        api.answer = answer
        assert client.post(URL, data=_notification(ref)).status_code == 503
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")
        assert _last_event(ref).outcome == "error"

        api.answer = _check()
        assert client.post(URL, data=_notification(ref)).status_code == 200
        assert _state(ctx, ref) == (TOTAL, "PAID", "COMPLETED")

    def test_check_does_not_block_the_event_loop(self, ctx, monkeypatch):
        """/health/live répond pendant qu'une vérification est lente."""
        import asyncio

        from app.main import app

        ref = _pending(ctx)

        def _slow(url, **kwargs):
            time.sleep(1.5)
            return _check()

        monkeypatch.setattr(gateways.httpx, "post", _slow)

        async def _run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
                started = time.monotonic()
                slow = asyncio.create_task(c.post(URL, data=_notification(ref)))
                await asyncio.sleep(0.3)  # si la boucle est bloquée, ce réveil est retardé
                await c.get("/health/live")
                elapsed = time.monotonic() - started
                return (await slow).status_code, elapsed

        code, elapsed = asyncio.run(_run())
        assert code == 200
        assert elapsed < 1.2


@postgres_only
class TestHmacToken:
    SECRET = "cle-secrete-de-test"

    def _ctx(self):
        return _school({"cinetPayApiKey": "k", "cinetPaySiteId": "445160", "cinetPaySecretKey": self.SECRET})

    def test_valid_token_is_accepted(self, api):
        ctx = self._ctx()
        ref = _pending(ctx)
        payload = _notification(ref)
        client.post(URL, data=payload, headers={"x-token": _token(payload, self.SECRET)})
        assert _state(ctx, ref) == (TOTAL, "PAID", "COMPLETED")

    @pytest.mark.parametrize("token", [None, "", "0" * 64, "é"])
    def test_missing_or_wrong_token_is_refused_before_any_call(self, api, token):
        ctx = self._ctx()
        ref = _pending(ctx)
        headers = {} if token is None else {"x-token": token.encode("latin-1")}
        assert client.post(URL, data=_notification(ref), headers=headers).status_code == 200
        assert _state(ctx, ref) == (0.0, "PENDING", "PENDING")
        assert api.calls == []
        assert _last_event(ref).outcome == "rejected"

    def test_secret_is_hidden_from_accounts_without_settings_write(self):
        from app.api.v1.endpoints.core.tenants import _settings_visible_to

        raw = {"cinetPaySecretKey": self.SECRET}
        assert _settings_visible_to({"roles": ["PARENT"]}, raw) == {}
        assert _settings_visible_to({"roles": ["TENANT_ADMIN"]}, raw) == raw


@postgres_only
class TestInvoiceCeiling:
    def test_second_payment_beyond_the_total_is_left_for_review(self, api, ctx):
        first, second = _pending(ctx), _pending(ctx)
        client.post(URL, data=_notification(first))
        assert client.post(URL, data=_notification(second)).status_code == 200
        assert _state(ctx, first) == (TOTAL, "PAID", "COMPLETED")
        assert _state(ctx, second) == (TOTAL, "PAID", "PENDING")
        event = _last_event(second)
        assert event.outcome == "rejected" and "solde" in event.reason

    def test_cancelled_invoice_is_not_credited(self, api):
        ctx = _school(invoice_status=InvoiceStatus.CANCELLED)
        ref = _pending(ctx)
        client.post(URL, data=_notification(ref))
        assert _state(ctx, ref) == (0.0, "CANCELLED", "PENDING")
        assert _last_event(ref).outcome == "rejected"

    def test_concurrent_payments_never_exceed_the_total(self, api, ctx):
        refs = [_pending(ctx) for _ in range(4)]
        barrier = threading.Barrier(4)

        def _send(ref):
            barrier.wait(timeout=10)
            client.post(URL, data=_notification(ref))

        threads = [threading.Thread(target=_send, args=(r,)) for r in refs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        states = [_state(ctx, r) for r in refs]
        assert {s[0] for s in states} == {TOTAL}
        assert sorted(s[2] for s in states) == ["COMPLETED", "PENDING", "PENDING", "PENDING"]

    def test_paytech_obeys_the_same_ceiling(self):
        ctx = _school({"paytechApiKey": "k", "paytechSecretKey": "s"}, InvoiceStatus.PARTIAL, paid=100_000)
        ref = _pending(ctx, 60_000)
        sign = hmac.new(b"s", f"60000|{ref}|k".encode(), hashlib.sha256).hexdigest()
        client.post(PAYTECH_URL, json={"type_event": "sale_complete", "ref_command": ref,
                                       "item_price": "60000", "hmac_compute": sign})
        assert _state(ctx, ref) == (100_000, "PARTIAL", "PENDING")
        assert _last_event(ref).outcome == "rejected"


@postgres_only
class TestManualPayment:
    """Encaissement saisi par le personnel depuis l'ouverture du paiement en
    ligne : ce pourrait être le même argent, jamais crédité deux fois."""

    @pytest.fixture(autouse=True)
    def alerts(self, monkeypatch):
        from app.api.v1.endpoints.operational import parents

        sent = []
        monkeypatch.setattr(parents, "_send_webhook_rejection_alert", lambda *a: sent.append(a))
        return sent

    @pytest.fixture(params=["cinetpay", "paytech"])
    def gateway(self, request, api):
        api.answer = _check(amount="50000")
        return request.param

    def _school(self):
        return _school({"cinetPayApiKey": "k", "cinetPaySiteId": "445160", "paytechApiKey": "k",
                        "paytechSecretKey": "s"}, InvoiceStatus.PARTIAL, paid=50_000)

    def _online(self, ctx, gateway):
        prefix = "CP-" if gateway == "cinetpay" else "PT-"
        return self._payment(ctx, prefix + uuid.uuid4().hex[:16].upper(), PaymentMethod.MOBILE_MONEY,
                             PaymentStatus.PENDING, hours=-1)

    def _payment(self, ctx, ref=None, method=PaymentMethod.CASH, status=PaymentStatus.COMPLETED, hours=0):
        ref = ref or f"REC-{uuid.uuid4().hex[:8]}"
        with SessionLocal() as db:
            db.add(Payment(id=str(uuid.uuid4()), tenant_id=ctx["tid"], student_id=ctx["sid"], invoice_id=ctx["iid"],
                           amount=50_000, currency="GNF", payment_date=date.today(), payment_method=method,
                           status=status, reference=ref,
                           created_at=datetime.now(timezone.utc) + timedelta(hours=hours)))
            db.commit()
        return ref

    def _notify(self, gateway, ref):
        if gateway == "cinetpay":
            return client.post(URL, data=_notification(ref))
        sign = hmac.new(b"s", f"50000|{ref}|k".encode(), hashlib.sha256).hexdigest()
        return client.post(PAYTECH_URL, json={"type_event": "sale_complete", "ref_command": ref,
                                              "item_price": "50000", "hmac_compute": sign})

    @pytest.mark.parametrize("method", [PaymentMethod.CASH, PaymentMethod.MOBILE_MONEY])
    def test_manual_payment_since_then_blocks_and_alerts_once(self, gateway, method, alerts):
        ctx = self._school()
        ref = self._online(ctx, gateway)
        self._payment(ctx, method=method)
        for _ in range(3):
            assert self._notify(gateway, ref).status_code == 200
        assert _state(ctx, ref) == (50_000, "PARTIAL", "PENDING")
        assert len(alerts) == 1
        with SessionLocal() as db:
            reasons = [e.reason for e in db.query(PaymentWebhookEvent).filter(
                PaymentWebhookEvent.transaction_id == ref, PaymentWebhookEvent.outcome == "rejected")]
        # Même préfixe que la relance (LOT-05), qui ne relit plus ce paiement.
        assert len(reasons) == 1 and reasons[0].startswith("paiement encaissé non imputé : un encaissement")

    @pytest.mark.parametrize("other", [
        {"hours": -5}, {"status": PaymentStatus.PENDING},
        {"ref": "CP-", "method": PaymentMethod.MOBILE_MONEY}, {"ref": "PT-", "method": PaymentMethod.MOBILE_MONEY},
    ], ids=["avant", "en-attente", "cinetpay", "paytech"])
    def test_other_payments_do_not_block(self, gateway, other, alerts):
        ctx = self._school()
        ref = self._online(ctx, gateway)
        if "ref" in other:
            other = {**other, "ref": other["ref"] + uuid.uuid4().hex[:16].upper()}
        self._payment(ctx, **other)
        self._notify(gateway, ref)
        assert _state(ctx, ref) == (100_000, "PARTIAL", "COMPLETED") and alerts == []

    def test_payment_on_another_invoice_does_not_block(self, gateway):
        ctx, other = self._school(), self._school()
        ref = self._online(ctx, gateway)
        self._payment(other)
        self._notify(gateway, ref)
        assert _state(ctx, ref) == (100_000, "PARTIAL", "COMPLETED")

    def test_replay_after_credit_is_not_an_alert(self, gateway, alerts):
        """Encaissement saisi APRÈS le crédit en ligne : situation normale."""
        ctx = self._school()
        ref = self._online(ctx, gateway)
        self._notify(gateway, ref)
        self._payment(ctx)
        self._notify(gateway, ref)
        assert _state(ctx, ref) == (100_000, "PARTIAL", "COMPLETED") and alerts == []

    def test_manual_payment_in_progress_is_waited_for(self, gateway):
        """Saisie non encore validée : la notification attend la facture."""
        ctx = self._school()
        ref = self._online(ctx, gateway)
        worker = threading.Thread(target=self._notify, args=(gateway, ref))
        with SessionLocal() as db:
            db.execute(text("UPDATE invoices SET updated_at = now() WHERE id = :i"), {"i": ctx["iid"]})
            worker.start()
            worker.join(timeout=2)
            waiting = worker.is_alive()
            db.add(Payment(id=str(uuid.uuid4()), tenant_id=ctx["tid"], student_id=ctx["sid"], invoice_id=ctx["iid"],
                           amount=50_000, currency="GNF", payment_date=date.today(),
                           payment_method=PaymentMethod.CASH, status=PaymentStatus.COMPLETED,
                           reference=f"REC-{uuid.uuid4().hex[:8]}"))
            db.commit()
        worker.join(timeout=30)
        assert waiting and not worker.is_alive()
        assert _state(ctx, ref) == (50_000, "PARTIAL", "PENDING")


@postgres_only
class TestIsolation:
    def test_credentials_are_those_of_the_owning_school(self, api):
        owner = _school({"cinetPayApiKey": "owner-key", "cinetPaySiteId": "1"})
        other = _school({"cinetPayApiKey": "other-key", "cinetPaySiteId": "2"})
        ref = _pending(owner)
        client.post(URL, data=_notification(ref, cpm_site_id="2"))
        assert api.calls[0][1]["apikey"] == "owner-key"
        with SessionLocal() as db:
            assert db.query(Invoice).filter(Invoice.id == other["iid"]).one().paid_amount == 0.0


class TestPayloadRobustness:
    @pytest.mark.parametrize("url", [URL, PAYTECH_URL])
    @pytest.mark.parametrize("body", ["[]", '"x"', "1", "null", '{"cpm_trans_id": {"a": 1}, "ref_command": [1]}'])
    @postgres_only
    def test_unexpected_json_is_ignored(self, url, body):
        resp = client.post(url, content=body, headers={"Content-Type": "application/json"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "ignored"

    @pytest.mark.parametrize("gateway", [
        gateways.CinetPayGateway("k", "s"), gateways.PayTechGateway("k", "s"),
    ], ids=["cinetpay", "paytech"])
    def test_fractional_amount_is_refused_before_calling_the_operator(self, api, gateway):
        """Arrondi silencieux : le montant débité n'égalerait jamais le paiement attendu."""
        result = gateway.initiate(amount=1000.4, currency="GNF", invoice_id="i", invoice_number="n",
                                  student_name="", tenant_name="", return_url="", notify_url="")
        assert result.success is False
        assert api.calls == []
