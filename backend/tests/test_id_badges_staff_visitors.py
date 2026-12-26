"""Badges du personnel et des visiteurs, et vérification d'un badge (P15-L5, 2026-12-26).

Données fictives. SQLite et PostgreSQL (ORM) ; les contraintes de la migration exigent PostgreSQL.
"""
import uuid
from datetime import date, timedelta

import pytest
from conftest import get_test_client

client = get_test_client()

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, IdBadge  # noqa: E402
from app.models.academic_year import AcademicYear  # noqa: E402
from app.models.employee import Employee  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

API = "/api/v1/id-badges/"
STAFF, VISITORS, VERIFY = f"{API}staff/", f"{API}visitors/", f"{API}verify/"
postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Contraintes de migration : PostgreSQL")


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _tenant(year_end: date | None = None) -> str:
    tid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Badges", slug=f"staff-{tid[:8]}", type="secondary",
                      country="GN", is_active=True, settings={}))
        db.flush()
        if year_end:
            db.add(AcademicYear(id=str(uuid.uuid4()), tenant_id=tid, name="2026-2027", code=f"Y-{tid[:6]}",
                                start_date=year_end - timedelta(days=300), end_date=year_end, is_current=True))
        db.commit()
    return tid


def _employee(tid: str, *, active: bool = True) -> str:
    eid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Employee(id=eid, tenant_id=tid, employee_number=f"E-{eid[:8]}", first_name="Sékou",
                        last_name="Fictif", job_title="Gardien", hire_date=date(2024, 9, 1), is_active=active,
                        phone="+224000000000", bank_iban="IBAN-FICTIF"))
        db.commit()
    return eid


def _as(tid: str, role: str = "TENANT_ADMIN") -> dict:
    uid = str(uuid.uuid4())
    user = {"id": uid, "roles": [role], "tenant_id": tid, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': uid, 'tenant_id': tid, 'roles': [role]})}"}


def _issue(tid: str, eid: str, **body) -> dict:
    resp = client.post(f"{STAFF}issue/", json={"employee_ids": [eid], **body}, headers=_as(tid))
    assert resp.status_code == 200, resp.text
    return resp.json()["badges"][0]


def _visitor(tid: str, name="Fanta Fictive") -> dict:
    resp = client.post(VISITORS, json={"visitor_name": name, "visitor_host": "Direction"}, headers=_as(tid))
    assert resp.status_code == 201, resp.text
    return resp.json()


def _verify(tid: str, code: str):
    return client.post(VERIFY, json={"code": code}, headers=_as(tid))


def _set(badge_id: str, **values) -> None:
    with SessionLocal() as db:
        db.query(IdBadge).filter(IdBadge.id == badge_id).update(values)
        db.commit()


class TestStaff:
    def test_issue_expires_with_the_school_year_and_exposes_no_private_data(self):
        end = date.today() + timedelta(days=100)
        tid = _tenant(end)
        badge = _issue(tid, _employee(tid), category="SECURITY")
        assert badge["card_uid"].startswith("SP-") and badge["category"] == "SECURITY"
        assert badge["expires_on"] == end.isoformat()
        listed = client.get(STAFF, headers=_as(tid))
        assert listed.status_code == 200 and listed.json()[0]["card_uid"] == badge["card_uid"]
        assert "IBAN-FICTIF" not in listed.text and "+224" not in listed.text

    def test_issue_keeps_the_card_unless_reissued(self):
        tid = _tenant()
        eid = _employee(tid)
        first = _issue(tid, eid)
        assert _issue(tid, eid)["card_uid"] == first["card_uid"]
        second = _issue(tid, eid, reissue=True)
        assert second["card_uid"] != first["card_uid"]
        assert _verify(tid, first["card_uid"]).json()["status"] == "REPLACED"
        assert _verify(tid, second["card_uid"]).json()["valid"] is True

    def test_expired_badge_is_renewed(self):
        tid = _tenant()
        eid = _employee(tid)
        old = _issue(tid, eid)
        _set(old["badge_id"], expires_on=date.today() - timedelta(days=1))
        new = _issue(tid, eid)
        assert new["card_uid"] != old["card_uid"]
        with SessionLocal() as db:
            assert db.query(IdBadge.status).filter(IdBadge.id == old["badge_id"]).scalar() == "EXPIRED"

    def test_lost_badge_stops_working(self):
        tid = _tenant()
        eid = _employee(tid)
        badge = _issue(tid, eid)
        url = f"{STAFF}{eid}/end/"
        assert client.post(url, json={"status": "LOST", "reason": "perdu"}, headers=_as(tid)).status_code == 200
        body = _verify(tid, badge["card_uid"]).json()
        assert (body["valid"], body["status"]) == (False, "LOST")
        assert client.post(url, json={"status": "LOST"}, headers=_as(tid)).status_code == 409

    def test_inactive_employee_gets_no_badge_and_an_old_one_is_refused(self):
        tid = _tenant()
        gone = _employee(tid, active=False)
        assert client.post(f"{STAFF}issue/", json={"employee_ids": [gone]}, headers=_as(tid)).status_code == 404
        eid = _employee(tid)
        badge = _issue(tid, eid)
        with SessionLocal() as db:
            db.query(Employee).filter(Employee.id == eid).update({"is_active": False})
            db.commit()
        body = _verify(tid, badge["card_uid"]).json()
        assert (body["valid"], body["status"]) == (False, "HOLDER_INACTIVE")

    def test_batch_with_another_school_is_all_or_nothing(self):
        tid, other = _tenant(), _tenant()
        mine, theirs = _employee(tid), _employee(other)
        resp = client.post(f"{STAFF}issue/", json={"employee_ids": [mine, theirs]}, headers=_as(tid))
        assert resp.status_code == 404
        assert client.get(STAFF, headers=_as(tid)).json()[0]["card_uid"] is None


class TestVisitors:
    def test_badge_is_valid_today_only(self):
        tid = _tenant()
        badge = _visitor(tid)
        assert badge["card_uid"].startswith("SV-") and badge["expires_on"] == date.today().isoformat()
        assert _verify(tid, badge["card_uid"]).json()["valid"] is True
        _set(badge["badge_id"], expires_on=date.today() - timedelta(days=1))
        body = _verify(tid, badge["card_uid"]).json()
        assert (body["valid"], body["status"]) == (False, "EXPIRED")
        assert client.get(VISITORS, headers=_as(tid)).json() == []

    def test_client_cannot_choose_the_validity(self):
        tid = _tenant()
        resp = client.post(VISITORS, json={"visitor_name": "X", "expires_on": "2099-01-01"}, headers=_as(tid))
        assert resp.json()["expires_on"] == date.today().isoformat()

    def test_blank_name_is_rejected(self):
        assert client.post(VISITORS, json={"visitor_name": "   "}, headers=_as(_tenant())).status_code == 422

    def test_departure_ends_the_badge_once(self):
        tid = _tenant()
        badge = _visitor(tid)
        url = f"{VISITORS}{badge['badge_id']}/end/"
        assert client.post(url, json={}, headers=_as(tid)).json()["status"] == "REVOKED"
        assert client.post(url, json={}, headers=_as(tid)).status_code == 409
        assert _verify(tid, badge["card_uid"]).json()["valid"] is False


class TestVerify:
    def test_student_card_and_inactive_student(self):
        tid = _tenant()
        sid, code = str(uuid.uuid4()), f"SF-{uuid.uuid4().hex[:20].upper()}"
        with SessionLocal() as db:
            db.add(Student(id=sid, tenant_id=tid, registration_number=f"M-{sid[:8]}", first_name="Awa",
                           last_name="Fictive", date_of_birth=date(2012, 1, 1), gender=Gender.FEMALE,
                           status=StudentStatus.ACTIVE, card_uid=code, photo_url="/uploads/fictif.png"))
            db.commit()
        checked = _verify(tid, code).json()
        assert (checked["valid"], checked["photo_url"]) == (True, "/uploads/fictif.png")
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == sid).update({"status": StudentStatus.DROPPED_OUT})
            db.commit()
        assert _verify(tid, code).json()["status"] == "HOLDER_INACTIVE"

    def test_unknown_code_is_404_and_audited_without_the_code(self):
        tid = _tenant()
        assert _verify(tid, "SV-INCONNU-123").status_code == 404
        with SessionLocal() as db:
            rows = db.query(AuditLog).filter(AuditLog.tenant_id == tid, AuditLog.action == "BADGE_VERIFY_REFUSED").all()
            assert [r.details for r in rows] == [{"reason": "unknown"}]


class TestAccess:
    def test_another_school_sees_nothing(self):
        tid, other = _tenant(), _tenant()
        eid = _employee(tid)
        staff, visitor = _issue(tid, eid), _visitor(tid)
        assert client.get(STAFF, headers=_as(other)).json() == []
        assert client.get(VISITORS, headers=_as(other)).json() == []
        assert client.post(f"{STAFF}{eid}/end/", json={}, headers=_as(other)).status_code == 404
        assert client.post(f"{VISITORS}{visitor['badge_id']}/end/", json={}, headers=_as(other)).status_code == 404
        for code in (staff["card_uid"], visitor["card_uid"]):
            assert _verify(other, code).status_code == 404
            assert _verify(tid, code).json()["valid"] is True

    @pytest.mark.parametrize("role", ["TEACHER", "PARENT", "STUDENT"])
    def test_unauthorised_roles_get_403(self, role):
        tid = _tenant()
        h = _as(tid, role)
        any_id = str(uuid.uuid4())
        assert client.get(STAFF, headers=h).status_code == 403
        assert client.post(f"{STAFF}issue/", json={"employee_ids": [any_id]}, headers=h).status_code == 403
        assert client.post(f"{STAFF}{any_id}/end/", json={}, headers=h).status_code == 403
        assert client.get(VISITORS, headers=h).status_code == 403
        assert client.post(VISITORS, json={"visitor_name": "X"}, headers=h).status_code == 403
        assert client.post(f"{VISITORS}{any_id}/end/", json={}, headers=h).status_code == 403
        assert client.post(VERIFY, json={"code": "X"}, headers=h).status_code == 403

    def test_unauthenticated_is_401(self):
        assert client.get(STAFF).status_code == 401
        assert client.get(VISITORS).status_code == 401
        assert client.post(VERIFY, json={"code": "X"}).status_code == 401


@postgres_only
class TestConstraints:
    def test_only_one_active_badge_per_employee(self):
        tid = _tenant()
        eid = _employee(tid)
        _issue(tid, eid)
        with SessionLocal() as db, pytest.raises(IntegrityError):
            db.add(IdBadge(tenant_id=tid, holder_type="STAFF", employee_id=eid, card_uid="SP-DOUBLON", status="ACTIVE"))
            db.commit()

    def test_a_visitor_badge_always_has_a_name_and_an_expiry(self):
        tid = _tenant()
        with SessionLocal() as db, pytest.raises(IntegrityError):
            db.add(IdBadge(tenant_id=tid, holder_type="VISITOR", visitor_name="X", card_uid="SV-SANS-FIN", status="ACTIVE"))
            db.commit()

    def test_rls_is_still_forced(self):
        with engine.connect() as conn:
            assert tuple(conn.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname='id_badges'")).first()) == (True, True)
