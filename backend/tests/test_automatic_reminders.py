"""Relances automatiques : étapes, activation, doublons, plafond SMS. PostgreSQL, aucun envoi réel."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import text

from test_debt_reminders import School, client, postgres_only

from app.core.database import SessionLocal
from app.core.security import get_current_user
from app.main import app
from app.services import automatic_reminders as auto
from app.workers import tasks

URL = "/api/v1/payments/reminders/automation/"
MONDAY = date(2026, 12, 14)
STAGES = [-3, 3, 15]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def execute(sql, **params):
    with SessionLocal() as db:
        result = db.execute(text(sql), params)
        rows = result.mappings().all() if result.returns_rows else None
        db.commit()
        return rows


def log(school):
    return execute("SELECT * FROM payment_reminder_log WHERE tenant_id = :t ORDER BY created_at, stage", t=school.id)


def activate(school, *, since=date(2026, 1, 1), stages=STAGES, sms=0, enabled=True):
    execute("INSERT INTO payment_reminder_settings (tenant_id, enabled, stages, sms_fallback, sms_monthly_cap, activated_on) "
            "VALUES (:t, :e, CAST(:s AS json), :f, :c, :d)",
            t=school.id, e=enabled, s=str(list(stages)), f=sms > 0, c=sms, d=since)


@pytest.fixture
def providers():
    """WhatsApp et SMS simulés : ``outcome`` règle la réponse de WhatsApp."""
    state = SimpleNamespace(outcome=None, sms_ok=True, whatsapp=[], sms=[])

    def whatsapp(self, **kwargs):
        state.whatsapp.append(kwargs)
        if isinstance(state.outcome, Exception):
            raise state.outcome
        return state.outcome or (True, f"wamid.{uuid.uuid4()}", None)

    def sms(self, to_phone, body):
        state.sms.append(body)
        return state.sms_ok
    with patch("app.services.notifications.WhatsAppSender.send_smart_full", whatsapp), \
            patch("app.services.notifications.SMSSender.send", sms):
        yield state


def school_with(*invoices, names=("Awa",), channels=True, **activation):
    school = School()
    if channels:
        execute("UPDATE tenants SET settings = CAST(:s AS json) WHERE id = :t", t=school.id, s=(
            '{"whatsappAccessToken": "x", "whatsappPhoneId": "1", "smsProvider": "android_gateway",'
            ' "androidSmsGatewayUrl": "http://sms.invalid"}'))
    (parent,), students = school.family(*names)
    ids = [school.invoice(students[i % len(students)], **kw) for i, kw in enumerate(invoices)]
    if activation.pop("active", True):
        activate(school, **activation)
    return school, parent, ids


@pytest.mark.parametrize("days, expected", [(-4, None), (-3, -3), (0, -3), (1, None), (3, 3), (6, 3), (7, None),
                                            (14, None), (15, 15), (18, 15), (19, None), (200, None)])
def test_only_the_latest_stage_is_sent_within_the_catch_up_window(days, expected):
    assert auto.reached_stage(MONDAY - timedelta(days=days), MONDAY, STAGES, date(2026, 1, 1)) == expected


def test_stages_older_than_the_activation_are_never_sent():
    due = MONDAY - timedelta(days=5)  # étape +3 atteinte il y a deux jours
    assert auto.reached_stage(due, MONDAY, STAGES, MONDAY - timedelta(days=2)) == 3
    assert auto.reached_stage(due, MONDAY, STAGES, MONDAY - timedelta(days=1)) is None


@postgres_only
def test_nothing_is_sent_by_default_or_when_switched_off(providers):
    for activation in ({"active": False}, {"enabled": False}):
        school, *_ = school_with({"due": MONDAY - timedelta(days=3)}, **activation)
        assert auto.prepare_tenant(school.id, MONDAY) == []
        assert school.id not in auto.enabled_tenants()
        assert log(school) == []


@postgres_only
def test_old_inactive_toggles_do_not_activate_anything():
    school, *_ = school_with({"due": MONDAY - timedelta(days=3)}, active=False)
    execute("""UPDATE tenants SET settings = '{"enableAutoReminders": true, "enablePaymentReminders": true}' WHERE id = :t""",
            t=school.id)
    assert auto.prepare_tenant(school.id, MONDAY) == []


@postgres_only
def test_one_message_per_family_and_never_the_same_stage_twice(providers):
    school, parent, invoices = school_with(
        {"due": MONDAY - timedelta(days=3)}, {"due": MONDAY + timedelta(days=3), "total": 50000.0}, names=("Awa", "Binta"))
    (batch,) = auto.prepare_tenant(school.id, MONDAY)
    assert auto.deliver_batch(school.id, batch) == "SENT"
    (message,) = providers.whatsapp
    assert message["template_vars"][2] == "150 000 GNF" and providers.sms == []
    assert {(str(r["invoice_id"]), r["stage"], r["status"], r["channel"]) for r in log(school)} == {
        (invoices[0], 3, "SENT", "whatsapp"), (invoices[1], -3, "SENT", "whatsapp")}
    # Tâche relancée le même jour, puis le lendemain : rien ne repart.
    assert auto.prepare_tenant(school.id, MONDAY) == []
    assert auto.deliver_batch(school.id, batch) == "ALREADY_PROCESSED"
    assert auto.prepare_tenant(school.id, MONDAY + timedelta(days=1)) == []
    assert len(providers.whatsapp) == 1
    assert len(execute("SELECT 1 FROM notifications WHERE user_id = :p", p=parent)) == 1


@postgres_only
def test_instalments_are_reminded_for_what_the_payments_do_not_cover(providers):
    late, later = MONDAY - timedelta(days=3), MONDAY + timedelta(days=60)
    school, *_ = school_with({"due": later, "paid": 10000.0, "status": "PARTIAL", "schedule": [(30000, late), (70000, later)]})
    (batch,) = auto.prepare_tenant(school.id, MONDAY)
    auto.deliver_batch(school.id, batch)
    assert providers.whatsapp[0]["template_vars"][2:4] == ["20 000 GNF", late.strftime("%d/%m/%Y")]


@postgres_only
def test_a_family_that_paid_before_the_send_receives_nothing(providers):
    school, _, (invoice,) = school_with({"due": MONDAY - timedelta(days=3)})
    (batch,) = auto.prepare_tenant(school.id, MONDAY)
    execute("UPDATE invoices SET paid_amount = total_amount, status = 'PAID' WHERE id = :i", i=invoice)
    assert auto.deliver_batch(school.id, batch) == "SKIPPED"
    assert providers.whatsapp == [] and log(school)[0]["status"] == "SKIPPED"


@postgres_only
def test_switching_off_stops_the_messages_already_queued(providers):
    school, *_ = school_with({"due": MONDAY - timedelta(days=3)})
    (batch,) = auto.prepare_tenant(school.id, MONDAY)
    execute("UPDATE payment_reminder_settings SET enabled = false WHERE tenant_id = :t", t=school.id)
    assert auto.deliver_batch(school.id, batch) == "SKIPPED" and providers.whatsapp == []


@postgres_only
def test_sunday_is_caught_up_on_monday(providers):
    school, *_ = school_with({"due": MONDAY - timedelta(days=4)})  # étape +3 atteinte dimanche
    assert auto.prepare_tenant(school.id, MONDAY - timedelta(days=1)) == []
    assert len(auto.prepare_tenant(school.id, MONDAY)) == 1


@postgres_only
def test_a_family_reminded_by_hand_today_is_left_alone(providers):
    today = date.today()
    school, *_ = school_with({"due": today - timedelta(days=3)})
    assert school.send()[0]["sent"] == 1
    weekday = today if today.weekday() != auto.SUNDAY else today + timedelta(days=1)
    with patch.object(auto, "SUNDAY", 9):
        assert auto.prepare_tenant(school.id, today) == []
        assert weekday and log(school) == []


@postgres_only
def test_refusal_and_missing_phone_keep_the_in_app_notice_only(providers):
    school, parent, _ = school_with({"due": MONDAY - timedelta(days=3)})
    execute("INSERT INTO notification_preferences (id, user_id, tenant_id, grades, absences, messages, homework, events, payments) "
            "VALUES (:id, :u, :t, true, true, true, true, true, false)", id=str(uuid.uuid4()), u=parent, t=school.id)
    other, other_parent, _ = school_with({"due": MONDAY - timedelta(days=3)})
    execute("UPDATE users SET phone = NULL WHERE id = :p", p=other_parent)
    for target in (school, other):
        (batch,) = auto.prepare_tenant(target.id, MONDAY)
        assert auto.deliver_batch(target.id, batch) == "SKIPPED"
        assert log(target)[0]["channel"] == "in_app"
    assert providers.whatsapp == providers.sms == []


@postgres_only
def test_sms_only_after_a_certain_whatsapp_failure_and_when_allowed(providers):
    providers.outcome = (False, None, "refusé")
    silent, *_ = school_with({"due": MONDAY - timedelta(days=3)})
    (batch,) = auto.prepare_tenant(silent.id, MONDAY)
    assert auto.deliver_batch(silent.id, batch) == "FAILED" and providers.sms == []

    allowed, *_ = school_with({"due": MONDAY - timedelta(days=3)}, sms=5)
    (batch,) = auto.prepare_tenant(allowed.id, MONDAY)
    assert auto.deliver_batch(allowed.id, batch) == "SENT"
    (body,) = providers.sms
    assert body.isascii() and len(body) <= 160 and "100 000 GNF" in body

    providers.outcome = TimeoutError("coupure")  # peut-être reçu : surtout pas de SMS en plus
    uncertain, *_ = school_with({"due": MONDAY - timedelta(days=3)}, sms=5)
    (batch,) = auto.prepare_tenant(uncertain.id, MONDAY)
    assert auto.deliver_batch(uncertain.id, batch) == "UNCERTAIN" and len(providers.sms) == 1


@postgres_only
def test_the_sms_cap_holds_with_simultaneous_sends(providers):
    providers.outcome = (False, None, "refusé")
    school = school_with(sms=3)[0]
    for index in range(10):
        _, (student,) = school.family(f"E{index}")
        school.invoice(student, due=MONDAY - timedelta(days=3))
    batches = auto.prepare_tenant(school.id, MONDAY)
    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(lambda b: auto.deliver_batch(school.id, b), batches * 2))
    assert len(providers.sms) == 3 and len(providers.whatsapp) == 10
    assert (results.count("SENT"), results.count("FAILED"), results.count("ALREADY_PROCESSED")) == (3, 7, 10)


@postgres_only
def test_simultaneous_preparations_reserve_each_stage_once(providers):
    school, *_ = school_with({"due": MONDAY - timedelta(days=3)})
    with ThreadPoolExecutor(5) as pool:
        batches = {b for found in pool.map(lambda _: auto.prepare_tenant(school.id, MONDAY), range(5)) for b in found}
    assert len(batches) == len(log(school)) == 1


@postgres_only
@pytest.mark.asyncio
async def test_the_daily_job_isolates_schools_and_failures(providers):
    good, *_ = school_with({"due": MONDAY - timedelta(days=3)})
    bad, *_ = school_with({"due": MONDAY - timedelta(days=3)})
    untouched, *_ = school_with({"due": MONDAY - timedelta(days=3)}, active=False)
    real = auto.prepare_tenant

    def prepare(tenant_id, _today):
        if tenant_id == bad.id:
            raise RuntimeError("panne simulée")
        return real(tenant_id, MONDAY)
    with patch.object(auto, "enabled_tenants", return_value=[bad.id, good.id]), \
            patch.object(auto, "prepare_tenant", prepare), \
            patch("app.core.jobs.enqueue_job", new=AsyncMock(return_value="job")) as queue:
        result = await tasks.send_automatic_payment_reminders({})
    assert (result["queued"], result["failed"]) == (1, 1)
    assert [c.kwargs["tenant_id"] for c in queue.await_args_list] == [good.id]
    assert len(log(good)) == 1 and log(bad) == log(untouched) == []


@postgres_only
def test_expired_subscriptions_are_excluded():
    school, *_ = school_with()
    execute("UPDATE tenants SET subscription_status = 'trialing', trial_ends_at = NOW() + INTERVAL '5 days' WHERE id = :t", t=school.id)
    assert school.id in auto.enabled_tenants()
    execute("UPDATE tenants SET trial_ends_at = NOW() - INTERVAL '5 days' WHERE id = :t", t=school.id)
    assert school.id not in auto.enabled_tenants()


def put(school, **change):
    body = {"enabled": True, "stages": STAGES, "sms_fallback": False, "sms_monthly_cap": 0, **change}
    return client.put(URL, json=body, headers=school.as_role("TENANT_ADMIN"))


@postgres_only
def test_settings_are_off_by_default_and_preview_before_activation():
    today = date.today()
    school, *_ = school_with({"due": today + timedelta(days=5)}, active=False)
    body = client.get(URL, headers=school.as_role("TENANT_ADMIN")).json()
    assert (body["enabled"], body["stages"], body["activated_on"]) == (False, STAGES, None)
    assert len(body["next_days"]) == 7 and sum(d["families"] for d in body["next_days"]) == 1
    simulated = client.get(URL, params={"stages": [30]}, headers=school.as_role("TENANT_ADMIN")).json()
    assert simulated["stages"] == [30] and sum(d["families"] for d in simulated["next_days"]) == 0
    assert log(school) == []


@postgres_only
def test_activation_date_is_set_by_the_server_and_kept():
    school = School()
    assert put(school).json()["activated_on"] == date.today().isoformat()
    execute("UPDATE payment_reminder_settings SET activated_on = '2026-01-01' WHERE tenant_id = :t", t=school.id)
    assert put(school, stages=[5]).json()["activated_on"] == "2026-01-01"
    assert put(school, enabled=False).json()["enabled"] is False
    assert put(school).json()["activated_on"] == date.today().isoformat()
    assert len(execute("SELECT 1 FROM audit_logs WHERE tenant_id = :t AND action = 'UPDATE_REMINDER_AUTOMATION'", t=school.id)) == 4


@postgres_only
@pytest.mark.parametrize("change", [{"stages": []}, {"stages": [3, 3]}, {"stages": [91]}, {"stages": list(range(7))},
                                    {"sms_fallback": True}, {"sms_monthly_cap": -1}])
def test_invalid_settings_are_refused(change):
    school = School()
    assert put(school, **change).status_code == 422
    assert execute("SELECT 1 FROM payment_reminder_settings WHERE tenant_id = :t", t=school.id) == []


@pytest.mark.parametrize("role", ["ACCOUNTANT", "TEACHER", "PARENT"])
def test_settings_are_reserved_to_the_administration(role):
    user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": str(uuid.uuid4()), "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    assert client.get(URL, headers={"Authorization": "Bearer mock-token"}).status_code == 403


def test_settings_need_authentication():
    assert client.get(URL).status_code in (401, 403)
    assert client.put(URL, json={}).status_code in (401, 403)


@postgres_only
def test_both_tables_force_row_security():
    rows = execute("SELECT relname, relrowsecurity AND relforcerowsecurity AS forced FROM pg_class "
                   "WHERE relname IN ('payment_reminder_settings', 'payment_reminder_log')")
    assert len(rows) == 2 and all(r["forced"] for r in rows)
    policies = execute("SELECT qual, with_check FROM pg_policies WHERE tablename LIKE 'payment_reminder_%'")
    assert len(policies) == 2 and all(p["qual"] == p["with_check"] for p in policies)
