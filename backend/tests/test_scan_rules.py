"""Règles de pointage (P15-L6) : bornes des réglages et calcul du retard ; correction auditée."""
import uuid
from datetime import date, datetime, time, timedelta

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, StudentCheckIn  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import scan_rules  # noqa: E402

URL = "/api/v1/school-life/check-ins/"
WHEN = datetime(2026, 12, 1, 8, 0)


@pytest.mark.parametrize("value,expected", [(None, 15), ("20", 15), (True, 15), (-1, 15), (9999, 15), (0, 0), (30, 30)])
def test_late_threshold_falls_back_on_bad_values(value, expected):
    assert scan_rules.late_threshold_minutes({"lateThresholdMinutes": value}) == expected


def test_late_minutes_start_after_the_threshold():
    day = datetime(2026, 12, 1)
    assert scan_rules.late_minutes(day.replace(hour=7, minute=50), time(8), 15) == 0
    assert scan_rules.late_minutes(day.replace(hour=8, minute=15), time(8), 15) == 0
    assert scan_rules.late_minutes(day.replace(hour=8, minute=16), time(8), 15) == 16


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _check_in() -> tuple[str, str]:
    tid, sid, cid = (str(uuid.uuid4()) for _ in range(3))
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École", slug=f"scan-{tid[:8]}", type="primary", country="GN", is_active=True, settings={}))
        db.flush()
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"M-{sid[:8]}", first_name="Awa", last_name="Fictive",
                       date_of_birth=date(2014, 1, 1), gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
        db.flush()
        db.add(StudentCheckIn(id=cid, tenant_id=tid, student_id=sid, checked_at=WHEN, direction="IN", source="KIOSK"))
        db.commit()
    return tid, cid


def _as(tid: str, role: str = "SECRETARY") -> dict:
    uid = str(uuid.uuid4())
    user = {"id": uid, "roles": [role], "tenant_id": tid, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': uid, 'tenant_id': tid, 'roles': [role]})}"}


def _audit(tid: str, action: str) -> dict:
    with SessionLocal() as db:
        return db.query(AuditLog).filter(AuditLog.tenant_id == tid, AuditLog.action == action).one().details


def test_correction_changes_the_check_in_and_logs_both_values():
    tid, cid = _check_in()
    resp = client.patch(f"{URL}{cid}/", json={"direction": "OUT", "checked_at": "2026-12-01T09:30:00Z", "reason": "mauvais sens"},
                        headers=_as(tid))
    assert resp.status_code == 200, resp.text
    assert resp.json()["direction"] == "OUT" and resp.json()["checked_at"].startswith("2026-12-01T09:30:00")
    details = _audit(tid, "CHECK_IN_CORRECTED")
    assert (details["before"]["direction"], details["after"]["direction"]) == ("IN", "OUT")
    assert details["before"]["checked_at"] == WHEN.isoformat() and details["reason"] == "mauvais sens"


@pytest.mark.parametrize("body", [
    {"direction": "OUT"},                                                       # motif absent
    {"reason": "rien à changer"},                                               # aucune modification
    {"reason": "sens inconnu", "direction": "SIDE"},
    {"reason": "trop loin", "checked_at": (WHEN - timedelta(days=2)).isoformat()},
    {"reason": "futur", "checked_at": "2099-01-01T00:00:00"},
])
def test_invalid_corrections_are_refused_without_effect(body):
    tid, cid = _check_in()
    assert client.patch(f"{URL}{cid}/", json=body, headers=_as(tid)).status_code == 422
    with SessionLocal() as db:
        row = db.get(StudentCheckIn, uuid.UUID(cid))
        assert (row.direction, row.checked_at) == ("IN", WHEN)


def test_cancel_removes_the_check_in_and_keeps_it_in_the_log():
    tid, cid = _check_in()
    assert client.post(f"{URL}{cid}/cancel/", json={"reason": "carte prêtée"}, headers=_as(tid)).status_code == 200
    with SessionLocal() as db:
        assert db.get(StudentCheckIn, uuid.UUID(cid)) is None
    assert _audit(tid, "CHECK_IN_CANCELLED")["before"]["checked_at"] == WHEN.isoformat()


def test_only_card_managers_of_the_same_school_may_correct():
    tid, cid = _check_in()
    other, _ = _check_in()
    body = {"direction": "OUT", "reason": "tentative"}
    for method, url in (("PATCH", f"{URL}{cid}/"), ("POST", f"{URL}{cid}/cancel/")):
        for role in ("TEACHER", "PARENT", "STUDENT"):
            assert client.request(method, url, json=body, headers=_as(tid, role)).status_code == 403, role
        assert client.request(method, url, json=body, headers=_as(other)).status_code == 404
        app.dependency_overrides.pop(get_current_user, None)
        assert client.request(method, url, json=body).status_code == 401
