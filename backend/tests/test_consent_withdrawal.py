"""CONSENT-WITHDRAW-01 : retirer un consentement le retire vraiment ; l'historique est conservé."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import get_test_client
from sqlalchemy import text

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Table PostgreSQL (user_consents)")


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school(users=1):
    tenant_id, ids = str(uuid.uuid4()), [str(uuid.uuid4()) for _ in range(users)]
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Consentement", slug=f"con-{tenant_id[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
        for uid in ids:
            db.add(User(id=uid, email=f"c-{uid[:8]}@example.gn", username=f"c-{uid[:8]}", tenant_id=tenant_id,
                        password_hash="x", first_name="A", last_name="B", is_active=True))
        db.commit()
    return tenant_id, ids


def _as(tenant_id, user_id, role="TEACHER"):
    user = {"id": user_id, "tenant_id": tenant_id, "roles": [role], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id, 'tenant_id': tenant_id, 'roles': [role]})}"}


def _record(tenant_id, user_id, given, kind="MARKETING"):
    resp = client.post("/api/v1/consent/record/", headers=_as(tenant_id, user_id),
                       json={"consent_type": kind, "consent_given": given, "details": {"source": "test"}})
    assert resp.status_code == 201, resp.text
    assert resp.json()["consent_given"] is given and resp.json()["consent_type"] == kind
    return resp.json()


def _rows(tenant_id, user_id):
    resp = client.get("/api/v1/consent/", headers=_as(tenant_id, user_id))
    assert resp.status_code == 200, resp.text
    return resp.json()


def _total(tenant_id, user_id):
    resp = client.get("/api/v1/rgpd/stats/", headers=_as(tenant_id, user_id, "TENANT_ADMIN"))
    assert resp.status_code == 200, resp.text
    return resp.json()["totalConsents"]


def _active_grants(tenant_id, user_id):
    return [r for r in _rows(tenant_id, user_id) if r["consent_given"] and r["withdrawal_date"] is None]


def test_withdrawing_leaves_no_active_grant_and_keeps_the_history():
    tenant_id, [uid] = _school()
    _record(tenant_id, uid, True)
    _record(tenant_id, uid, False)
    rows = _rows(tenant_id, uid)
    assert [r["consent_given"] for r in rows] == [False, True]
    assert rows[1]["withdrawal_date"] is not None
    assert _active_grants(tenant_id, uid) == []


def test_a_withdrawn_consent_is_no_longer_counted():
    tenant_id, [uid] = _school()
    _record(tenant_id, uid, True)
    assert _total(tenant_id, uid) == 1
    _record(tenant_id, uid, False)
    assert _total(tenant_id, uid) == 0


def test_repeating_or_renewing_a_choice_counts_once():
    tenant_id, [uid] = _school()
    for given in (True, True, False, True):
        _record(tenant_id, uid, given)
    assert _total(tenant_id, uid) == 1
    assert _rows(tenant_id, uid)[0]["consent_given"] is True


def test_withdrawals_recorded_before_the_fix_are_respected():
    """Lignes anciennes : accord puis retrait, sans date de retrait sur l'accord."""
    tenant_id, [uid] = _school()
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant_id})
        for given, age in ((True, "2 days"), (False, "1 day")):
            conn.execute(text(
                "INSERT INTO user_consents (tenant_id, user_id, consent_type, consent_given, created_at) "
                "VALUES (:t, :u, 'MARKETING', :g, now() - CAST(:age AS interval))"), {"t": tenant_id, "u": uid, "g": given, "age": age})
    assert _total(tenant_id, uid) == 0


def test_a_withdrawal_only_affects_this_person_and_this_type():
    tenant_id, [one, two] = _school(2)
    for uid in (one, two):
        for kind in ("MARKETING", "ANALYTICS"):
            _record(tenant_id, uid, True, kind)
    _record(tenant_id, one, False, "MARKETING")
    assert [r["consent_type"] for r in _active_grants(tenant_id, one)] == ["ANALYTICS"]
    assert len(_active_grants(tenant_id, two)) == 2
    assert _total(tenant_id, one) == 3


def test_another_school_is_unaffected():
    (a, [ua]), (b, [ub]) = _school(), _school()
    _record(a, ua, True)
    _record(b, ub, True)
    _record(a, ua, False)
    assert _total(a, ua) == 0 and _total(b, ub) == 1


def test_simultaneous_choices_leave_at_most_the_last_one_active():
    tenant_id, [uid] = _school()
    headers = _as(tenant_id, uid)

    def choose(given):
        return client.post("/api/v1/consent/record/", headers=headers,
                           json={"consent_type": "MARKETING", "consent_given": given}).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert set(pool.map(choose, [True, False] * 3)) == {201}
    latest = _rows(tenant_id, uid)[0]
    assert _total(tenant_id, uid) == (1 if latest["consent_given"] else 0)
    if not latest["consent_given"]:
        assert _active_grants(tenant_id, uid) == []
