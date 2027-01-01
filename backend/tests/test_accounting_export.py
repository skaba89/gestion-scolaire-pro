"""Export comptable : aucun encaissement oublié, aucun transmis deux fois, aucune donnée d'élève.

PostgreSQL uniquement. Écoles, élèves, comptes comptables et montants fictifs.
"""
import csv
import io
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, IntegrityError, ProgrammingError

from test_debt_reminders import HEADERS, School, client, postgres_only

from app.api.v1.endpoints.finance import accounting_export, family_account, payments
from app.api.v1.endpoints.operational import parents
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.security import get_current_user
from app.main import app

pytestmark = postgres_only

URL = "/api/v1/payments/accounting-export/"
TODAY = date.today()
YESTERDAY, START = TODAY - timedelta(days=1), TODAY - timedelta(days=30)
ACCOUNTS = {"CASH": "571000", "BANK_TRANSFER": "521000", "MOBILE_MONEY": "552000", "CHECK": "513000"}
CONFIG = {"start_date": START.isoformat(), "journal": "GSP", "credit_account": "411900", "accounts": ACCOUNTS}
AUTHOR, APPROVER = str(uuid.uuid4()), str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNTING_EXPORT_ENABLED", True)
    yield
    app.dependency_overrides.pop(get_current_user, None)


def rows(sql, **params):
    with SessionLocal() as db:
        return [tuple(r) for r in db.execute(text(sql), params)]


def write(sql, **params):
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


class Cashier(School):
    """École avec une famille et une facture assez grande pour tous les encaissements du test."""

    def __init__(self, configured=True):
        super().__init__()
        (self.parent,), (self.student,) = self.family("Awa")
        self.bill = self.invoice(self.student, 900_000_000.0)
        if configured:
            assert self.call("put", "settings/", json=CONFIG).status_code == 200

    def call(self, method, path="", *, user=AUTHOR, role="ACCOUNTANT", cycles=None, **kwargs):
        who = {"id": user, "roles": [role], "tenant_id": self.id, "_cycle_ids": cycles}
        app.dependency_overrides[get_current_user] = lambda: who
        return getattr(client, method)(f"{URL}{path}", headers=HEADERS, **kwargs)

    def pay(self, amount=150_000, day=TODAY, method="CASH", status="COMPLETED", currency="GNF"):
        ident = str(uuid.uuid4())
        write("""INSERT INTO payments (id, tenant_id, student_id, invoice_id, amount, currency, payment_method, reference,
                                       status, payment_date, created_at, updated_at)
                 VALUES (:id, :t, :s, :i, :a, :c, CAST(:m AS paymentmethod), :r, CAST(:st AS paymentstatus), :d, NOW(), NOW())""",
              id=ident, t=self.id, s=self.student, i=self.bill, a=amount, c=currency, m=method, r=f"REF-{ident}",
              st=status, d=day)
        return ident

    def reverse(self, payment, day=TODAY):
        write("UPDATE payments SET status = 'REVERSED', updated_at = :d WHERE id = :i", d=day, i=payment)

    def prepare(self, day=TODAY, user=AUTHOR):
        return self.call("post", "batches/", user=user, json={"day": day.isoformat()})

    def batch(self, day=TODAY):
        response = self.prepare(day)
        assert response.status_code == 201, response.text
        return response.json()

    def file(self, batch):
        approved = self.call("post", f"batches/{batch['id']}/approve/", user=APPROVER)
        assert approved.status_code == 200, approved.text
        response = self.call("get", f"batches/{batch['id']}/file/")
        assert response.status_code == 200, response.text
        return list(csv.DictReader(io.StringIO(response.text), delimiter=";"))

    def state(self, day=TODAY):
        response = self.call("get", params={"day": day.isoformat()})
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def school():
    return Cashier()


def net(groups):
    return sum(int(g["amount"]) * (1 if g["kind"] == "RECORDED" else -1) for g in groups)


def test_a_day_becomes_balanced_entries(school):
    for amount, method in ((150_000, "CASH"), (50_001, "CASH"), (70_000, "CHECK")):
        school.pay(amount, method=method)
    batch = school.batch()
    assert batch["number"] == f"GSP-{TODAY:%Y%m%d}-1"
    assert [(g["method"], g["count"], g["amount"]) for g in batch["groups"]] == [("CASH", 2, "200001"), ("CHECK", 1, "70000")]
    lines = school.file(batch)
    assert list(lines[0]) == ["journal", "ecriture", "date", "compte", "libelle", "debit", "credit"]
    assert [(x["compte"], x["debit"], x["credit"]) for x in lines] == [
        ("571000", "200001", "0"), ("411900", "0", "200001"), ("513000", "70000", "0"), ("411900", "0", "70000")]
    assert {x["date"] for x in lines} == {TODAY.isoformat()}


def test_every_way_to_collect_ends_in_a_batch(school):
    """Guichet, famille et confirmation opérateur : les vraies routes, puis l'annulation de l'une d'elles."""
    payments.limiter.reset()
    family_account.limiter.reset()
    school.call("get")  # installe le comptable
    (accountant,), _ = school.family(parents=1)
    who = {"id": accountant, "roles": ["ACCOUNTANT"], "tenant_id": school.id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: who
    desk = client.post("/api/v1/payments/register/", headers={**HEADERS, "X-Idempotency-Key": str(uuid.uuid4())},
                       json={"invoice_id": school.bill, "amount": 1000, "method": "CASH"})
    assert desk.status_code == 201, desk.text
    family = client.post(f"/api/v1/payments/families/{school.parent}/register/",
                         headers={**HEADERS, "X-Idempotency-Key": str(uuid.uuid4())},
                         json={"amount": 200, "method": "CHECK", "allocations": [{"invoice_id": school.bill, "amount": 200}]})
    assert family.status_code == 201, family.text
    pending = school.pay(30, method="MOBILE_MONEY", status="PENDING")
    assert net(school.state()["pending"]) == 1200  # un paiement en attente n'est pas un encaissement
    with SessionLocal() as db:
        assert parents._confirm_gateway_payment(db, f"REF-{pending}", 30)
        db.commit()
    assert net(school.batch()["groups"]) == 1230
    app.dependency_overrides[get_current_user] = lambda: who
    reversed_ = client.post(f"/api/v1/payments/{desk.json()['id']}/reverse/", headers=HEADERS, json={})
    assert reversed_.status_code == 200, reversed_.text
    assert [(g["kind"], g["amount"]) for g in school.batch()["groups"]] == [("REVERSED", "1000")]


def test_a_reversal_is_the_opposite_entry_on_its_own_day(school):
    payment = school.pay(5000, day=YESTERDAY)
    school.batch(YESTERDAY)
    school.reverse(payment)
    assert school.state(YESTERDAY)["pending"] == []
    lines = school.file(school.batch())
    assert [(x["date"], x["compte"], x["debit"], x["credit"]) for x in lines] == [
        (TODAY.isoformat(), "411900", "5000", "0"), (TODAY.isoformat(), "571000", "0", "5000")]


def test_collected_then_reversed_before_any_batch_keeps_both_movements(school):
    school.reverse(school.pay(5000, day=YESTERDAY))
    assert [g["kind"] for g in school.batch(YESTERDAY)["groups"]] == ["RECORDED"]
    assert [g["kind"] for g in school.batch()["groups"]] == ["REVERSED"]


def test_nothing_is_sent_twice(school):
    school.pay()
    school.batch()
    again = school.prepare()
    assert (again.status_code, again.json()["detail"]) == (409, "Aucun mouvement à exporter jusqu'à cette date.")


def test_a_late_entry_goes_to_the_next_batch_with_its_real_day(school):
    school.pay(day=YESTERDAY)
    school.batch()
    school.pay(7000, day=YESTERDAY)
    batch = school.batch()
    assert batch["number"].endswith("-2")
    assert [(g["day"], g["amount"]) for g in batch["groups"]] == [(YESTERDAY.isoformat(), "7000")]


def test_simultaneous_preparations_make_one_batch(school, monkeypatch):
    render = accounting_export.export.render

    def slow(*args):  # entre la lecture des paiements et l'enregistrement : sans verrou, tous liraient les mêmes
        time.sleep(0.5)
        return render(*args)

    monkeypatch.setattr(accounting_export.export, "render", slow)
    for _ in range(10):
        school.pay()
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda _: school.prepare(), range(4)))
    assert codes == [201, 409, 409, 409]
    assert rows("SELECT count(*) FROM accounting_batch_lines WHERE tenant_id = :t", t=school.id) == [(10,)]


def test_the_database_itself_refuses_a_second_export(school):
    school.pay()
    school.batch()
    with pytest.raises(IntegrityError):
        write("""INSERT INTO accounting_batch_lines (id, tenant_id, batch_id, payment_id, kind, day, method, amount)
                 SELECT gen_random_uuid(), tenant_id, batch_id, payment_id, kind, day, method, amount
                 FROM accounting_batch_lines WHERE tenant_id = :t""", t=school.id)


def test_excluded_payments_are_shown_never_rounded(school):
    school.pay(1000)
    school.pay("1000.50")
    school.pay(10, currency="EUR")
    before = school.pay(999, day=START - timedelta(days=1))
    school.reverse(before)
    school.pay(888, day=START - timedelta(days=1))  # avant la date de départ : hors du sujet
    state = school.state()
    assert sorted((x["reason"], x["amount"]) for x in state["excluded"]) == [
        ("BEFORE_START", "999.00"), ("CURRENCY", "10.00"), ("FRACTIONAL", "1000.50")]
    assert state["excluded_count"] == 3
    assert net(school.batch()["groups"]) == 1000


def test_totals_always_match_the_cash_desk(school):
    """Encaissé − annulé = lots + en attente + écartés."""
    made = [school.pay(1000 + i, day=TODAY - timedelta(days=i % 5), method=list(ACCOUNTS)[i % 4]) for i in range(40)]
    exported = net(school.batch(TODAY - timedelta(days=2))["groups"])
    for payment in made[::7]:
        school.reverse(payment)
    school.pay("0.50")
    state = school.state()
    ((total,),) = rows("SELECT sum(amount) FROM payments WHERE tenant_id = :t AND status = 'COMPLETED'", t=school.id)
    assert total == exported + net(state["pending"]) + sum(Decimal(x["amount"]) for x in state["excluded"])
    assert state["mismatches"] == 0


@pytest.mark.parametrize("change", ["amount = 1", "payment_date = payment_date - 1", "payment_method = 'CHECK'",
                                    "status = 'PENDING'"])
def test_a_payment_changed_after_export_is_reported(school, change):
    payment = school.pay()
    school.batch()
    assert school.state()["mismatches"] == 0
    write(f"UPDATE payments SET {change} WHERE id = :i", i=payment)
    assert school.state()["mismatches"] == 1


def test_two_people_are_required(school):
    school.pay()
    batch = school.batch()
    assert batch["can_approve"] is False
    path = f"batches/{batch['id']}/"
    assert school.call("get", f"{path}file/").status_code == 409
    assert school.call("post", f"{path}approve/").status_code == 403
    assert school.call("get", "batches/", user=APPROVER).json()["items"][0]["can_approve"] is True
    assert school.call("post", f"{path}approve/", user=APPROVER).json()["status"] == "APPROVED"
    for decision in ("approve", "cancel"):
        assert school.call("post", f"{path}{decision}/", user=APPROVER).status_code == 409
    with pytest.raises(IntegrityError):
        write("UPDATE accounting_batches SET decided_by_user_id = created_by_user_id WHERE id = :i", i=batch["id"])


def test_a_cancelled_batch_frees_its_movements(school):
    school.pay()
    first = school.batch()
    assert school.call("post", f"batches/{first['id']}/cancel/").json()["status"] == "CANCELLED"
    assert school.call("get", f"batches/{first['id']}/file/").status_code == 409
    second = school.batch()
    assert second["groups"] == first["groups"] and second["number"].endswith("-2")
    assert school.call("get", "batches/").json()["total"] == 2


def test_the_file_never_changes_and_names_nobody(school):
    payment = school.pay()
    batch = school.batch()
    school.file(batch)
    school.reverse(payment)
    assert school.call("put", "settings/", json={**CONFIG, "credit_account": "411111"}).status_code == 200
    first, second = (school.call("get", f"batches/{batch['id']}/file/").text for _ in range(2))
    assert first == second and "411900" in first and "411111" not in first
    for secret in (payment, f"REF-{payment}", school.student, school.bill, "Awa", "Fictif", f"REG-{school.student}"):
        assert secret not in first
    ((downloaded,),) = rows("SELECT first_downloaded_at FROM accounting_batches WHERE id = :i", i=batch["id"])
    assert downloaded is not None
    actions = rows("SELECT action FROM audit_logs WHERE tenant_id = :t AND resource_type = 'ACCOUNTING_BATCH'", t=school.id)
    assert {a for (a,) in actions} == {"PREPARE_ACCOUNTING_BATCH", "APPROVE_ACCOUNTING_BATCH", "DOWNLOAD_ACCOUNTING_BATCH"}


def test_a_missing_account_blocks_the_whole_batch(school):
    school.pay()
    school.pay(method="CARD")
    response = school.prepare()
    assert (response.status_code, response.json()["detail"]) == (409, "Compte comptable manquant pour : carte.")
    assert rows("SELECT count(*) FROM accounting_batches WHERE tenant_id = :t", t=school.id) == [(0,)]


def test_a_failure_halfway_leaves_nothing(school, monkeypatch):
    from app.services import accounting_export as service

    school.pay()
    monkeypatch.setattr(service, "AccountingBatchLine", None)
    try:  # panne simulée après l'écriture du lot : erreur 500 ou exception selon le client de test
        assert school.prepare().status_code == 500
    except ArgumentError:
        pass
    monkeypatch.undo()
    monkeypatch.setattr(settings, "ACCOUNTING_EXPORT_ENABLED", True)
    assert rows("SELECT count(*) FROM accounting_batches WHERE tenant_id = :t", t=school.id) == [(0,)]
    assert school.prepare().status_code == 201


def test_settings_are_required_checked_and_the_start_is_frozen():
    school = Cashier(configured=False)
    school.pay()
    assert school.state()["settings"] is None
    assert school.prepare().status_code == 409
    for wrong in ({"accounts": {"CASH": "57 1"}}, {"accounts": {"BITCOIN": "571000"}}, {"journal": "TROPLONGUE"},
                  {"credit_account": ""}, {"note": "x"}):
        assert school.call("put", "settings/", json={**CONFIG, **wrong}).status_code == 422, wrong
    assert school.call("put", "settings/", json=CONFIG).status_code == 200
    earlier = {**CONFIG, "start_date": (START - timedelta(days=5)).isoformat()}
    assert school.call("put", "settings/", json=earlier).status_code == 200
    school.batch()
    assert school.call("put", "settings/", json=CONFIG).status_code == 409
    assert school.prepare(TODAY + timedelta(days=1)).status_code == 422
    assert school.prepare(START - timedelta(days=6)).status_code == 409


def test_access_is_limited_to_the_finance_staff(school):
    batch_id = uuid.uuid4()
    routes = [("get", "", {}), ("put", "settings/", {"json": CONFIG}), ("get", "batches/", {}),
              ("post", "batches/", {"json": {"day": TODAY.isoformat()}}), ("post", f"batches/{batch_id}/approve/", {}),
              ("post", f"batches/{batch_id}/cancel/", {}), ("get", f"batches/{batch_id}/file/", {})]
    for method, path, extra in routes:
        for role in ("PARENT", "TEACHER", "STUDENT"):
            assert school.call(method, path, role=role, **extra).status_code == 403, (method, path, role)
        app.dependency_overrides.pop(get_current_user, None)
        assert getattr(client, method)(f"{URL}{path}", **extra).status_code == 401, (method, path)


def test_an_account_limited_to_cycles_is_refused():
    from app.core.cycle_routes import Policy, is_classified, policy_for

    routes = [(m, r.path) for r in accounting_export.router.routes for m in r.methods]
    assert len(routes) == 6
    for method, path in routes:
        full = f"{URL.rstrip('/')}{path}"
        assert is_classified(method, full) and policy_for(method, full) == Policy.DENY, full


def test_disabled_by_default(school, monkeypatch):
    assert type(settings).model_fields["ACCOUNTING_EXPORT_ENABLED"].default is False
    monkeypatch.setattr(settings, "ACCOUNTING_EXPORT_ENABLED", False)
    assert school.call("get").json() == {"enabled": False}
    assert school.prepare().status_code == 404
    assert school.call("get", "batches/").status_code == 404


def test_another_school_sees_and_touches_nothing(school):
    school.pay()
    batch = school.batch()
    other = Cashier()
    assert other.state()["pending"] == [] and other.call("get", "batches/").json() == {"items": [], "total": 0}
    for method, action in (("post", "approve"), ("post", "cancel"), ("get", "file")):
        assert other.call(method, f"batches/{batch['id']}/{action}/", user=APPROVER).status_code == 404


def test_row_level_security_with_the_application_role(school):
    """Sans filtre applicatif, avec un rôle soumis à la RLS : rien d'une autre école, ni en lecture ni en écriture."""
    school.pay()
    batch = school.batch()
    role, password = f"essai_{uuid.uuid4().hex[:12]}", uuid.uuid4().hex
    with engine.begin() as db:
        db.execute(text(f"CREATE ROLE {role} LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
        db.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON accounting_batches, accounting_batch_lines TO {role}"))
    restricted = create_engine(make_url(engine.url).set(username=role, password=password))
    try:
        for tenant, expected in ((school.id, 1), (Cashier().id, 0), ("", 0)):
            with restricted.begin() as db:
                db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant})
                for table in ("accounting_batches", "accounting_batch_lines"):
                    assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar() == expected, (tenant, table)
                    if not expected:
                        assert db.execute(text(f"DELETE FROM {table}")).rowcount == 0
        with pytest.raises(ProgrammingError, match="row-level security"), restricted.begin() as db:
            db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(uuid.uuid4())})
            db.execute(text("""INSERT INTO accounting_batch_lines (id, tenant_id, batch_id, payment_id, kind, day, method, amount)
                               VALUES (:a, :t, :b, :a, 'RECORDED', CURRENT_DATE, 'CASH', 1)"""),
                       {"a": str(uuid.uuid4()), "t": school.id, "b": batch["id"]})
    finally:
        restricted.dispose()
        with engine.begin() as db:
            db.execute(text(f"DROP OWNED BY {role}"))
            db.execute(text(f"DROP ROLE {role}"))


def test_ten_thousand_payments(school):
    write("""INSERT INTO payments (id, tenant_id, student_id, invoice_id, amount, payment_method, reference, status,
                                   payment_date, created_at, updated_at)
             SELECT gen_random_uuid(), CAST(:t AS uuid), CAST(:s AS uuid), CAST(:i AS uuid), 1000 + n, 'CASH',
                    CAST(:ref AS text) || n, 'COMPLETED', :d, NOW(), NOW()
             FROM generate_series(1, 10000) n""", ref=f"MASS-{school.id}-", t=school.id, s=school.student, i=school.bill, d=TODAY)
    started = time.perf_counter()
    batch = school.batch()
    elapsed = time.perf_counter() - started
    assert net(batch["groups"]) == sum(1000 + n for n in range(1, 10001))
    assert school.state()["mismatches"] == 0
    print(f"10 000 paiements : lot préparé en {elapsed:.1f} s")
    assert elapsed < 20
