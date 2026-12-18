"""Relances d'impayés : retard calculé, un message par famille, aucun oubli ni doublon.

PostgreSQL uniquement (tables sous RLS). Aucun envoi réel : la file de tâches est simulée.
"""
import uuid
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from conftest import get_test_client

client = get_test_client()

from sqlalchemy import text  # noqa: E402

from app.api.v1.endpoints.finance import payments  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.notifications import Templates  # noqa: E402

postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Tables sous RLS : PostgreSQL requis.")

SEND = "/api/v1/payments/send-reminders/"
PREVIEW = "/api/v1/payments/reminders/preview/"
OVERVIEW = "/api/v1/payments/overview/"
HEADERS = {"Authorization": "Bearer mock-token"}
# Dates relatives calculées à l'import : marges de 10 et 30 jours, insensibles au passage de minuit.
# « Aujourd'hui » exact, lui, est relu au moment de créer la facture (voir School.invoice) : une série
# collectée avant minuit et exécutée après comparait une date de la veille (CI du 18-12, 00:03 UTC).
TODAY = date.today()
DUE_TODAY = "today"
LATE, LATER = TODAY - timedelta(days=10), TODAY + timedelta(days=30)


@pytest.fixture(autouse=True)
def _clear_overrides():
    payments.limiter.reset()  # 3 envois par minute et par adresse : chaque test repart de zéro
    yield
    app.dependency_overrides.pop(get_current_user, None)


class School:
    def __init__(self):
        self.id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Tenant(id=self.id, name="École Relances", slug=f"relance-{self.id[:8]}", type="primary",
                          country="GN", is_active=True, settings={"smtpHost": "smtp.invalid"}))
            db.commit()

    def family(self, *names, parents=1):
        """``parents`` parents liés à un enfant par prénom ; renvoie (parents, enfants)."""
        parent_ids = [str(uuid.uuid4()) for _ in range(parents)]
        student_ids = [str(uuid.uuid4()) for _ in names]
        with SessionLocal() as db:
            for pid in parent_ids:
                db.add(User(id=pid, tenant_id=self.id, email=f"{pid}@example.invalid", username=f"p-{pid}",
                            password_hash="x", first_name="Parent", last_name="Fictif", phone="+224620000000",
                            is_active=True))
            for sid, name in zip(student_ids, names):
                db.add(Student(id=sid, tenant_id=self.id, registration_number=f"REG-{sid}", first_name=name,
                               last_name="Fictif", date_of_birth=date(2012, 1, 1), gender=Gender.MALE,
                               status=StudentStatus.ACTIVE))
            db.flush()
            for sid in student_ids:
                for pid in parent_ids:
                    db.execute(text(
                        "INSERT INTO parent_students (id, tenant_id, student_id, parent_id, relation_type, created_at, updated_at) "
                        "VALUES (:id, :t, :s, :p, 'parent', NOW(), NOW())"
                    ), {"id": str(uuid.uuid4()), "t": self.id, "s": sid, "p": pid})
            db.commit()
        return parent_ids, student_ids

    def invoice(self, student, total=100000.0, paid=0.0, status="PENDING", due=LATE, schedule=()):
        if due == DUE_TODAY:
            due = date.today()
        iid = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Invoice(id=iid, tenant_id=self.id, student_id=student, invoice_number=f"F-{iid[:8]}",
                           issue_date=TODAY - timedelta(days=60), due_date=due, subtotal=total, total_amount=total,
                           paid_amount=paid, status=InvoiceStatus(status)))
            db.flush()
            for number, (amount, day) in enumerate(schedule, 1):
                db.execute(text(
                    "INSERT INTO payment_schedules (id, tenant_id, invoice_id, installment_number, amount, due_date, status) "
                    "VALUES (:id, :t, :i, :n, :a, :d, 'PENDING')"
                ), {"id": str(uuid.uuid4()), "t": self.id, "i": iid, "n": number, "a": amount, "d": day})
            db.commit()
        return iid

    def as_role(self, role="ACCOUNTANT"):
        user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": self.id, "_cycle_ids": None}
        app.dependency_overrides[get_current_user] = lambda: user
        return HEADERS

    def send(self, queue_result="job", **payload):
        queue = AsyncMock(return_value=queue_result)
        with patch("app.core.jobs.enqueue_job", new=queue):
            response = client.post(SEND, json=payload, headers=self.as_role())
        assert response.status_code == 200, response.text
        calls = queue.await_args_list
        return (response.json(), [c.kwargs for c in calls if c.args[0] == "send_whatsapp_notification"],
                [c.kwargs["deliveries"] for c in calls if c.args[0] == "deliver_payment_reminders"])

    def preview(self):
        response = client.get(PREVIEW, headers=self.as_role())
        assert response.status_code == 200, response.text
        return response.json()


@postgres_only
@pytest.mark.parametrize("case, invoice, amount", [
    ("payée en partie", dict(paid=40000.0, status="PARTIAL"), 60000.0),
    ("en attente", dict(), 100000.0),
    ("envoyée", dict(status="SENT"), 100000.0),
    ("statut repris", dict(status="OVERDUE", due=LATER), 100000.0),
    ("pas encore échue", dict(due=LATER), 0.0),
    ("échue aujourd'hui", dict(due=DUE_TODAY), 0.0),
    ("brouillon", dict(status="DRAFT"), 0.0),
    ("annulée", dict(status="CANCELLED"), 0.0),
    ("soldée", dict(paid=100000.0, status="PAID"), 0.0),
    ("soldée sans statut", dict(paid=100000.0), 0.0),
    ("une tranche échue", dict(due=LATER, schedule=[(30000, LATE), (70000, LATER)]), 30000.0),
    ("tranche échue payée en partie",
     dict(due=LATER, paid=10000.0, status="PARTIAL", schedule=[(30000, LATE), (70000, LATER)]), 20000.0),
    ("tranche échue réglée",
     dict(due=LATER, paid=30000.0, status="PARTIAL", schedule=[(30000, LATE), (70000, LATER)]), 0.0),
    ("échéancier plus long que l'échéance", dict(due=LATE, schedule=[(30000, LATE), (70000, LATER)]), 30000.0),
    ("part hors échéancier échue",
     dict(due=LATE, paid=10000.0, status="PARTIAL", schedule=[(30000, LATER)]), 60000.0),
    ("tout échu, échéancier incomplet", dict(due=LATE, schedule=[(30000, LATE), (50000, LATE)]), 100000.0),
])
def test_overdue_amount_is_computed(case, invoice, amount):
    school = School()
    _, (student,) = school.family("Awa")
    school.invoice(student, **invoice)
    body = school.preview()
    assert body["amounts"] == ([{"currency": "GNF", "amount": amount}] if amount else []), case
    # Le tableau de bord et la relance partagent le même calcul.
    overview = client.get(OVERVIEW, headers=school.as_role()).json()
    assert overview["overdue_invoices"] == (1 if amount else 0), case


@postgres_only
def test_one_message_per_family_with_the_detail_of_each_child():
    school = School()
    (parent,), (awa, binta) = school.family("Awa", "Binta")
    oldest = school.invoice(awa, 100000.0, 40000.0, "PARTIAL", due=LATE - timedelta(days=5))
    school.invoice(awa, 20000.0)
    school.invoice(binta, 50000.0)
    body, whatsapp, batches = school.send()
    assert (body["sent"], body["invoices"], body["queued"]) == (1, 3, 1)
    (message,), ((delivery,),) = whatsapp, batches
    assert message["parent_id"] == parent
    assert message["body_vars"][1:3] == [f"F-{oldest[:8]} et 2 autres", "130 000 GNF"]
    assert "Awa Fictif : 80 000 GNF" in message["fallback_text"]
    assert "Binta Fictif : 50 000 GNF" in message["fallback_text"]
    assert len(delivery["details"]) == 2 and delivery["_skip_whatsapp"] is True


@postgres_only
def test_every_family_is_reached_beyond_one_hundred():
    school = School()
    for index in range(130):
        _, (student,) = school.family(f"E{index}")
        school.invoice(student)
    assert school.preview()["families"] == 130
    body, whatsapp, batches = school.send()
    assert body["sent"] == body["channels"]["in_app"] == len(whatsapp) == 130
    assert sum(map(len, batches)) == 130 and max(map(len, batches)) <= 25


@postgres_only
def test_the_same_reminder_is_not_sent_twice_the_same_day():
    school = School()
    _, (student,) = school.family("Awa")
    invoice = school.invoice(student)
    assert school.send()[0]["sent"] == 1
    assert (school.preview()["families"], school.preview()["already_sent"]) == (0, 1)
    again, whatsapp, batches = school.send()
    assert (again["sent"], again["already_sent"], whatsapp, batches) == (0, 1, [], [])
    # Un versement change le solde : une nouvelle relance, exacte, redevient possible.
    with SessionLocal() as db:
        db.execute(text("UPDATE invoices SET paid_amount = 30000, status = 'PARTIAL' WHERE id = :i"), {"i": invoice})
        db.commit()
    body, (message,), _ = school.send()
    assert body["sent"] == 1 and message["body_vars"][2] == "70 000 GNF"


@postgres_only
def test_a_send_already_running_is_refused():
    school = School()
    _, (student,) = school.family("Awa")
    school.invoice(student)
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"payment_reminders:{school.id}"})
        with patch("app.core.jobs.enqueue_job", new=AsyncMock(return_value="job")) as queue:
            response = client.post(SEND, json={}, headers=school.as_role())
        assert response.status_code == 409 and queue.await_count == 0
        conn.rollback()
    assert school.send()[0]["sent"] == 1


@postgres_only
def test_a_parent_who_refused_payment_messages_only_gets_the_in_app_notice():
    school = School()
    (parent,), (student,) = school.family("Awa")
    school.invoice(student)
    with SessionLocal() as db:
        db.execute(text(
            "INSERT INTO notification_preferences (id, user_id, tenant_id, grades, absences, messages, homework, events, payments) "
            "VALUES (:id, :u, :t, true, true, true, true, true, false)"
        ), {"id": str(uuid.uuid4()), "u": parent, "t": school.id})
        db.commit()
    assert school.preview()["opted_out"] == 1
    body, whatsapp, batches = school.send()
    assert (body["channels"]["in_app"], whatsapp, batches) == (1, [], [])


@postgres_only
def test_each_linked_parent_is_reached_and_the_amount_is_counted_once():
    school = School()
    parents, (student,) = school.family("Awa", parents=2)
    school.invoice(student)
    body = school.preview()
    assert (body["families"], body["invoices"], body["amounts"][0]["amount"]) == (2, 1, 100000.0)
    assert {m["parent_id"] for m in school.send()[1]} == set(parents)


@postgres_only
def test_a_child_without_parent_is_reported_not_counted_as_sent():
    school = School()
    _, (student,) = school.family("Awa", parents=0)
    school.invoice(student)
    body, whatsapp, _ = school.send()
    assert (body["sent"], body["students_without_parent"], whatsapp) == (0, 1, [])


@postgres_only
def test_queue_down_falls_back_without_trying_every_family():
    school = School()
    for name in ("Awa", "Binta", "Cire"):
        _, (student,) = school.family(name)
        school.invoice(student)
    with patch("app.api.v1.endpoints.finance.payments._deliver_reminders_background") as deliver:
        _, whatsapp, batches = school.send(queue_result=None)
    assert len(whatsapp) == 1 and len(batches) == 1
    deliver.assert_called_once()
    assert [d["_skip_whatsapp"] for d in deliver.call_args.args[1]] == [False] * 3


@postgres_only
def test_chosen_invoices_can_be_reminded_before_the_due_date():
    school = School()
    _, (student,) = school.family("Awa")
    chosen = school.invoice(student, 80000.0, due=LATER)
    school.invoice(student, 50000.0)
    _, (message,), _ = school.send(invoice_ids=[chosen])
    assert message["body_vars"][2] == "80 000 GNF"


@postgres_only
def test_another_school_is_never_reached():
    school, other = School(), School()
    _, (foreign,) = other.family("Awa")
    foreign_invoice = other.invoice(foreign)
    assert school.preview()["families"] == 0
    assert school.send()[0]["sent"] == 0
    assert school.send(invoice_ids=[foreign_invoice])[0]["sent"] == 0


@postgres_only
def test_malformed_or_too_long_list_is_refused():
    school = School()
    for ids, expected in ((["pas-un-uuid"], 404), ([str(uuid.uuid4())] * 501, 422)):
        assert client.post(SEND, json={"invoice_ids": ids}, headers=school.as_role()).status_code == expected


@pytest.mark.parametrize("role", ["PARENT", "STUDENT", "TEACHER"])
def test_preview_is_refused_to_roles_that_cannot_send(role):
    user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": str(uuid.uuid4()), "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    assert client.get(PREVIEW, headers=HEADERS).status_code == 403


def test_preview_needs_authentication():
    assert client.get(PREVIEW).status_code in (401, 403)


def test_family_detail_is_escaped_in_the_email():
    msg = Templates.payment_reminder("P", "Awa", "F-1 et 1 autre", "10 GNF", "01/12/2026", "École",
                                     details=["<script>x</script> : 10 GNF"])
    assert "<script>" not in msg["html"] and "&lt;script&gt;" in msg["html"]
    assert "<ul>" not in Templates.payment_reminder("P", "Awa", "F-1", "10 GNF", "01/12/2026", "École")["html"]
