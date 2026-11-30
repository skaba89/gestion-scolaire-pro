"""Relance des paiements CinetPay en attente (LOT-05, PAY-RECON-01).

L'API CinetPay est simulée : ces tests ne remplacent pas la recette en sandbox.
"""
import asyncio
import threading
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus  # noqa: E402
from app.models.payment_webhook_event import PaymentWebhookEvent  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import payment_gateways as gateways  # noqa: E402
from app.services import payment_reconciliation as recon  # noqa: E402
from app.workers import tasks  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="RLS et verrous : PostgreSQL")

TOTAL = 150_000.0
URL = "/api/v1/parents/payments/webhook/cinetpay/"
CREDITED = (TOTAL, "PAID", "COMPLETED")
UNTOUCHED = (0.0, "PENDING", "PENDING")


def _check(code="00", status="ACCEPTED", amount="150000", currency="GNF"):
    return httpx.Response(200, json={"code": code, "data": {"amount": amount, "currency": currency, "status": status}})


@pytest.fixture(autouse=True)
def api(monkeypatch):
    """`api.answers[ref]` ou `api.answer` ; seuls les établissements du test sont traités."""
    class Api:
        answer = _check()
        answers: dict = {}
        calls: list = []
        schools: set = set()

    Api.answers, Api.calls, Api.schools = {}, [], set()

    def _post(url, json=None, **kwargs):
        assert url == gateways.CinetPayGateway.CHECK_URL
        Api.calls.append((json["apikey"], json["transaction_id"]))
        answer = Api.answers.get(json["transaction_id"], Api.answer)
        if isinstance(answer, Exception):
            raise answer
        return answer

    real = recon.enabled_tenants
    monkeypatch.setattr(gateways.httpx, "post", _post)
    monkeypatch.setattr(recon, "enabled_tenants", lambda: [t for t in real() if t[0] in Api.schools])
    return Api


def _school(api, enabled=True, invoice_status=InvoiceStatus.PENDING, paid=0.0, key="k"):
    tid, sid, iid = (str(uuid.uuid4()) for _ in range(3))
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École", slug=f"rc-{tid[:12]}", type="primary", country="GN", is_active=True,
                      settings={"cinetPayApiKey": key, "cinetPaySiteId": "1", "cinetPayReconciliation": enabled}))
        db.flush()
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"RC-{tid[:12]}", first_name="Aïcha",
                       last_name="Sow", date_of_birth=date(2012, 1, 1), gender=Gender.FEMALE,
                       status=StudentStatus.ACTIVE))
        db.flush()
        db.add(Invoice(id=iid, tenant_id=tid, student_id=sid, invoice_number=f"RC-{tid[:12]}",
                       issue_date=date.today(), due_date=date.today(), subtotal=TOTAL, total_amount=TOTAL,
                       paid_amount=paid, status=invoice_status))
        db.commit()
    api.schools.add(tid)
    return {"tid": tid, "sid": sid, "iid": iid}


def _pay(ctx, amount=TOTAL, age=timedelta(hours=1), ref=None, status=PaymentStatus.PENDING,
         method=PaymentMethod.MOBILE_MONEY):
    ref = ref or f"CP-{uuid.uuid4().hex[:16].upper()}"
    with SessionLocal() as db:
        db.add(Payment(id=str(uuid.uuid4()), tenant_id=ctx["tid"], student_id=ctx["sid"], invoice_id=ctx["iid"],
                       amount=amount, currency="GNF", payment_date=date.today(), payment_method=method,
                       status=status, reference=ref, created_at=datetime.now(timezone.utc) - age))
        db.commit()
    return ref


def _run():
    return asyncio.run(tasks.reconcile_pending_payments({}))


def _state(ctx, ref):
    with SessionLocal() as db:
        inv = db.query(Invoice).filter(Invoice.id == ctx["iid"]).one()
        pay = db.query(Payment).filter(Payment.reference == ref).one()
        return float(inv.paid_amount), inv.status.value, pay.status.value


def _events(ref, outcome):
    with SessionLocal() as db:
        return db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.transaction_id == ref,
                                                    PaymentWebhookEvent.outcome == outcome).count()


class TestCredit:
    def test_lost_notification_is_recovered_and_job_recorded(self, api):
        ctx = _school(api)
        ref = _pay(ctx)
        result = _run()
        assert _state(ctx, ref) == CREDITED and result["confirmed"] == 1
        with SessionLocal() as db:
            job = db.query(Job).filter(Job.id == result["job_id"]).one()
            assert job.status == "SUCCESS" and job.result["confirmed"] == 1

    def test_replay_credits_once(self, api):
        ctx = _school(api)
        ref = _pay(ctx, 50_000)
        api.answer = _check(amount="50000")
        for _ in range(3):
            _run()
        assert _state(ctx, ref) == (50_000, "PARTIAL", "COMPLETED")
        assert len(api.calls) == 1

    def test_concurrent_runs_and_webhook_credit_once(self, api):
        ctx = _school(api)
        ref = _pay(ctx, 50_000)
        api.answer = _check(amount="50000")
        barrier = threading.Barrier(4)

        def _go(action):
            barrier.wait(timeout=10)
            action()

        def webhook():
            client.post(URL, data={"cpm_trans_id": ref})

        threads = [threading.Thread(target=_go, args=(a,)) for a in (_run, _run, webhook, webhook)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert not any(t.is_alive() for t in threads)
        assert _state(ctx, ref) == (50_000, "PARTIAL", "COMPLETED")
        assert _events(ref, "confirmed") == 1 and _events(ref, "rejected") == 0

    def test_two_real_gateway_payments_are_both_credited(self, api):
        ctx = _school(api)
        refs = [_pay(ctx, 75_000, age=timedelta(hours=h)) for h in (1, 2)]
        api.answer = _check(amount="75000")
        _run()
        assert [_state(ctx, r) for r in refs] == [CREDITED, CREDITED]


class TestNoCredit:
    @pytest.mark.parametrize("enabled", [False, None, "true", 1])
    def test_disabled_unless_exactly_true(self, api, enabled):
        ctx = _school(api, enabled)
        ref = _pay(ctx)
        assert _run() == {"tenants": 0}
        assert _state(ctx, ref) == UNTOUCHED and api.calls == []

    @pytest.mark.parametrize("age", [timedelta(minutes=5), timedelta(days=8)])
    def test_outside_the_window(self, api, age):
        ctx = _school(api)
        ref = _pay(ctx, age=age)
        _run()
        assert _state(ctx, ref) == UNTOUCHED and api.calls == []

    @pytest.mark.parametrize("prefix,method", [("PT-", PaymentMethod.MOBILE_MONEY), ("CP-", PaymentMethod.CASH)])
    def test_other_payments_are_never_sent_to_cinetpay(self, api, prefix, method):
        ctx = _school(api)
        ref = _pay(ctx, ref=f"{prefix}{uuid.uuid4().hex[:16].upper()}", method=method)
        _run()
        assert _state(ctx, ref) == UNTOUCHED and api.calls == []

    @pytest.mark.parametrize("answer", [
        _check("627", "REFUSED"), _check("662", "WAITING_FOR_CUSTOMER"), _check("609", ""),
        httpx.ConnectTimeout("timeout"), httpx.Response(502, text="x"),
    ], ids=["refus", "attente", "identifiants", "delai", "502"])
    def test_unconfirmed_payment_stays_pending_then_recovers(self, api, answer):
        ctx = _school(api)
        ref = _pay(ctx)
        api.answer = answer
        _run()
        assert _state(ctx, ref) == UNTOUCHED
        api.answer = _check()
        _run()
        assert _state(ctx, ref) == CREDITED

    @pytest.mark.parametrize("answer", [
        _check(amount="100"), _check(amount=None), _check(currency="XOF"), _check(currency=None),
    ], ids=["montant", "sans-montant", "devise", "sans-devise"])
    def test_amount_or_currency_mismatch_is_alerted_once(self, api, answer, monkeypatch):
        from app.api.v1.endpoints.operational import parents

        sent = []
        monkeypatch.setattr(parents, "_send_webhook_rejection_alert", lambda *a: sent.append(a))
        ctx = _school(api)
        ref = _pay(ctx)
        api.answer = answer
        _run()
        _run()
        assert _state(ctx, ref) == UNTOUCHED
        assert len(sent) == 1 and _events(ref, "rejected") == 1

    def test_cancelled_invoice(self, api):
        ctx = _school(api, invoice_status=InvoiceStatus.CANCELLED)
        ref = _pay(ctx)
        assert _run()["manual_review"] == 1
        assert _state(ctx, ref) == (0.0, "CANCELLED", "PENDING")


class TestManualPayment:
    """L'établissement a pu saisir à la main le paiement que le webhook a manqué."""

    def _manual(self, ctx, age, method=PaymentMethod.CASH):
        return _pay(ctx, 50_000, age, f"REC-{uuid.uuid4().hex[:8]}", PaymentStatus.COMPLETED, method)

    @pytest.mark.parametrize("method", [PaymentMethod.CASH, PaymentMethod.MOBILE_MONEY])
    def test_manual_payment_since_then_is_never_counted_twice(self, api, method):
        ctx = _school(api, invoice_status=InvoiceStatus.PARTIAL, paid=50_000)
        ref = _pay(ctx, 50_000)
        self._manual(ctx, timedelta(minutes=30), method)
        api.answer = _check(amount="50000")
        assert _run()["manual_review"] == 1
        assert _state(ctx, ref) == (50_000, "PARTIAL", "PENDING")
        _run()
        assert len(api.calls) == 1 and _events(ref, "rejected") == 1

    def test_older_manual_payment_does_not_block(self, api):
        ctx = _school(api, invoice_status=InvoiceStatus.PARTIAL, paid=50_000)
        ref = _pay(ctx, 50_000)
        self._manual(ctx, timedelta(hours=5))
        api.answer = _check(amount="50000")
        _run()
        assert _state(ctx, ref) == (100_000, "PARTIAL", "COMPLETED")

    def test_manual_payment_in_progress_is_waited_for(self, api):
        """Encaissement manuel non encore validé : la relance attend sa facture."""
        from sqlalchemy import text

        ctx = _school(api)
        ref = _pay(ctx, 50_000)
        api.answer = _check(amount="50000")
        worker = threading.Thread(target=_run)
        with SessionLocal() as db:
            db.execute(text("UPDATE invoices SET paid_amount = 50000, status = 'PARTIAL' WHERE id = :i"),
                       {"i": ctx["iid"]})
            worker.start()
            worker.join(timeout=2)
            assert worker.is_alive()
            db.add(Payment(id=str(uuid.uuid4()), tenant_id=ctx["tid"], student_id=ctx["sid"], invoice_id=ctx["iid"],
                           amount=50_000, currency="GNF", payment_date=date.today(),
                           payment_method=PaymentMethod.CASH, status=PaymentStatus.COMPLETED,
                           reference=f"REC-{uuid.uuid4().hex[:8]}"))
            db.commit()
        worker.join(timeout=30)
        assert _state(ctx, ref) == (50_000, "PARTIAL", "PENDING")


class TestRobustness:
    def test_each_school_uses_its_own_credentials(self, api):
        a, b = _school(api, key="key-a"), _school(api, key="key-b")
        ra, rb = _pay(a), _pay(b)
        _run()
        assert sorted(api.calls) == sorted([("key-a", ra), ("key-b", rb)])

    def test_failing_school_does_not_block_the_others(self, api):
        down, up = _school(api, key="down"), _school(api, key="up")
        for ref in [_pay(down) for _ in range(5)]:
            api.answers[ref] = httpx.ConnectTimeout("x")
        ok = _pay(up)
        result = _run()
        assert _state(up, ok) == CREDITED
        assert result["unavailable"] == recon.MAX_CONSECUTIVE_FAILURES

    def test_time_budget_stops_the_run(self, api, monkeypatch):
        monkeypatch.setattr(recon, "TIME_BUDGET_SECONDS", -1)
        _pay(_school(api))
        assert _run()["checked"] == 0

    def test_registered_hourly(self):
        assert tasks.reconcile_pending_payments in tasks.WorkerSettings.functions
        jobs = [c for c in tasks.WorkerSettings.cron_jobs if c.coroutine is tasks.reconcile_pending_payments]
        assert len(jobs) == 1 and jobs[0].minute == 15 and jobs[0].hour is None


class TestRestrictedRole:
    def test_credits_under_nobypassrls(self, api, monkeypatch):
        from sqlalchemy import create_engine, text
        from sqlalchemy.engine import make_url
        from sqlalchemy.orm import sessionmaker

        from app.core import database as db_module

        a, b = _school(api, key="key-a"), _school(api, key="key-b")
        ra, rb = _pay(a), _pay(b)
        api.answers[rb] = _check("662", "WAITING_FOR_CUSTOMER")
        role, password = "test_reconciliation_role", "test-only-recon-password"  # base jetable uniquement
        with engine.begin() as conn:
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
            conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
            conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
        restricted = create_engine(make_url(engine.url).set(username=role, password=password))
        try:
            monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=restricted, autoflush=False))
            assert _run()["confirmed"] == 1
        finally:
            restricted.dispose()
            with engine.begin() as conn:
                conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
                conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        assert _state(a, ra) == CREDITED and _state(b, rb) == UNTOUCHED
        with SessionLocal() as db:
            event = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.transaction_id == ra).one()
            assert str(event.tenant_id) == a["tid"]
