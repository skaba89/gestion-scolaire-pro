"""Wave et Orange Money en connexion directe : parcours complet sur PostgreSQL.

PostgreSQL réel (verrous, index unique partiel, RLS) ; opérateurs simulés
(``httpx.post`` remplacé), aucune requête ne sort. Vérifie, comme pour
CinetPay et PayTech (#698) :
- une seule initiation et un seul appel opérateur par facture, même sous
  20 demandes simultanées ;
- crédit uniquement sur notification signée (Wave) ou statut relu chez
  l'opérateur (Orange Money), jamais sur le corps reçu seul ;
- notification rejouée : un seul crédit ; signature, montant ou devise
  invalides : aucun crédit ;
- isolation : une notification signée avec le secret d'un autre
  établissement est refusée ; parcours sous rôle NOBYPASSRLS.
"""
import hashlib
import hmac
import json
import threading
import time
import uuid
from datetime import date, timedelta

import httpx
import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user, get_password_hash  # noqa: E402
from app.main import app  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentStatus  # noqa: E402
from app.models.payment_initiation import PaymentInitiation  # noqa: E402
from app.models.payment_webhook_event import PaymentWebhookEvent  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import payment_gateways as gateways  # noqa: E402

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Verrous, index unique partiel et RLS : PostgreSQL uniquement (job CI PostgreSQL).",
)

PARENT_URL = "/api/v1/parents/payments/create/"
INTENT_URL = "/api/v1/payments/intent/"
WAVE_HOOK = "/api/v1/parents/payments/webhook/wave/"
ORANGE_HOOK = "/api/v1/parents/payments/webhook/orange-money/"
TOTAL = 150_000.0


def _wave_settings():
    return {"waveApiKey": "synthetic-wave-key", "waveWebhookSecret": f"secret-{uuid.uuid4().hex}"}


ORANGE = {"orangeMoneyClientId": "synthetic-id", "orangeMoneyClientSecret": "synthetic-secret",
          "orangeMoneyMerchantKey": "synthetic-merchant", "orangeMoneyCountry": "gn"}


class Operators:
    """Wave et Orange simulés ; compte les appels d'initiation (thread-safe)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.wave_calls: list[dict] = []
        self.orange_calls: list[dict] = []
        self.orange_status = "SUCCESS"
        self.orange_status_calls: list[dict] = []
        self.delay = 0.0

    def post(self, url, json=None, **kwargs):
        if self.delay:
            time.sleep(self.delay)
        if url == gateways.WaveGateway.API_URL:
            with self.lock:
                self.wave_calls.append(json)
                n = len(self.wave_calls)
            return httpx.Response(200, json={"id": f"cos-{n}", "wave_launch_url": f"https://pay.wave.invalid/c/{n}"})
        if url == gateways.OrangeMoneyGateway.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "synthetic-token", "expires_in": 3600})
        if url.endswith("/v1/webpayment"):
            with self.lock:
                self.orange_calls.append(json)
                n = len(self.orange_calls)
            return httpx.Response(201, json={"status": 201, "pay_token": f"pay-token-{n}",
                                             "payment_url": f"https://webpayment.invalid/{n}",
                                             "notif_token": "synthetic-notif"})
        if url.endswith("/v1/transactionstatus"):
            with self.lock:
                self.orange_status_calls.append(json)
            if self.orange_status == "DOWN":
                raise httpx.ConnectError("simulated outage")
            return httpx.Response(200, json={"status": self.orange_status, "order_id": json["order_id"]})
        raise AssertionError(f"unexpected outbound call to {url}")

    def get(self, url, **kwargs):
        """Vérification Wave (#676) : opérateur injoignable, aucune requête ne sort."""
        assert url.startswith(gateways.WaveGateway.API_URL), url
        raise httpx.ConnectError("simulated outage")


@pytest.fixture
def operators(monkeypatch):
    from app.api.v1.endpoints.finance.payments import limiter

    ops = Operators()
    monkeypatch.setattr(gateways.httpx, "post", ops.post)
    monkeypatch.setattr(gateways.httpx, "get", ops.get)
    monkeypatch.setattr(settings, "WAVE_ENABLED", True)
    monkeypatch.setattr(settings, "ORANGE_MONEY_ENV", "test")
    gateways.OrangeMoneyGateway._token_cache.clear()
    previous = limiter.enabled
    limiter.enabled = False
    yield ops
    limiter.enabled = previous
    app.dependency_overrides.pop(get_current_user, None)


def _school(conf: dict, currency: str = "GNF") -> dict:
    tid, uid, pid, sid, iid = (str(uuid.uuid4()) for _ in range(5))
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Wave Orange", slug=f"wo-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings=conf))
        db.commit()
        for user_id, label in ((uid, "compta"), (pid, "parent")):
            db.add(User(id=user_id, tenant_id=tid, email=f"{label}.{tid[:8]}@ecole.invalid",
                        username=f"{label}.{tid[:8]}", first_name="Fictif", last_name=label,
                        password_hash=get_password_hash("Synthetic@2026"), is_active=True, is_verified=True))
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"WO-{uuid.uuid4().hex[:8]}",
                       first_name="Élève", last_name="Fictif", date_of_birth=date(2012, 1, 1),
                       gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.commit()
        db.add(ParentStudent(tenant_id=tid, parent_id=pid, student_id=sid, is_primary=True))
        db.add(Invoice(id=iid, tenant_id=tid, student_id=sid, invoice_number=f"WO-{uuid.uuid4().hex[:8]}",
                       issue_date=date.today(), due_date=date.today() + timedelta(days=30), subtotal=TOTAL,
                       total_amount=TOTAL, paid_amount=0.0, currency=currency, status=InvoiceStatus.PENDING))
        db.commit()
    return {"tid": tid, "uid": uid, "pid": pid, "sid": sid, "iid": iid, "conf": conf}


def _as(school: dict, role: str = "PARENT") -> dict:
    user_id = school["pid"] if role == "PARENT" else school["uid"]
    user = {"id": user_id, "roles": [role], "tenant_id": school["tid"], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user_id, "tenant_id": school["tid"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _pay(school: dict, method: str):
    return client.post(PARENT_URL, headers=_as(school),
                       json={"invoice_id": school["iid"], "amount": TOTAL, "method": method})


def _invoice(school) -> Invoice:
    with SessionLocal() as db:
        return db.query(Invoice).filter(Invoice.id == school["iid"]).one()


def _payments(school) -> list[Payment]:
    with SessionLocal() as db:
        return db.query(Payment).filter(Payment.invoice_id == school["iid"]).all()


def _initiations(school) -> list[PaymentInitiation]:
    with SessionLocal() as db:
        return db.query(PaymentInitiation).filter(PaymentInitiation.invoice_id == school["iid"]).all()


def _events(ref: str) -> list[PaymentWebhookEvent]:
    with SessionLocal() as db:
        return db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.transaction_id == ref).all()


def _concurrently(fn, n: int) -> list:
    barrier, results = threading.Barrier(n), [None] * n

    def run(i):
        barrier.wait(timeout=30)
        results[i] = fn(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not any(t.is_alive() for t in threads)
    return results


def _wave_event(ref: str, *, amount="150000", currency="GNF", kind="checkout.session.completed",
                status="succeeded") -> bytes:
    return json.dumps({"id": f"EV_{uuid.uuid4().hex[:8]}", "type": kind, "data": {
        "id": "cos-1", "client_reference": ref, "amount": amount, "currency": currency,
        "checkout_status": "complete", "payment_status": status}}).encode()


def _wave_post(body: bytes, secret: str):
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + body, hashlib.sha256).hexdigest()
    return client.post(WAVE_HOOK, content=body,
                       headers={"Content-Type": "application/json", "Wave-Signature": f"t={ts},v1={sig}"})


# ─── Wave ─────────────────────────────────────────────────────────────────────

class TestWaveFlow:
    def test_parent_pays_and_signed_webhook_credits_once(self, operators):
        school = _school(_wave_settings())
        response = _pay(school, "WAVE")
        assert response.status_code == 201, response.text
        ref = response.json()["reference"]
        assert ref.startswith("WV-") and response.json()["url"].startswith("https://pay.wave.invalid/")
        assert len(operators.wave_calls) == 1 and operators.wave_calls[0]["client_reference"] == ref
        [initiation] = _initiations(school)
        assert initiation.provider == "wave" and initiation.status == "INITIATED"
        assert initiation.gateway_ref == "cos-1"

        secret = school["conf"]["waveWebhookSecret"]
        assert _wave_post(_wave_event(ref), secret).json() == {"status": "ok"}
        assert _wave_post(_wave_event(ref), secret).status_code == 200  # rejouée
        invoice = _invoice(school)
        assert float(invoice.paid_amount) == TOTAL and invoice.status == InvoiceStatus.PAID
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]
        assert [e.outcome for e in _events(ref)].count("confirmed") == 1

    @pytest.mark.parametrize("case", ["bad_signature", "amount", "currency", "failed_event", "other_school_secret"])
    def test_webhook_never_credits_on_invalid_notification(self, operators, case):
        school = _school(_wave_settings())
        ref = _pay(school, "WAVE").json()["reference"]
        secret = school["conf"]["waveWebhookSecret"]
        if case == "bad_signature":
            _wave_post(_wave_event(ref), "not-the-secret")
        elif case == "amount":
            _wave_post(_wave_event(ref, amount="1000"), secret)
        elif case == "currency":
            _wave_post(_wave_event(ref, currency="XOF"), secret)
        elif case == "failed_event":
            _wave_post(_wave_event(ref, kind="checkout.session.payment_failed", status="failed"), secret)
        else:
            other = _school(_wave_settings())
            _wave_post(_wave_event(ref), other["conf"]["waveWebhookSecret"])
        invoice = _invoice(school)
        assert float(invoice.paid_amount or 0) == 0 and invoice.status == InvoiceStatus.PENDING
        assert [p.status for p in _payments(school)] == [PaymentStatus.PENDING]

    def test_two_successive_wave_payments_on_one_invoice(self, operators):
        """Une initiation dont le paiement est confirmé est close : la demande
        suivante (reste à payer) ouvre une nouvelle initiation au lieu de
        renvoyer l'ancien lien, déjà payé (défaut commun à tous les opérateurs
        depuis #698)."""
        school = _school(_wave_settings())
        secret = school["conf"]["waveWebhookSecret"]
        headers = _as(school)
        for _ in range(2):
            ref = client.post(PARENT_URL, headers=headers, json={
                "invoice_id": school["iid"], "amount": TOTAL / 2, "method": "WAVE"}).json()["reference"]
            assert _wave_post(_wave_event(ref, amount=str(int(TOTAL / 2))), secret).json() == {"status": "ok"}
        invoice = _invoice(school)
        assert float(invoice.paid_amount) == TOTAL and invoice.status == InvoiceStatus.PAID

    def test_late_confirmation_after_another_wave_payment_is_credited(self, operators):
        """Paiement Wave abandonné puis débloqué par l'établissement (le délai
        seul ne suffit pas, #676), second paiement Wave confirmé, puis confirmation tardive du premier : le second (référence WV-…) n'est
        pas pris pour une saisie manuelle, le premier est crédité."""
        from datetime import datetime, timezone

        school = _school(_wave_settings())
        secret = school["conf"]["waveWebhookSecret"]
        headers = _as(school)
        body = {"invoice_id": school["iid"], "amount": TOTAL / 2, "method": "WAVE"}
        first = client.post(PARENT_URL, headers=headers, json=body).json()["reference"]
        with SessionLocal() as db:
            db.query(PaymentInitiation).filter(PaymentInitiation.transaction_id == first).update(
                {"created_at": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)})
            db.commit()
        blocked = client.post(PARENT_URL, headers=headers, json=body)
        assert blocked.status_code == 409 and len(operators.wave_calls) == 1
        released = client.post(f"/api/v1/payments/initiations/{_initiations(school)[0].id}/release/",
                               headers=_as(school, "ACCOUNTANT"), json={"reason": "vérifié, aucun débit"})
        assert released.json()["released"] is True, released.text
        second = client.post(PARENT_URL, headers=_as(school), json=body).json()["reference"]
        assert second != first
        half = str(int(TOTAL / 2))
        assert _wave_post(_wave_event(second, amount=half), secret).json() == {"status": "ok"}
        assert _wave_post(_wave_event(first, amount=half), secret).json() == {"status": "ok"}
        invoice = _invoice(school)
        assert float(invoice.paid_amount) == TOTAL and invoice.status == InvoiceStatus.PAID

    def test_concurrent_signed_webhooks_credit_once(self, operators):
        school = _school(_wave_settings())
        ref = _pay(school, "WAVE").json()["reference"]
        secret = school["conf"]["waveWebhookSecret"]
        _concurrently(lambda i: _wave_post(_wave_event(ref), secret), 10)
        assert float(_invoice(school).paid_amount) == TOTAL
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]

    def test_twenty_simultaneous_initiations_one_operator_call(self, operators):
        school = _school(_wave_settings())
        headers = _as(school)
        operators.delay = 0.3
        body = {"invoice_id": school["iid"], "amount": TOTAL, "method": "WAVE"}
        results = _concurrently(lambda i: client.post(PARENT_URL, json=body, headers=headers), 20)
        assert {r.status_code for r in results} <= {201, 409}, [r.text for r in results][:3]
        assert len(operators.wave_calls) == 1
        assert len(_initiations(school)) == 1 and len(_payments(school)) == 1

    def test_parent_returns_to_the_app_not_to_an_authenticated_api_route(self, operators, monkeypatch):
        """Retour navigateur après paiement : page Factures du parent dans
        l'application. L'ancienne route API exigeait un jeton (401)."""
        monkeypatch.setattr(settings, "FRONTEND_URL", "https://ecole.example.invalid/")
        school = _school(_wave_settings())
        assert _pay(school, "WAVE").status_code == 201
        with SessionLocal() as db:
            slug = db.query(Tenant.slug).filter(Tenant.id == school["tid"]).scalar()
        expected = (f"https://ecole.example.invalid/{slug}/parent/invoices"
                    f"?payment=processing&invoice_id={school['iid']}")
        call = operators.wave_calls[0]
        assert call["success_url"] == expected and call["error_url"] == expected

        orange = _school(ORANGE)
        assert _pay(orange, "ORANGE_MONEY").status_code == 201
        assert "/parent/invoices?payment=processing" in operators.orange_calls[0]["return_url"]
        assert "/api/" not in operators.orange_calls[0]["return_url"]

    def test_wave_disabled_on_platform_is_refused_without_call(self, operators, monkeypatch):
        monkeypatch.setattr(settings, "WAVE_ENABLED", False)
        school = _school(_wave_settings())
        assert _pay(school, "WAVE").status_code == 400
        assert operators.wave_calls == [] and _payments(school) == []


# ─── Orange Money ─────────────────────────────────────────────────────────────

class TestOrangeMoneyFlow:
    def test_staff_intent_then_notification_credits_after_status_check(self, operators):
        school = _school(ORANGE)
        headers = _as(school, "ACCOUNTANT")
        response = client.post(f"{INTENT_URL}?amount={TOTAL}&method=ORANGE_MONEY&invoice_id={school['iid']}",
                               headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["gateway"] == "ORANGE_MONEY"
        ref = response.json()["transaction_reference"]
        assert ref.startswith("OM-")
        [call] = operators.orange_calls
        assert call["order_id"] == ref and call["currency"] == "OUV"
        assert call["notif_url"].endswith(f"/api/v1/parents/payments/webhook/orange-money/?ref={ref}")

        # Le corps de la notification n'est pas cru : le statut est relu chez Orange.
        hook = client.post(f"{ORANGE_HOOK}?ref={ref}", json={"status": "SUCCESS", "notif_token": "x"})
        assert hook.json() == {"status": "ok"}
        assert operators.orange_status_calls[-1] == {"order_id": ref, "amount": 150000, "pay_token": "pay-token-1"}
        client.post(f"{ORANGE_HOOK}?ref={ref}", json={"status": "SUCCESS"})  # rejouée
        invoice = _invoice(school)
        assert float(invoice.paid_amount) == TOTAL and invoice.status == InvoiceStatus.PAID
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]

    @pytest.mark.parametrize("orange_says", ["FAILED", "PENDING", "EXPIRED"])
    def test_notification_claiming_success_is_not_trusted(self, operators, orange_says):
        school = _school(ORANGE)
        ref = _pay(school, "ORANGE_MONEY").json()["reference"]
        operators.orange_status = orange_says
        assert client.post(f"{ORANGE_HOOK}?ref={ref}", json={"status": "SUCCESS"}).status_code == 200
        assert float(_invoice(school).paid_amount or 0) == 0
        assert [p.status for p in _payments(school)] == [PaymentStatus.PENDING]

    def test_operator_unreachable_returns_503_without_credit(self, operators):
        school = _school(ORANGE)
        ref = _pay(school, "ORANGE_MONEY").json()["reference"]
        operators.orange_status = "DOWN"
        assert client.post(f"{ORANGE_HOOK}?ref={ref}", json={"status": "SUCCESS"}).status_code == 503
        assert float(_invoice(school).paid_amount or 0) == 0
        operators.orange_status = "SUCCESS"
        assert client.post(f"{ORANGE_HOOK}?ref={ref}", json={}).json() == {"status": "ok"}
        assert float(_invoice(school).paid_amount) == TOTAL

    def test_unknown_reference_is_ignored(self, operators):
        assert client.post(f"{ORANGE_HOOK}?ref=OM-UNKNOWN0000000000", json={}).status_code == 200
        assert client.post(ORANGE_HOOK, json={"status": "SUCCESS"}).json() == {"status": "ignored"}
        assert operators.orange_status_calls == []

    def test_teacher_cannot_initiate(self, operators):
        school = _school(ORANGE)
        response = client.post(f"{INTENT_URL}?amount={TOTAL}&method=ORANGE_MONEY&invoice_id={school['iid']}",
                               headers=_as(school, "TEACHER"))
        assert response.status_code == 403
        assert operators.orange_calls == []

    def test_other_school_invoice_is_not_found(self, operators):
        school, other = _school(ORANGE), _school(ORANGE)
        response = client.post(f"{INTENT_URL}?amount={TOTAL}&method=ORANGE_MONEY&invoice_id={other['iid']}",
                               headers=_as(school, "ACCOUNTANT"))
        assert response.status_code == 404
        assert operators.orange_calls == [] and _payments(other) == []


# ─── Sous le rôle runtime de production ───────────────────────────────────────

class TestUnderRuntimeRole:
    def test_orange_and_wave_flows_under_nobypassrls(self, operators, monkeypatch):
        """Initiation puis notification sous un rôle NOSUPERUSER NOBYPASSRLS :
        le webhook résout l'établissement (fonction SECURITY DEFINER) puis
        travaille strictement sous son contexte RLS."""
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url
        from sqlalchemy.orm import sessionmaker

        from app.core import database as db_module

        orange, wave = _school(ORANGE), _school(_wave_settings())
        role, password = "test_wo_runtime_role", "test-only-wo-runtime-password"  # base jetable uniquement
        with engine.begin() as conn:
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
            conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
            conn.execute(text(f'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO "{role}"'))
        restricted = create_engine(make_url(engine.url).set(username=role, password=password), pool_size=10)
        try:
            monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=restricted, autoflush=False))
            om_ref = _pay(orange, "ORANGE_MONEY").json()["reference"]
            om_hook = client.post(f"{ORANGE_HOOK}?ref={om_ref}", json={"status": "SUCCESS"}).json()
            wv_ref = _pay(wave, "WAVE").json()["reference"]
            wv_hook = _wave_post(_wave_event(wv_ref), wave["conf"]["waveWebhookSecret"]).json()
        finally:
            restricted.dispose()
            with engine.begin() as conn:
                conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
                conn.execute(text(f'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM "{role}"'))
                conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        assert om_hook == {"status": "ok"} and wv_hook == {"status": "ok"}
        assert float(_invoice(orange).paid_amount) == TOTAL
        assert float(_invoice(wave).paid_amount) == TOTAL

