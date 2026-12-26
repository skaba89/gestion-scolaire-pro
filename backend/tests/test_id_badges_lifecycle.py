"""Cycle de vie et historique des cartes d'élèves (P15-L3, 2026-12-25).

Chaque carte émise laisse une ligne dans `id_badges` (ACTIVE, puis REPLACED, LOST ou REVOKED),
avec son année, sa date d'expiration, son motif et son auteur. Une carte expirée est refusée à la
borne, et un code déjà émis ne peut pas revenir en circulation.

Données fictives. Tourne sur SQLite et PostgreSQL (ORM) ; les cas borne et RLS exigent PostgreSQL.
"""
import uuid
from datetime import date, timedelta

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, IdBadge, StudentCheckIn  # noqa: E402
from app.models.academic_year import AcademicYear  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

CARDS = "/api/v1/school-life/student-cards/"
STUDENTS = "/api/v1/students/"
DEVICES = "/api/v1/kiosk/devices/"
SCAN = "/api/v1/kiosk/scan/"
postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Borne et RLS : PostgreSQL requis")


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _tenant(*, year_end: date | None = None) -> str:
    tid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Badges", slug=f"badges-{tid[:8]}", type="secondary",
                      country="GN", is_active=True, settings={}))
        db.flush()
        if year_end is not None:
            db.add(AcademicYear(id=str(uuid.uuid4()), tenant_id=tid, name="2026-2027", code=f"Y-{tid[:6]}",
                                start_date=year_end - timedelta(days=300), end_date=year_end, is_current=True))
        db.commit()
    return tid


def _student(tid: str) -> str:
    sid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"M-{uuid.uuid4().hex[:8]}",
                       first_name="Mariama", last_name="Fictive", date_of_birth=date(2012, 3, 3),
                       gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
        db.commit()
    return sid


def _as(tid: str, role: str) -> dict:
    uid = str(uuid.uuid4())
    user = {"id": uid, "roles": [role], "tenant_id": tid, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': uid, 'tenant_id': tid, 'roles': [role]})}"}


def _issue(tid: str, sid: str, *, reissue: bool = False) -> str:
    resp = client.post(f"{CARDS}issue/", json={"student_ids": [sid], "reissue": reissue}, headers=_as(tid, "TENANT_ADMIN"))
    assert resp.status_code == 200, resp.text
    return resp.json()["cards"][0]["card_uid"]


def _badges(tid: str, sid: str) -> list:
    with SessionLocal() as db:
        return [(b.card_uid, b.status, b.end_reason, b.expires_on)
                for b in db.query(IdBadge).filter(IdBadge.tenant_id == tid, IdBadge.student_id == sid)
                .order_by(IdBadge.created_at, IdBadge.issued_at).all()]


class TestLifecycle:
    def test_issue_records_an_active_card_expiring_with_the_school_year(self):
        end = date.today() + timedelta(days=120)
        tid = _tenant(year_end=end)
        sid = _student(tid)
        code = _issue(tid, sid)
        assert _badges(tid, sid) == [(code, "ACTIVE", None, end)]

    def test_card_issued_after_the_school_year_ended_is_usable(self):
        """Année « en cours » déjà terminée : la carte ne doit pas naître expirée."""
        tid = _tenant(year_end=date.today() - timedelta(days=1))
        sid = _student(tid)
        code = _issue(tid, sid)
        assert _badges(tid, sid) == [(code, "ACTIVE", None, None)]

    def test_reissue_closes_the_previous_card_as_replaced(self):
        tid = _tenant()
        sid = _student(tid)
        first = _issue(tid, sid)
        second = _issue(tid, sid, reissue=True)
        rows = {c: (st, reason) for c, st, reason, _ in _badges(tid, sid)}
        assert rows[first] == ("REPLACED", "réémission")
        assert rows[second] == ("ACTIVE", None)

    def test_lost_card_is_closed_with_its_reason_and_a_new_card_is_issued(self):
        tid = _tenant()
        sid = _student(tid)
        old = _issue(tid, sid)
        resp = client.post(f"{CARDS}{sid}/lost/", json={"reason": "perdue à la cantine"}, headers=_as(tid, "SECRETARY"))
        assert resp.status_code == 200, resp.text
        new = resp.json()["card_uid"]
        assert new and new != old
        rows = {c: (st, reason) for c, st, reason, _ in _badges(tid, sid)}
        assert rows[old] == ("LOST", "perdue à la cantine")
        assert rows[new] == ("ACTIVE", None)
        with SessionLocal() as db:
            assert db.query(AuditLog).filter(AuditLog.tenant_id == tid, AuditLog.action == "STUDENT_CARD_LOST").count() == 1

    def test_lost_without_reissue_leaves_the_student_without_card(self):
        tid = _tenant()
        sid = _student(tid)
        _issue(tid, sid)
        resp = client.post(f"{CARDS}{sid}/lost/", json={"reissue": False}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 200, resp.text
        assert resp.json()["card_uid"] is None

    def test_lost_is_409_when_the_student_has_no_card(self):
        tid = _tenant()
        sid = _student(tid)
        resp = client.post(f"{CARDS}{sid}/lost/", json={}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 409

    def test_revoke_keeps_the_card_in_history_as_revoked(self):
        tid = _tenant()
        sid = _student(tid)
        code = _issue(tid, sid)
        assert client.delete(f"{CARDS}{sid}/", headers=_as(tid, "TENANT_ADMIN")).status_code == 200
        assert [(c, st) for c, st, _, _ in _badges(tid, sid)] == [(code, "REVOKED")]

    def test_legacy_card_without_history_is_recorded_before_being_replaced(self):
        tid = _tenant()
        sid = _student(tid)
        legacy = f"SF-ANCIENNE-{uuid.uuid4().hex[:12].upper()}"
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == sid).update({"card_uid": legacy})
            db.commit()
        new = _issue(tid, sid, reissue=True)
        rows = {c: st for c, st, _, _ in _badges(tid, sid)}
        assert rows == {legacy: "REPLACED", new: "ACTIVE"}


class TestManualCardCode:
    def test_a_code_already_issued_can_never_be_reassigned(self):
        tid = _tenant()
        sid = _student(tid)
        old = _issue(tid, sid)
        _issue(tid, sid, reissue=True)
        resp = client.patch(f"{STUDENTS}{sid}/", json={"card_uid": old}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 409, resp.text

    def test_manual_nfc_code_is_recorded_in_history(self):
        tid = _tenant()
        sid = _student(tid)
        nfc = f"04{uuid.uuid4().hex[:12]}"
        resp = client.patch(f"{STUDENTS}{sid}/", json={"card_uid": nfc}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 200, resp.text
        assert [(c, st) for c, st, _, _ in _badges(tid, sid)] == [(nfc, "ACTIVE")]


class TestHistoryAccess:
    def test_history_lists_cards_and_filters_by_status(self):
        tid = _tenant()
        sid = _student(tid)
        _issue(tid, sid)
        client.post(f"{CARDS}{sid}/lost/", json={"reason": "perdue"}, headers=_as(tid, "TENANT_ADMIN"))
        resp = client.get(f"{CARDS}history/", params={"status": "LOST"}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 200, resp.text
        assert [(r["student_id"], r["status"], r["end_reason"]) for r in resp.json()] == [(sid, "LOST", "perdue")]

    def test_history_rejects_an_unknown_status(self):
        tid = _tenant()
        resp = client.get(f"{CARDS}history/", params={"status": "PIRATE"}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 422

    def test_roles_without_students_write_get_403(self):
        tid = _tenant()
        sid = _student(tid)
        for role in ("TEACHER", "PARENT", "STUDENT"):
            h = _as(tid, role)
            assert client.get(f"{CARDS}history/", headers=h).status_code == 403, role
            assert client.post(f"{CARDS}{sid}/lost/", json={}, headers=h).status_code == 403, role

    def test_unauthenticated_is_401(self):
        assert client.get(f"{CARDS}history/").status_code == 401

    def test_another_school_cannot_see_or_declare_lost_a_card(self):
        tid_a, tid_b = _tenant(), _tenant()
        sid_b = _student(tid_b)
        _issue(tid_b, sid_b)
        h_a = _as(tid_a, "TENANT_ADMIN")
        assert client.get(f"{CARDS}history/", headers=h_a).json() == []
        assert client.get(f"{CARDS}history/", params={"student_id": sid_b}, headers=h_a).status_code == 404
        assert client.post(f"{CARDS}{sid_b}/lost/", json={}, headers=h_a).status_code == 404
        assert [st for _, st, _, _ in _badges(tid_b, sid_b)] == ["ACTIVE"]


@postgres_only
class TestKioskExpiry:
    def _device(self, tid: str) -> str:
        resp = client.post(DEVICES, json={"label": "Portail"}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 201, resp.text
        app.dependency_overrides.pop(get_current_user, None)
        return resp.json()["token"]

    def test_expired_card_is_refused_with_410_and_audited(self):
        tid = _tenant(year_end=date.today() + timedelta(days=30))
        sid = _student(tid)
        code = _issue(tid, sid)
        with SessionLocal() as db:
            db.query(IdBadge).filter(IdBadge.card_uid == code).update({"expires_on": date.today() - timedelta(days=1)})
            db.commit()
        token = self._device(tid)
        resp = client.post(SCAN, json={"qr_payload": code, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 410, resp.text
        with SessionLocal() as db:
            assert db.query(StudentCheckIn).filter(StudentCheckIn.student_id == sid).count() == 0
            reasons = [r.details.get("reason") for r in db.query(AuditLog).filter(
                AuditLog.tenant_id == tid, AuditLog.action == "KIOSK_SCAN_REFUSED").all()]
            assert reasons == ["expired_card"]

    def test_card_valid_until_the_end_of_the_school_year_is_accepted(self):
        tid = _tenant(year_end=date.today())
        sid = _student(tid)
        code = _issue(tid, sid)
        token = self._device(tid)
        resp = client.post(SCAN, json={"qr_payload": code, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text


@postgres_only
def test_id_badges_has_forced_rls():
    from sqlalchemy import text
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'id_badges'")).first()
    assert row is not None and row[0] is True and row[1] is True
