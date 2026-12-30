"""Vérification chez l'opérateur d'une initiation ancienne (#676, étape 2).

PostgreSQL réel, opérateurs simulés : ces tests ne remplacent pas la recette en
sandbox. Invariant : seule une réponse définitive de l'opérateur libère la
facture ; tout le reste (en attente, panne, introuvable, inconnu) la garde bloquée.
"""
import asyncio
import threading

import httpx
import pytest
from sqlalchemy import text

from test_mobile_money_initiation import (  # noqa: F401
    CINETPAY, INTENT_URL, PAYTECH, TOTAL, _age, _as, _concurrently, _initiations, _intent, _invoice, _payments,
    _paytech_ipn, _release, _release_audits, _school, client, PAYTECH_WEBHOOK,
)

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.payment import PaymentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import mobile_money_verification as verification  # noqa: E402
from app.services import payment_gateways as gateways  # noqa: E402
from app.workers import tasks  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Verrous et RLS : PostgreSQL")

WAVE = {"mobileMoneyGateway": "WAVE", "waveApiKey": "synthetic-wave", "waveWebhookSecret": "synthetic-secret"}
ORANGE = {"mobileMoneyGateway": "ORANGE_MONEY", "orangeMoneyClientId": "synthetic-id",
          "orangeMoneyClientSecret": "synthetic-secret", "orangeMoneyMerchantKey": "synthetic-merchant",
          "orangeMoneyCountry": "gn"}
CONF = {"cinetpay": CINETPAY, "wave": WAVE, "orange_money": ORANGE}


class Operators:
    """`state` : paid | refused | pending | down | unknown. Compte initiations et vérifications."""

    def __init__(self):
        self.state = "pending"
        self.accept = True
        self.amount = str(int(TOTAL))
        self.calls, self.checks, self.expired = [], [], []
        self.sessions: dict[str, dict] = {}
        self.on_expire = "expired"  # expired | paid | processing | error
        self.lock = threading.Lock()

    def _start(self, reference, response):
        with self.lock:
            self.calls.append(reference)
        if not self.accept:
            raise httpx.ReadTimeout("simulated timeout")
        return response

    def _check(self, reference):
        with self.lock:
            self.checks.append(reference)
        if self.state == "down":
            raise httpx.ConnectError("simulated outage")

    def post(self, url, json=None, **kwargs):
        if url == gateways.CinetPayGateway.API_URL:
            ref = json["transaction_id"]
            return self._start(ref, httpx.Response(200, json={"code": "201", "data": {
                "payment_url": f"https://checkout.invalid/{ref}", "payment_token": "T"}}))
        if url == gateways.CinetPayGateway.CHECK_URL:
            self._check(json["transaction_id"])
            code, status = {"paid": ("00", "ACCEPTED"), "refused": ("627", "CANCELLED"),
                            "pending": ("662", "WAITING_FOR_CUSTOMER"), "unknown": ("600", "")}[self.state]
            return httpx.Response(200, json={"code": code, "data": {
                "amount": self.amount, "currency": "GNF", "status": status}})
        if url == gateways.PayTechGateway.API_URL:
            return self._start(json["ref_command"], httpx.Response(200, json={"success": 1, "token": "PT"}))
        if url == gateways.OrangeMoneyGateway.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "synthetic", "expires_in": 3600})
        if url.endswith("/v1/webpayment"):
            ref = json["order_id"]
            return self._start(ref, httpx.Response(201, json={
                "status": 201, "pay_token": f"pay-{ref}", "payment_url": f"https://webpayment.invalid/{ref}"}))
        if url.endswith("/v1/transactionstatus"):
            self._check(json["order_id"])
            assert json["pay_token"] == f"pay-{json['order_id']}"
            return httpx.Response(200, json={"status": {
                "paid": "SUCCESS", "refused": "EXPIRED", "pending": "PENDING", "unknown": "?"}[self.state]})
        if url == gateways.WaveGateway.API_URL:
            ref = json["client_reference"]
            with self.lock:
                self.sessions[f"cos-{ref}"] = {
                    "id": f"cos-{ref}", "client_reference": ref, "amount": json["amount"], "currency": "GNF",
                    "checkout_status": "open", "payment_status": None}
            return self._start(ref, httpx.Response(200, json={
                "id": f"cos-{ref}", "wave_launch_url": f"https://pay.wave.invalid/{ref}"}))
        assert url.startswith(gateways.WaveGateway.API_URL) and url.endswith("/expire"), url
        with self.lock:
            session = self.sessions[url.split("/")[-2]]
            self.expired.append(session["id"])
            if self.on_expire == "error":
                return httpx.Response(500)
            if self.on_expire == "paid" or session["checkout_status"] != "open":
                if self.on_expire == "paid":
                    session.update(checkout_status="complete", payment_status="succeeded")
                return httpx.Response(409, json={"code": "checkout-session-closed"})
            session.update(checkout_status="expired",
                           payment_status="processing" if self.on_expire == "processing" else None)
            return httpx.Response(200)

    def get(self, url, params=None, **kwargs):
        with self.lock:
            sessions = [dict(s) for s in self.sessions.values()]
        reference = (params or {}).get("client_reference") or url.rsplit("cos-", 1)[-1]
        self._check(reference)
        found = [s for s in sessions if s["client_reference"] == reference]
        for s in found:
            if self.state == "paid":
                s.update(checkout_status="complete", payment_status="succeeded", amount=self.amount)
            elif self.state == "refused":
                s.update(checkout_status="expired", payment_status="cancelled")
        if self.state == "unknown":
            found = []
        if url.endswith("/search"):
            return httpx.Response(200, json={"result": found})
        return httpx.Response(200, json=found[0]) if found else httpx.Response(404, json={"code": "not-found"})


@pytest.fixture
def ops(monkeypatch):
    from app.api.v1.endpoints.finance.payments import limiter

    operators = Operators()
    monkeypatch.setattr(gateways.httpx, "post", operators.post)
    monkeypatch.setattr(gateways.httpx, "get", operators.get)
    monkeypatch.setattr(settings, "WAVE_ENABLED", True)
    monkeypatch.setattr(settings, "ORANGE_MONEY_ENV", "test")
    monkeypatch.setattr(settings, "ALERT_EMAIL", "")
    gateways.OrangeMoneyGateway._token_cache.clear()
    previous = limiter.enabled
    limiter.enabled = False
    yield operators
    limiter.enabled = previous
    app.dependency_overrides.pop(get_current_user, None)


def _old(conf, **extra):
    """Initiation ouverte normalement il y a 31 minutes."""
    school = _school({**conf, **extra})
    headers = _as(school)
    response = _intent(school, headers)
    assert response.status_code == 200, response.text
    _age(school, minutes=31)
    return school, headers, _initiations(school)[0]


def _state(response):
    return response.status_code, response.headers.get("X-Payment-Initiation-Status")


@pytest.mark.parametrize("provider", list(CONF))
class TestNewRequestOnABlockedInvoice:
    def test_recent_initiation_is_not_checked(self, ops, provider):
        school = _school(CONF[provider])
        headers = _as(school)
        assert _intent(school, headers).status_code == _intent(school, headers).status_code == 200
        assert ops.checks == [] and len(ops.calls) == 1

    def test_paid_is_credited_and_never_paid_twice(self, ops, provider):
        school, headers, row = _old(CONF[provider])
        ops.state = "paid"
        assert _state(_intent(school, headers)) == (409, "CONFIRMED")
        assert float(_invoice(school).paid_amount) == TOTAL
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]
        assert _intent(school, headers).status_code == 400  # facture soldée
        assert ops.calls == [row.transaction_id]

    def test_definitive_refusal_frees_the_invoice(self, ops, provider):
        school, headers, row = _old(CONF[provider])
        ops.state = "refused"
        assert _intent(school, headers).status_code == 200
        assert sorted(r.status for r in _initiations(school)) == ["EXPIRED", "INITIATED"]
        assert len(ops.calls) == 2
        # Le premier paiement reste rapprochable si une confirmation arrivait malgré tout.
        assert {p.status for p in _payments(school)} == {PaymentStatus.PENDING}

    @pytest.mark.parametrize("state", ["pending", "down", "unknown"])
    def test_anything_else_keeps_it_blocked(self, ops, provider, state):
        school, headers, row = _old(CONF[provider])
        ops.state, ops.on_expire = state, "processing"
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert ops.calls == [row.transaction_id] and ops.checks
        assert [r.status for r in _initiations(school)] == ["INITIATED"]
        assert float(_invoice(school).paid_amount) == 0

    def test_twenty_simultaneous_requests_after_payment(self, ops, provider):
        school, headers, row = _old(CONF[provider])
        ops.state = "paid"
        results = _concurrently(lambda i: _intent(school, headers), 20)
        assert {r.status_code for r in results} <= {400, 409}, {r.text for r in results}
        assert float(_invoice(school).paid_amount) == TOTAL and ops.calls == [row.transaction_id]

    def test_twenty_simultaneous_requests_after_refusal(self, ops, provider):
        school, headers, row = _old(CONF[provider])
        ops.state = "refused"
        results = _concurrently(lambda i: _intent(school, headers), 20)
        assert {r.status_code for r in results} <= {200, 409}, {r.text for r in results}
        assert len(ops.calls) == 2 and len(_initiations(school)) == 2  # une seule nouvelle page


class TestLostAnswer:
    """L'opérateur n'a jamais répondu à la demande : aucune référence de sa part."""

    def _uncertain(self, ops, conf):
        school = _school(conf)
        headers = _as(school)
        ops.accept = False
        assert _intent(school, headers).status_code == 504
        ops.accept = True
        _age(school, minutes=31)
        return school, headers

    def test_wave_is_found_by_our_reference(self, ops):
        school, headers = self._uncertain(ops, WAVE)
        ops.state = "paid"
        assert _state(_intent(school, headers)) == (409, "CONFIRMED")
        assert float(_invoice(school).paid_amount) == TOTAL

    def test_wave_empty_search_is_not_a_proof(self, ops):
        school, headers = self._uncertain(ops, WAVE)
        ops.sessions.clear()
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert len(ops.calls) == 1

    def test_orange_without_pay_token_waits_for_the_school(self, ops):
        school, headers = self._uncertain(ops, ORANGE)
        ops.state = "refused"
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert ops.checks == []
        assert _release(school, headers).json()["released"] is True


class TestWavePage:
    def test_open_page_is_closed_before_a_new_one(self, ops):
        school, headers, row = _old(WAVE)
        assert _intent(school, headers).status_code == 200
        assert ops.expired == [f"cos-{row.transaction_id}"] and len(ops.calls) == 2

    def test_payment_completed_just_before_closing_is_credited(self, ops):
        school, headers, row = _old(WAVE)
        ops.on_expire = "paid"  # 409 : déjà payée
        assert _state(_intent(school, headers)) == (409, "CONFIRMED")
        assert float(_invoice(school).paid_amount) == TOTAL and len(ops.calls) == 1

    @pytest.mark.parametrize("outcome", ["processing", "error"])
    def test_unclear_closing_keeps_it_blocked(self, ops, outcome):
        school, headers, _ = _old(WAVE)
        ops.on_expire = outcome
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert len(ops.calls) == 1

    def test_disabled_platform_switch_makes_no_call(self, ops, monkeypatch):
        school, headers, row = _old(WAVE)
        monkeypatch.setattr(settings, "WAVE_ENABLED", False)
        assert verification.verify_initiation(
            SessionLocal(), tenant_id=school["tid"], initiation_id=str(row.id)) == verification.UNAVAILABLE
        assert ops.checks == []


class TestReleaseAsksTheOperatorFirst:
    def test_paid_is_credited_instead_of_released(self, ops):
        school, headers, row = _old(CINETPAY)
        ops.state = "paid"
        body = _release(school, headers, initiation=row.id).json()
        assert (body["released"], body["status"]) == (False, "CONFIRMED")
        assert float(_invoice(school).paid_amount) == TOTAL and _release_audits(school) == []

    @pytest.mark.parametrize("state", ["pending", "down"])
    def test_school_decides_when_the_operator_does_not(self, ops, state):
        school, headers, row = _old(CINETPAY)
        ops.state = state
        assert _release(school, headers, initiation=row.id).json()["released"] is True
        assert len(_release_audits(school)) == 1

    def test_collected_but_not_allocatable_is_announced_before_the_decision(self, ops):
        school, headers, row = _old(CINETPAY)
        ops.state, ops.amount = "paid", "1000"  # montant différent : jamais crédité
        url = "/api/v1/payments/initiations/"
        assert client.get(url, headers=headers).json()["items"][0]["collected"] is False
        assert _state(_release(school, headers, initiation=row.id)) == (409, "COLLECTED")
        assert client.get(url, headers=headers).json()["items"][0]["collected"] is True
        assert float(_invoice(school).paid_amount) == 0 and _release_audits(school) == []
        # Toujours bloquée en ligne ; l'opérateur n'est plus interrogé ni l'alerte répétée.
        checks = len(ops.checks)
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert len(ops.checks) == checks
        # Après régularisation, la décision revient à l'établissement.
        assert _release(school, headers, initiation=row.id).json()["released"] is True

    def test_paytech_is_never_called(self, ops):
        school, headers, row = _old(PAYTECH)
        assert _state(_intent(school, headers)) == (409, "TO_VERIFY")
        assert _release(school, headers, initiation=row.id).json()["released"] is True
        assert ops.checks == []


def test_amount_is_checked_again_under_the_invoice_lock(ops):
    """La facture est soldée entre la lecture de la demande et la réservation."""
    from app.services import mobile_money_initiation as mmi

    school = _school(PAYTECH)
    with SessionLocal() as db:
        db.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": school["tid"]})
        db.execute(text("UPDATE invoices SET paid_amount = total_amount WHERE id = :i"), {"i": school["iid"]})
        db.commit()
        with pytest.raises(Exception) as caught:
            mmi._reserve(db, tenant_id=school["tid"], user_id=school["uid"], invoice_id=school["iid"],
                         student_id=school["sid"], provider="paytech", amount=TOTAL, currency="GNF",
                         idempotency_key=None, request_hash="x", notes="x")
    assert caught.value.status_code == 409
    assert _initiations(school) == [] and _payments(school) == [] and ops.calls == []


class TestHourlyRun:
    @pytest.fixture(autouse=True)
    def _only_this_school(self, monkeypatch):
        from app.services import payment_reconciliation as recon

        self.schools = set()
        real = verification.enabled_tenants
        monkeypatch.setattr(verification, "enabled_tenants", lambda: [t for t in real() if t in self.schools])
        monkeypatch.setattr(recon, "enabled_tenants", lambda: [])
        yield
        # Les autres tests de la relance comptent les établissements qui l'ont activée.
        with SessionLocal() as db:
            for tenant in db.query(Tenant).filter(Tenant.id.in_(self.schools)):
                tenant.settings = {}
            db.commit()

    def _run(self, *schools):
        self.schools.update(s["tid"] for s in schools)
        return asyncio.run(tasks.reconcile_pending_payments({}))

    @pytest.mark.parametrize("flag", [None, False, "true", 1])
    def test_off_unless_exactly_true(self, ops, flag):
        school, _, _ = _old(CINETPAY, onlinePaymentReconciliation=flag)
        assert self._run(school) == {"tenants": 0} and ops.checks == []

    @pytest.mark.parametrize("provider", list(CONF))
    def test_credits_then_leaves_nothing_to_do(self, ops, provider):
        school, _, _ = _old(CONF[provider], onlinePaymentReconciliation=True)
        ops.state = "paid"
        assert self._run(school)["initiations"]["confirmed"] == 1
        self._run(school)
        assert float(_invoice(school).paid_amount) == TOTAL

    def test_one_school_in_error_does_not_stop_the_others(self, ops, monkeypatch):
        broken, _, _ = _old(CINETPAY, onlinePaymentReconciliation=True)
        school, _, _ = _old(CINETPAY, onlinePaymentReconciliation=True)
        real = verification._candidates
        monkeypatch.setattr(verification, "_candidates", lambda tid: 1 / 0 if tid == broken["tid"] else real(tid))
        ops.state = "refused"
        result = self._run(broken, school)["initiations"]
        assert (result["errors"], result["closed"]) == (1, 1)
        assert [r.status for r in _initiations(broken)] == ["INITIATED"]
        assert [r.status for r in _initiations(school)] == ["EXPIRED"]
