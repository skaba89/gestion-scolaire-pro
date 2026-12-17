"""Cartes QR des élèves : un seul code, celui de la fiche (2026-11-04, BADGE-01).

Avant : la page admin « Badges » et l'impression par lot fabriquaient leur
propre code et l'envoyaient à des routes inexistantes ou à /student-badges/,
qui enregistrait un badge de récompense et jetait le code. Aucune carte
imprimée n'était reconnue au pointage, qui lit `students.card_uid` (borne,
scanner enseignant). En outre GET /school-life/badges/ et
/students-without-badges/ étaient ouverts à tout utilisateur connecté.

Tourne sur SQLite et PostgreSQL (ORM).
"""
import uuid
from datetime import date

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

CARDS = "/api/v1/school-life/student-cards/"
SCAN = "/api/v1/school-life/check-ins/badges/"


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _tenant() -> str:
    tid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Cartes", slug=f"cartes-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
    return tid


def _student(tid: str, first="Ibrahima") -> str:
    sid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"M-{uuid.uuid4().hex[:8]}",
                       first_name=first, last_name="Sylla", date_of_birth=date(2012, 2, 2),
                       gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.commit()
    return sid


def _as(tid: str, role: str) -> dict:
    uid = str(uuid.uuid4())
    user = {"id": uid, "roles": [role], "tenant_id": tid, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': uid, 'tenant_id': tid, 'roles': [role]})}"}


def _card_of(sid: str):
    with SessionLocal() as db:
        return db.query(Student.card_uid).filter(Student.id == sid).scalar()


class TestIssueAndScan:
    def test_issued_card_is_recognised_by_the_check_in_scanner(self):
        tid = _tenant()
        sid = _student(tid)
        resp = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=_as(tid, "SECRETARY"))
        assert resp.status_code == 200, resp.text
        code = resp.json()["cards"][0]["card_uid"]
        assert code and code == _card_of(sid)
        found = client.get(SCAN, params={"qr_code_data": code}, headers=_as(tid, "TENANT_ADMIN"))
        assert found.status_code == 200, found.text
        assert found.json()["student_id"] == sid

    def test_issue_does_not_change_an_existing_card_unless_reissued(self):
        tid = _tenant()
        sid = _student(tid)
        h = _as(tid, "TENANT_ADMIN")
        first = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()["cards"][0]["card_uid"]
        again = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()
        assert again["changed"] == 0 and again["cards"][0]["card_uid"] == first

    def test_reissue_invalidates_the_lost_card(self):
        tid = _tenant()
        sid = _student(tid)
        h = _as(tid, "TENANT_ADMIN")
        old = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()["cards"][0]["card_uid"]
        new = client.post(f"{CARDS}issue/", json={"student_ids": [sid], "reissue": True}, headers=h).json()["cards"][0]["card_uid"]
        assert new != old
        assert client.get(SCAN, params={"qr_code_data": old}, headers=h).json() is None
        assert client.get(SCAN, params={"qr_code_data": new}, headers=h).json()["student_id"] == sid

    def test_revoked_card_is_no_longer_recognised(self):
        tid = _tenant()
        sid = _student(tid)
        h = _as(tid, "TENANT_ADMIN")
        code = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()["cards"][0]["card_uid"]
        assert client.delete(f"{CARDS}{sid}/", headers=h).status_code == 200
        assert _card_of(sid) is None
        assert client.get(SCAN, params={"qr_code_data": code}, headers=h).json() is None

    def test_list_shows_students_with_and_without_card(self):
        tid = _tenant()
        with_card, without = _student(tid, "Awa"), _student(tid, "Binta")
        h = _as(tid, "TENANT_ADMIN")
        client.post(f"{CARDS}issue/", json={"student_ids": [with_card]}, headers=h)
        rows = {r["student_id"]: r["card_uid"] for r in client.get(CARDS, headers=h).json()}
        assert rows[with_card] and rows[without] is None


class TestIsolationAndPermissions:
    def test_student_of_another_school_is_404_and_nothing_changes(self):
        tid, other = _tenant(), _tenant()
        mine, foreign = _student(tid), _student(other)
        resp = client.post(f"{CARDS}issue/", json={"student_ids": [mine, foreign]}, headers=_as(tid, "TENANT_ADMIN"))
        assert resp.status_code == 404, resp.text
        assert _card_of(mine) is None and _card_of(foreign) is None
        assert client.delete(f"{CARDS}{foreign}/", headers=_as(tid, "TENANT_ADMIN")).status_code == 404

    def test_card_of_another_school_is_not_recognised(self):
        tid, other = _tenant(), _tenant()
        foreign = _student(other)
        code = client.post(f"{CARDS}issue/", json={"student_ids": [foreign]}, headers=_as(other, "TENANT_ADMIN")).json()["cards"][0]["card_uid"]
        assert client.get(SCAN, params={"qr_code_data": code}, headers=_as(tid, "TENANT_ADMIN")).json() is None

    @pytest.mark.parametrize("role", ["TEACHER", "STUDENT", "PARENT"])
    def test_roles_without_students_write_cannot_manage_cards(self, role):
        tid = _tenant()
        sid = _student(tid)
        h = _as(tid, role)
        assert client.get(CARDS, headers=h).status_code == 403
        assert client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).status_code == 403
        assert client.delete(f"{CARDS}{sid}/", headers=h).status_code == 403

    @pytest.mark.parametrize("path", ["/api/v1/school-life/badges/", "/api/v1/school-life/students-without-badges/"])
    def test_badge_lists_are_no_longer_open_to_students(self, path):
        tid = _tenant()
        assert client.get(path, headers=_as(tid, "STUDENT")).status_code == 403

    def test_empty_and_oversized_requests_are_400(self):
        tid = _tenant()
        h = _as(tid, "TENANT_ADMIN")
        assert client.post(f"{CARDS}issue/", json={"student_ids": []}, headers=h).status_code == 400
        too_many = [str(uuid.uuid4()) for _ in range(501)]
        assert client.post(f"{CARDS}issue/", json={"student_ids": too_many}, headers=h).status_code == 400


# ── Classe et niveau imprimés sur la carte (badges avec photo et classe) ─────────

from app.models.academic_year import AcademicYear  # noqa: E402
from app.models.classroom import Classroom  # noqa: E402
from app.models.enrollment import Enrollment  # noqa: E402
from app.models.level import Level  # noqa: E402


def _classroom(tid: str, name: str, level: str | None = None) -> tuple[str, str]:
    """Crée (année, niveau facultatif, classe) dans l'établissement ; renvoie (classe, année)."""
    with SessionLocal() as db:
        year = AcademicYear(id=str(uuid.uuid4()), tenant_id=tid, name="2026-2027", code=f"Y-{uuid.uuid4().hex[:6]}",
                            start_date=date(2026, 9, 1), end_date=date(2027, 7, 1))
        db.add(year)
        level_id = None
        if level:
            level_id = str(uuid.uuid4())
            db.add(Level(id=level_id, tenant_id=tid, name=level))
        cid = str(uuid.uuid4())
        db.add(Classroom(id=cid, tenant_id=tid, name=name, level_id=level_id))
        db.commit()
        return cid, str(year.id)


def _enroll(tid: str, sid: str, cid: str, yid: str, status="ACTIVE", when=date(2026, 9, 2)):
    with SessionLocal() as db:
        db.add(Enrollment(tenant_id=tid, student_id=sid, class_id=cid, academic_year_id=yid,
                          status=status, enrollment_date=when))
        db.commit()


class TestCardClassroom:
    def test_list_returns_the_class_and_level_of_the_active_enrollment(self):
        tid = _tenant()
        sid = _student(tid)
        old_cid, old_y = _classroom(tid, "CM1 A", "CM1")
        cid, yid = _classroom(tid, "6e B", "Sixième")
        _enroll(tid, sid, old_cid, old_y, status="WITHDRAWN", when=date(2025, 9, 2))
        _enroll(tid, sid, cid, yid)
        h = _as(tid, "TENANT_ADMIN")
        row = next(r for r in client.get(CARDS, headers=h).json() if r["student_id"] == sid)
        assert row["classroom_name"] == "6e B" and row["level_name"] == "Sixième"
        # Même contrat à l'émission (impression juste après l'attribution du code).
        card = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()["cards"][0]
        assert card["classroom_name"] == "6e B" and card["level_name"] == "Sixième"

    def test_most_recent_active_enrollment_wins(self):
        tid = _tenant()
        sid = _student(tid)
        a, ya = _classroom(tid, "5e A")
        b, yb = _classroom(tid, "4e A")
        _enroll(tid, sid, a, ya, when=date(2025, 9, 2))
        _enroll(tid, sid, b, yb, when=date(2026, 9, 2))
        row = next(r for r in client.get(CARDS, headers=_as(tid, "TENANT_ADMIN")).json() if r["student_id"] == sid)
        assert row["classroom_name"] == "4e A" and row["level_name"] is None

    def test_without_active_enrollment_class_is_null(self):
        tid = _tenant()
        sid = _student(tid)
        cid, yid = _classroom(tid, "3e A", "Troisième")
        _enroll(tid, sid, cid, yid, status="GRADUATED")
        row = next(r for r in client.get(CARDS, headers=_as(tid, "TENANT_ADMIN")).json() if r["student_id"] == sid)
        assert row["classroom_name"] is None and row["level_name"] is None

    def test_class_of_another_school_never_leaks_onto_the_card(self):
        tid, other = _tenant(), _tenant()
        sid = _student(tid)
        foreign_cid, foreign_y = _classroom(other, "Classe Secrète", "Niveau Secret")
        # Inscription corrompue de l'établissement courant vers une classe étrangère,
        # puis inscription de l'autre établissement sur notre élève : aucune ne doit sortir.
        _enroll(tid, sid, foreign_cid, foreign_y)
        _enroll(other, sid, foreign_cid, foreign_y)
        h = _as(tid, "TENANT_ADMIN")
        rows = client.get(CARDS, headers=h).json()
        row = next(r for r in rows if r["student_id"] == sid)
        assert row["classroom_name"] is None and row["level_name"] is None
        assert "Classe Secrète" not in str(rows) and "Niveau Secret" not in str(rows)
        card = client.post(f"{CARDS}issue/", json={"student_ids": [sid]}, headers=h).json()["cards"][0]
        assert card["classroom_name"] is None

    def test_level_of_another_school_is_not_shown(self):
        tid, other = _tenant(), _tenant()
        sid = _student(tid)
        foreign_level = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Level(id=foreign_level, tenant_id=other, name="Niveau Étranger"))
            db.commit()
        cid, yid = _classroom(tid, "2nde C")
        with SessionLocal() as db:
            db.query(Classroom).filter(Classroom.id == cid).update({"level_id": foreign_level})
            db.commit()
        _enroll(tid, sid, cid, yid)
        row = next(r for r in client.get(CARDS, headers=_as(tid, "TENANT_ADMIN")).json() if r["student_id"] == sid)
        assert row["classroom_name"] == "2nde C" and row["level_name"] is None
