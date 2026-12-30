"""Initiation Mobile Money idempotente — P0 Mobile Money (plan approuvé le 2026-12-07).

PostgreSQL réel uniquement : verrous de ligne, index unique partiel et RLS ne
sont pas exercés par SQLite. L'opérateur est simulé (``httpx.post`` remplacé) ;
aucune requête ne sort vers CinetPay ou PayTech.

Invariants vérifiés en base après chaque scénario :
- au plus une initiation active et un seul appel opérateur par facture ;
- la référence est réservée (paiement PENDING) avant l'appel HTTP ;
- délai dépassé / crash : UNCERTAIN, jamais FAILED, aucune nouvelle initiation ;
- aucune facture créditée deux fois ;
- le temps seul ne libère jamais une facture (#676).
"""
import hashlib
import hmac
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text as text_
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user, get_password_hash  # noqa: E402
from app.main import app  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentStatus  # noqa: E402
from app.models.payment_initiation import PaymentInitiation  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import mobile_money_initiation as mmi  # noqa: E402
from app.services import payment_gateways as gateways  # noqa: E402

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Verrous, index unique partiel et RLS : PostgreSQL uniquement (job CI PostgreSQL).",
)

INTENT_URL = "/api/v1/payments/intent/"
PARENT_URL = "/api/v1/parents/payments/create/"
PAYTECH_WEBHOOK = "/api/v1/parents/payments/webhook/paytech/"
TOTAL = 150_000.0
CINETPAY = {"cinetPayApiKey": "synthetic-key", "cinetPaySiteId": "synthetic-site"}
PAYTECH = {"mobileMoneyGateway": "PAYTECH", "paytechApiKey": "synthetic-api", "paytechSecretKey": "synthetic-secret"}


class Operator:
    """Opérateur simulé, compte les appels d'initiation (thread-safe)."""

    def __init__(self):
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        self.delay = 0.0
        self.behaviour = "accept"  # accept | timeout | refuse | crash

    def post(self, url, json=None, **kwargs):
        assert url in (gateways.CinetPayGateway.API_URL, gateways.PayTechGateway.API_URL), url
        with self.lock:
            self.calls.append(json)
            n = len(self.calls)
        if self.delay:
            time.sleep(self.delay)
        if self.behaviour == "timeout":
            raise httpx.ReadTimeout("simulated timeout")
        if self.behaviour == "crash":
            raise SystemExit("simulated process crash")  # non rattrapé par Exception
        if url == gateways.PayTechGateway.API_URL:
            if self.behaviour == "refuse":
                return httpx.Response(200, json={"success": 0, "errors": ["refus simulé"]})
            return httpx.Response(200, json={"success": 1, "token": f"PTTOKEN{n}"})
        if self.behaviour == "refuse":
            return httpx.Response(200, json={"code": "608", "message": "MINIMUM_REQUIRED_FIELDS"})
        return httpx.Response(200, json={"code": "201", "data": {
            "payment_url": f"https://checkout.invalid/{json['transaction_id']}",
            "payment_token": f"TOKEN{n}"}})


@pytest.fixture
def operator(monkeypatch):
    from app.api.v1.endpoints.finance.payments import limiter

    op = Operator()
    monkeypatch.setattr(gateways.httpx, "post", op.post)
    previous = limiter.enabled
    limiter.enabled = False
    yield op
    limiter.enabled = previous
    app.dependency_overrides.pop(get_current_user, None)


def _school(settings: dict, total: float = TOTAL) -> dict:
    tid, uid, pid, sid, iid = (str(uuid.uuid4()) for _ in range(5))
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Mobile Money", slug=f"mm-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings=settings))
        db.commit()
        for user_id, label in ((uid, "compta"), (pid, "parent")):
            db.add(User(id=user_id, tenant_id=tid, email=f"{label}.{tid[:8]}@ecole.invalid",
                        username=f"{label}.{tid[:8]}", first_name="Fictif", last_name=label,
                        password_hash=get_password_hash("Synthetic@2026"), is_active=True, is_verified=True))
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"MM-{uuid.uuid4().hex[:8]}",
                       first_name="Élève", last_name="Fictif", date_of_birth=date(2012, 1, 1),
                       gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
        db.commit()
        db.add(ParentStudent(tenant_id=tid, parent_id=pid, student_id=sid, is_primary=True))
        db.add(Invoice(id=iid, tenant_id=tid, student_id=sid, invoice_number=f"MM-{uuid.uuid4().hex[:8]}",
                       issue_date=date.today(), due_date=date.today() + timedelta(days=30), subtotal=total,
                       total_amount=total, paid_amount=0.0, currency="GNF", status=InvoiceStatus.PENDING))
        db.commit()
    return {"tid": tid, "uid": uid, "pid": pid, "sid": sid, "iid": iid}


def _as(school: dict, role: str = "ACCOUNTANT") -> dict:
    user_id = school["pid"] if role == "PARENT" else school["uid"]
    user = {"id": user_id, "roles": [role], "tenant_id": school["tid"], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user_id, "tenant_id": school["tid"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _intent(school, headers, amount=TOTAL, key=None):
    h = {**headers, **({"Idempotency-Key": key} if key else {})}
    return client.post(f"{INTENT_URL}?amount={amount}&method=MOBILE_MONEY&invoice_id={school['iid']}", headers=h)


def _initiations(school) -> list[PaymentInitiation]:
    with SessionLocal() as db:
        return db.query(PaymentInitiation).filter(PaymentInitiation.invoice_id == school["iid"]).all()


def _payments(school) -> list[Payment]:
    with SessionLocal() as db:
        return db.query(Payment).filter(Payment.invoice_id == school["iid"]).all()


def _invoice(school) -> Invoice:
    with SessionLocal() as db:
        return db.query(Invoice).filter(Invoice.id == school["iid"]).one()


def _concurrently(fn, n: int) -> list:
    barrier = threading.Barrier(n)
    results: list = [None] * n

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


def _age(school, **delta):
    with SessionLocal() as db:
        db.query(PaymentInitiation).filter(PaymentInitiation.invoice_id == school["iid"]).update(
            {"created_at": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(**delta)})
        db.commit()


def _release(school, headers, reason="vérifié auprès de l'opérateur, aucun débit", initiation=None):
    initiation = initiation or next(r.id for r in _initiations(school) if r.status in mmi.ACTIVE_STATUSES)
    return client.post(f"/api/v1/payments/initiations/{initiation}/release/", json={"reason": reason}, headers=headers)


def _release_audits(school) -> list:
    with SessionLocal() as db:
        return db.execute(text_("SELECT user_id, details FROM audit_logs WHERE tenant_id = :t "
                                "AND action = 'RELEASE_PAYMENT_INITIATION'"), {"t": school["tid"]}).all()


def _paytech_ipn(ref: str, amount: int) -> dict:
    sig = hmac.new(PAYTECH["paytechSecretKey"].encode(), f"{amount}|{ref}|{PAYTECH['paytechApiKey']}".encode(),
                   hashlib.sha256).hexdigest()
    return {"type_event": "sale_complete", "ref_command": ref, "item_price": str(amount), "hmac_compute": sig}


class TestReservationBeforeProvider:
    def test_nominal_reserves_then_calls_operator_once(self, operator, monkeypatch):
        school = _school(CINETPAY)
        seen_in_db = {}

        real_post = operator.post

        def post(url, json=None, **kw):
            # Au moment de l'appel HTTP, la réservation ET le paiement PENDING
            # portant la même référence sont déjà validés (autre session).
            with SessionLocal() as db:
                seen_in_db["initiation"] = db.query(PaymentInitiation.status).filter(
                    PaymentInitiation.transaction_id == json["transaction_id"]).scalar()
                seen_in_db["payment"] = db.query(Payment.status).filter(
                    Payment.reference == json["transaction_id"]).scalar()
            return real_post(url, json=json, **kw)

        monkeypatch.setattr(gateways.httpx, "post", post)
        r = _intent(school, _as(school))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["payment_url"].endswith(body["transaction_reference"])
        assert seen_in_db == {"initiation": "RESERVED", "payment": PaymentStatus.PENDING}
        [row] = _initiations(school)
        assert row.status == "INITIATED" and row.transaction_id == body["transaction_reference"]
        [pay] = _payments(school)
        assert pay.reference == row.transaction_id and pay.status == PaymentStatus.PENDING
        assert pay.transaction_id == "TOKEN1"
        assert _invoice(school).paid_amount == 0  # seul le webhook crédite

    def test_replay_without_key_returns_same_checkout_without_new_call(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        first, second = _intent(school, headers), _intent(school, headers)
        assert first.status_code == second.status_code == 200
        assert second.json()["payment_url"] == first.json()["payment_url"]
        assert second.json()["replayed"] is True
        assert len(operator.calls) == 1 and len(_initiations(school)) == 1 and len(_payments(school)) == 1

    def test_different_amount_while_active_is_refused(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        assert _intent(school, headers).status_code == 200
        r = _intent(school, headers, amount=50_000)
        assert r.status_code == 409 and isinstance(r.json()["detail"], str)
        assert len(operator.calls) == 1


class TestIdempotencyKey:
    def test_same_key_replays(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        a, b = _intent(school, headers, key="mm-1"), _intent(school, headers, key="mm-1")
        assert a.status_code == b.status_code == 200
        assert a.json()["transaction_reference"] == b.json()["transaction_reference"]
        assert len(operator.calls) == 1

    def test_same_key_other_content_is_refused(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        assert _intent(school, headers, key="mm-2").status_code == 200
        r = _intent(school, headers, amount=10_000, key="mm-2")
        assert r.status_code == 409
        assert len(operator.calls) == 1

    def test_closed_key_cannot_restart(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.behaviour = "refuse"
        assert _intent(school, headers, key="mm-3").status_code == 502
        operator.behaviour = "accept"
        r = _intent(school, headers, key="mm-3")
        assert r.status_code == 409 and r.headers["X-Payment-Initiation-Status"] == "FAILED"
        assert len(operator.calls) == 1


class TestConcurrency:
    def test_twenty_simultaneous_initiations_one_operator_call(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.delay = 0.5
        results = _concurrently(lambda i: _intent(school, headers), 20)
        codes = sorted(r.status_code for r in results)
        assert set(codes) <= {200, 409}, codes
        assert len(operator.calls) == 1
        rows = _initiations(school)
        assert len(rows) == 1 and rows[0].status == "INITIATED"
        assert len(_payments(school)) == 1
        refs = {r.json()["transaction_reference"] for r in results if r.status_code == 200}
        assert refs == {rows[0].transaction_id}

    def test_twenty_simultaneous_with_same_key(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.delay = 0.5
        results = _concurrently(lambda i: _intent(school, headers, key="same-key"), 20)
        assert {r.status_code for r in results} <= {200, 409}
        assert len(operator.calls) == 1 and len(_initiations(school)) == 1 and len(_payments(school)) == 1

    def test_twenty_simultaneous_distinct_keys(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.delay = 0.5
        results = _concurrently(lambda i: _intent(school, headers, key=f"k-{i}"), 20)
        assert {r.status_code for r in results} <= {200, 409}
        assert len(operator.calls) == 1 and len(_initiations(school)) == 1

    def test_parent_portal_concurrent_initiations(self, operator):
        school = _school(CINETPAY)
        headers = _as(school, "PARENT")
        operator.delay = 0.5
        body = {"invoice_id": school["iid"], "amount": TOTAL, "method": "MOBILE_MONEY"}
        results = _concurrently(lambda i: client.post(PARENT_URL, json=body, headers=headers), 20)
        assert {r.status_code for r in results} <= {201, 409}, [r.text for r in results][:3]
        assert len(operator.calls) == 1 and len(_initiations(school)) == 1 and len(_payments(school)) == 1

    def test_staff_and_parent_cannot_both_initiate(self, operator):
        from fastapi import Request

        school = _school(CINETPAY)
        operator.delay = 0.5
        staff = _as(school)
        parent = {"Authorization": "Bearer " + create_access_token(
            {"sub": school["pid"], "tenant_id": school["tid"], "roles": ["PARENT"]})}
        users = {
            staff["Authorization"]: {"id": school["uid"], "roles": ["ACCOUNTANT"], "tenant_id": school["tid"],
                                     "_cycle_ids": None},
            parent["Authorization"]: {"id": school["pid"], "roles": ["PARENT"], "tenant_id": school["tid"],
                                      "_cycle_ids": None},
        }

        def current_user(request: Request):
            return users[request.headers["Authorization"]]

        app.dependency_overrides[get_current_user] = current_user
        body = {"invoice_id": school["iid"], "amount": TOTAL, "method": "MOBILE_MONEY"}
        results = _concurrently(
            lambda i: client.post(PARENT_URL, json=body, headers=parent) if i % 2 else _intent(school, staff), 10)
        assert {r.status_code for r in results} <= {200, 201, 409}, [r.text for r in results][:3]
        assert len(operator.calls) == 1 and len(_initiations(school)) == 1


class TestUncertainOutcome:
    def test_timeout_is_uncertain_and_blocks_retry(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.behaviour = "timeout"
        r = _intent(school, headers)
        assert r.status_code == 504 and r.headers["X-Payment-Initiation-Status"] == "UNCERTAIN"
        [row] = _initiations(school)
        assert row.status == "UNCERTAIN"
        [pay] = _payments(school)
        # Le paiement reste rapprochable par webhook / relance : jamais FAILED.
        assert pay.status == PaymentStatus.PENDING and pay.reference == row.transaction_id
        operator.behaviour = "accept"
        retry = _intent(school, headers)
        assert retry.status_code == 409
        assert len(operator.calls) == 1

    def test_timeout_then_signed_webhook_credits_once(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        operator.behaviour = "timeout"
        assert _intent(school, headers).status_code == 504
        ref = _initiations(school)[0].transaction_id
        ipn = _paytech_ipn(ref, int(TOTAL))
        for _ in range(3):  # notification rejouée
            assert client.post(PAYTECH_WEBHOOK, json=ipn).status_code == 200
        inv = _invoice(school)
        assert float(inv.paid_amount) == TOTAL and inv.status == InvoiceStatus.PAID
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]

    def test_concurrent_webhooks_after_timeout_credit_once(self, operator):
        school = _school(PAYTECH)
        operator.behaviour = "timeout"
        assert _intent(school, _as(school)).status_code == 504
        ipn = _paytech_ipn(_initiations(school)[0].transaction_id, int(TOTAL))
        _concurrently(lambda i: client.post(PAYTECH_WEBHOOK, json=ipn), 10)
        assert float(_invoice(school).paid_amount) == TOTAL

    def test_explicit_refusal_is_failed_and_allows_new_attempt(self, operator):
        school = _school(CINETPAY)
        headers = _as(school)
        operator.behaviour = "refuse"
        assert _intent(school, headers).status_code == 502
        [row] = _initiations(school)
        assert row.status == "FAILED"
        assert [p.status for p in _payments(school)] == [PaymentStatus.FAILED]
        operator.behaviour = "accept"
        assert _intent(school, headers).status_code == 200
        assert len(operator.calls) == 2
        assert sorted(r.status for r in _initiations(school)) == ["FAILED", "INITIATED"]

    @staticmethod
    def _crash_after_reservation(school, *, call_operator: bool):
        """Processus tué après la réservation validée : avant (call_operator=False)
        ou pendant (True) l'appel HTTP ; l'issue n'est jamais enregistrée."""
        with SessionLocal() as db:
            db.execute(text_("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": school["tid"]})
            reserved = mmi._reserve(
                db, tenant_id=school["tid"], user_id=school["uid"], invoice_id=school["iid"],
                student_id=school["sid"], provider="cinetpay", amount=TOTAL, currency="GNF",
                idempotency_key=None, request_hash=mmi._request_hash(
                    invoice_id=school["iid"], provider="cinetpay", amount=TOTAL, currency="GNF"),
                notes="Passerelle cinetpay",
            )
            ref = reserved.initiation.transaction_id
            if call_operator:
                gateways.CinetPayGateway(api_key="k", site_id="s").initiate(
                    amount=TOTAL, currency="GNF", invoice_id=school["iid"], invoice_number="X",
                    student_name="", tenant_name="", return_url="https://r.invalid", notify_url="https://n.invalid",
                    transaction_id=ref)
            # Crash : la session est abandonnée sans _record_outcome().
        return ref

    @pytest.mark.parametrize("call_operator", [False, True])
    def test_crash_after_reservation_never_triggers_a_second_call(self, operator, call_operator):
        school = _school(CINETPAY)
        headers = _as(school)
        ref = self._crash_after_reservation(school, call_operator=call_operator)
        [row] = _initiations(school)
        assert row.status == "RESERVED" and row.transaction_id == ref  # état durable malgré le crash
        calls_before = len(operator.calls)
        # Pendant le bail : la demande en cours est respectée.
        r = _intent(school, headers)
        assert r.status_code == 409 and r.headers["X-Payment-Initiation-Status"] == "RESERVED"
        # Après le bail : l'appel a peut-être eu lieu → UNCERTAIN, pas de nouvel appel.
        _age(school, seconds=mmi.RESERVATION_LEASE.total_seconds() + 5)
        r = _intent(school, headers)
        assert r.status_code == 409 and r.headers["X-Payment-Initiation-Status"] == "UNCERTAIN"
        assert len(operator.calls) == calls_before == (1 if call_operator else 0)
        [pay] = _payments(school)
        assert pay.status == PaymentStatus.PENDING and pay.reference == ref

    def test_crash_then_late_webhook_still_credits_once(self, operator):
        school = _school(PAYTECH)
        with SessionLocal() as db:
            db.execute(text_("SELECT set_config('app.current_tenant_id', :t, false)"), {"t": school["tid"]})
            ref = mmi._reserve(
                db, tenant_id=school["tid"], user_id=school["uid"], invoice_id=school["iid"],
                student_id=school["sid"], provider="paytech", amount=TOTAL, currency="GNF", idempotency_key=None,
                request_hash="x", notes="Passerelle paytech").initiation.transaction_id
        for _ in range(2):
            client.post(PAYTECH_WEBHOOK, json=_paytech_ipn(ref, int(TOTAL)))
        assert float(_invoice(school).paid_amount) == TOTAL
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]

    def test_released_initiation_allows_new_attempt_without_double_credit(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        assert _intent(school, headers).status_code == 200
        old_ref = _initiations(school)[0].transaction_id
        _age(school, seconds=mmi.VERIFY_AFTER.total_seconds() + 60)
        # Le délai seul ne suffit plus : l'établissement doit décider (#676).
        assert _intent(school, headers).status_code == 409
        assert _release(school, headers).json()["released"] is True
        assert _intent(school, headers).status_code == 200
        statuses = sorted(r.status for r in _initiations(school))
        assert statuses == ["EXPIRED", "INITIATED"]
        new_ref = next(r.transaction_id for r in _initiations(school) if r.status == "INITIATED")
        # Les deux pages de paiement sont réglées : une seule est créditée.
        client.post(PAYTECH_WEBHOOK, json=_paytech_ipn(old_ref, int(TOTAL)))
        client.post(PAYTECH_WEBHOOK, json=_paytech_ipn(new_ref, int(TOTAL)))
        assert float(_invoice(school).paid_amount) == TOTAL
        completed = [p for p in _payments(school) if p.status == PaymentStatus.COMPLETED]
        assert len(completed) == 1


class TestTimeNeverReleasesAnInvoice:
    """#676 : une page ancienne a pu être payée ; seule une décision motivée libère."""

    @pytest.mark.parametrize("age", [{"minutes": 31}, {"days": 8}])
    @pytest.mark.parametrize("behaviour, state", [("accept", "INITIATED"), ("timeout", "UNCERTAIN")])
    def test_old_initiation_still_blocks(self, operator, behaviour, state, age):
        school = _school(PAYTECH)
        headers = _as(school)
        operator.behaviour = behaviour
        _intent(school, headers, key="first")
        operator.behaviour = "accept"
        _age(school, **age)
        body = {"invoice_id": school["iid"], "amount": TOTAL, "method": "MOBILE_MONEY"}
        attempts = [_intent(school, headers), _intent(school, headers, key="first"), _intent(school, headers, key="new"),
                    _intent(school, headers, amount=1000), client.post(PARENT_URL, json=body, headers=_as(school, "PARENT"))]
        assert [r.status_code for r in attempts] == [409] * 5, [r.text for r in attempts]
        assert {r.headers["X-Payment-Initiation-Status"] for r in attempts} == {"TO_VERIFY"}
        assert len(operator.calls) == 1 and [r.status for r in _initiations(school)] == [state]

    def test_settled_payment_frees_the_remaining_balance_without_decision(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        assert _intent(school, headers, amount=50_000).status_code == 200
        client.post(PAYTECH_WEBHOOK, json=_paytech_ipn(_initiations(school)[0].transaction_id, 50_000))
        _age(school, days=1)
        assert _intent(school, headers, amount=100_000).status_code == 200

    def test_list_then_release_is_traced_once(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        assert _intent(school, headers).status_code == 200
        url = "/api/v1/payments/initiations/"
        assert client.get(url, headers=headers).json() == {"total": 0, "items": []}  # récente
        assert _release(school, headers).status_code == 409
        _age(school, minutes=31)
        [row] = _initiations(school)
        listed = client.get(url, headers=headers).json()
        assert listed["total"] == 1 and listed["items"][0]["reference"] == row.transaction_id
        for reason in ("", "    ", "ok"):
            assert _release(school, headers, reason=reason).status_code == 422
        assert _release_audits(school) == []
        results = _concurrently(lambda i: _release(school, headers, initiation=row.id), 5)  # clics multiples
        assert [r.status_code for r in results] == [200] * 5
        assert sorted(r.json()["released"] for r in results) == [False] * 4 + [True]
        [audit] = _release_audits(school)
        assert audit.user_id == school["uid"] and "aucun débit" in str(audit.details)
        assert client.get(url, headers=headers).json()["total"] == 0
        # Rien n'est crédité ni annulé : le paiement reste rapprochable.
        assert [p.status for p in _payments(school)] == [PaymentStatus.PENDING]
        assert float(_invoice(school).paid_amount) == 0

    def test_release_after_confirmation_decides_nothing(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        assert _intent(school, headers).status_code == 200
        [row] = _initiations(school)
        _age(school, minutes=31)
        client.post(PAYTECH_WEBHOOK, json=_paytech_ipn(row.transaction_id, int(TOTAL)))
        r = _release(school, headers, initiation=row.id)
        assert r.status_code == 200 and r.json()["released"] is False
        assert _release_audits(school) == [] and float(_invoice(school).paid_amount) == TOTAL

    def test_release_racing_a_webhook_credits_once(self, operator):
        school = _school(PAYTECH)
        headers = _as(school)
        assert _intent(school, headers).status_code == 200
        [row] = _initiations(school)
        _age(school, minutes=31)
        ipn = _paytech_ipn(row.transaction_id, int(TOTAL))
        results = _concurrently(lambda i: client.post(PAYTECH_WEBHOOK, json=ipn) if i % 2
                                else _release(school, headers, initiation=row.id), 6)
        assert {r.status_code for r in results} == {200}
        assert float(_invoice(school).paid_amount) == TOTAL
        assert [p.status for p in _payments(school)] == [PaymentStatus.COMPLETED]

    def test_only_authorized_staff_of_the_school_can_list_or_release(self, operator):
        a, b = _school(PAYTECH), _school(PAYTECH)
        assert _intent(a, _as(a)).status_code == 200
        _age(a, minutes=31)
        for role in ("TEACHER", "PARENT"):
            headers = _as(a, role)
            assert client.get("/api/v1/payments/initiations/", headers=headers).status_code == 403
            assert _release(a, headers).status_code == 403
        headers = _as(b)
        assert client.get("/api/v1/payments/initiations/", headers=headers).json()["total"] == 0
        assert _release(a, headers).status_code == 404
        assert [r.status for r in _initiations(a)] == ["INITIATED"] and _release_audits(a) == []


class TestTenantAndRoles:
    def test_other_tenant_invoice_is_not_found_and_nothing_reserved(self, operator):
        a, b = _school(CINETPAY), _school(CINETPAY)
        headers = _as(b)
        r = client.post(f"{INTENT_URL}?amount={TOTAL}&method=MOBILE_MONEY&invoice_id={a['iid']}",
                        headers={**headers, "X-Tenant-ID": a["tid"]})
        assert r.status_code in (403, 404)
        assert operator.calls == [] and _initiations(a) == [] and _payments(a) == []

    def test_teacher_cannot_initiate(self, operator):
        school = _school(CINETPAY)
        r = _intent(school, _as(school, "TEACHER"))
        assert r.status_code == 403
        assert operator.calls == [] and _initiations(school) == []

    def test_parent_of_another_tenant_cannot_initiate(self, operator):
        a, b = _school(CINETPAY), _school(CINETPAY)
        r = client.post(PARENT_URL, json={"invoice_id": a["iid"], "amount": TOTAL, "method": "MOBILE_MONEY"},
                        headers=_as(b, "PARENT"))
        assert r.status_code in (403, 404)
        assert operator.calls == [] and _initiations(a) == []

    def test_rls_hides_other_tenant_initiations_under_nobypassrls(self, operator):
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url

        a, b = _school(CINETPAY), _school(CINETPAY)
        assert _intent(a, _as(a)).status_code == 200
        role, password = "test_mm_initiation_role", "test-only-mm-password"  # base jetable uniquement
        with engine.begin() as conn:
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
            conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f'GRANT SELECT, INSERT, UPDATE ON payment_initiations TO "{role}"'))
        restricted = create_engine(make_url(engine.url).set(username=role, password=password))
        try:
            with restricted.begin() as conn:
                conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": b["tid"]})
                assert conn.execute(text("SELECT count(*) FROM payment_initiations WHERE invoice_id = :i"),
                                    {"i": a["iid"]}).scalar() == 0
                with pytest.raises(Exception):
                    with conn.begin_nested():
                        conn.execute(text("""
                            INSERT INTO payment_initiations (id, tenant_id, invoice_id, provider, transaction_id,
                                amount, currency, status, request_hash, created_at, updated_at)
                            VALUES (:id, :t, :i, 'cinetpay', :ref, 1, 'GNF', 'RESERVED', 'x', now(), now())
                        """), {"id": str(uuid.uuid4()), "t": a["tid"], "i": a["iid"],
                               "ref": f"CP-{uuid.uuid4().hex[:16]}"})
            with restricted.begin() as conn:
                conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": a["tid"]})
                assert conn.execute(text("SELECT count(*) FROM payment_initiations WHERE invoice_id = :i"),
                                    {"i": a["iid"]}).scalar() == 1
        finally:
            restricted.dispose()
            with engine.begin() as conn:
                conn.execute(text(f'REVOKE ALL PRIVILEGES ON payment_initiations FROM "{role}"'))
                conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))

    def test_table_has_forced_rls(self):
        from sqlalchemy import text

        with engine.connect() as conn:
            row = conn.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                                    "WHERE relname = 'payment_initiations'")).one()
        assert tuple(row) == (True, True)


class TestUnderRuntimeRole:
    def test_twenty_concurrent_initiations_through_api_under_nobypassrls(self, operator, monkeypatch):
        """Même scénario que la production : API sous un rôle NOSUPERUSER NOBYPASSRLS."""
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url
        from sqlalchemy.orm import sessionmaker

        from app.core import database as db_module

        school, other = _school(CINETPAY), _school(CINETPAY)
        headers = _as(school)
        operator.delay = 0.5
        role, password = "test_mm_runtime_role", "test-only-mm-runtime-password"  # base jetable uniquement
        with engine.begin() as conn:
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
            conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
            conn.execute(text(f'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO "{role}"'))
        restricted = create_engine(make_url(engine.url).set(username=role, password=password), pool_size=25)
        try:
            monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=restricted, autoflush=False))
            results = _concurrently(lambda i: _intent(school, headers), 20)
            cross = client.post(
                f"{INTENT_URL}?amount={TOTAL}&method=MOBILE_MONEY&invoice_id={other['iid']}", headers=headers)
        finally:
            restricted.dispose()
            with engine.begin() as conn:
                conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
                conn.execute(text(f'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM "{role}"'))
                conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        assert {r.status_code for r in results} <= {200, 409}, [r.text for r in results][:3]
        assert sum(r.status_code == 200 for r in results) >= 1
        assert len(operator.calls) == 1
        rows = _initiations(school)
        assert len(rows) == 1 and rows[0].status == "INITIATED" and str(rows[0].tenant_id) == school["tid"]
        assert len(_payments(school)) == 1
        assert cross.status_code in (403, 404) and _initiations(other) == []
