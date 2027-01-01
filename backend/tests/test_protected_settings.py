"""SETTINGS-REPLACE-01 / SETTINGS-BILLING-01 : règles académiques, règles LMD, quotas et fin d'abonnement
ne changent que par leur circuit dédié, jamais par les routes générales de réglages."""
import uuid
from datetime import datetime

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.plan_catalog import apply_quota_limits, clear_subscription_ended, mark_subscription_ended  # noqa: E402

STORED = {
    "academic_rules": {"default": {"passing_grade": 10}},
    "lmd_validation_rules": {"revision": "r1", "rules": {"a": 1}},
    "quotas": {"max_students": 500, "max_storage_mb": 1024},
    "subscription_ended_at": "2026-01-01T00:00:00",
    "platform_capacity": {"limits": {"max_students": 700}, "ai_enabled": False},
    "accountingExport": {"start_date": "2027-01-01", "credit_account": "411900"},
}
OTHER = {
    "academic_rules": {"default": {"passing_grade": 0}},
    "lmd_validation_rules": {"revision": "r2", "rules": {}},
    "quotas": {"max_students": None, "max_storage_mb": None},
    "subscription_ended_at": "2099-01-01T00:00:00",
    "platform_capacity": {"limits": {"max_students": None}, "ai_enabled": True},
    "accountingExport": {"start_date": "2020-01-01", "credit_account": "000000"},
}
BILLING = ["quotas", "subscription_ended_at", "platform_capacity", "accountingExport"]
# PATCH /settings/ refuse déjà (422) les règles académiques et LMD ; PATCH /{id}/ les acceptait.
CASES = [("{id}/", key) for key in STORED] + [("settings/", key) for key in BILLING]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school(settings):
    tid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Réglages", slug=f"reg-{tid[:8]}", type="primary", country="GN",
                      is_active=True, settings=settings))
        db.commit()
    return tid


def _settings(tid):
    with SessionLocal() as db:
        return db.get(Tenant, uuid.UUID(tid)).settings


def _patch(tid, path, settings, role="TENANT_ADMIN"):
    user = {"id": str(uuid.uuid4()), "tenant_id": None if role == "SUPER_ADMIN" else tid, "roles": [role],
            "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": [role]})
    resp = client.patch(f"/api/v1/tenants/{path.format(id=tid)}", headers={"Authorization": f"Bearer {token}"},
                        json=settings if path == "settings/" else {"settings": settings})
    assert resp.status_code == 200, resp.text
    return resp.json() if path == "settings/" else resp.json()["settings"]


@pytest.mark.parametrize("erase", [False, True])
@pytest.mark.parametrize("path,key", CASES)
def test_a_protected_value_cannot_be_changed(path, key, erase):
    tid = _school(dict(STORED))
    returned = _patch(tid, path, {"theme": "x", key: None if erase else OTHER[key]})
    assert _settings(tid)[key] == STORED[key]
    assert returned[key] == STORED[key]
    assert _settings(tid)["theme"] == "x"


@pytest.mark.parametrize("path,key", CASES)
def test_a_protected_value_cannot_be_created(path, key):
    tid = _school({"theme": "y"})
    _patch(tid, path, {"theme": "x", key: OTHER[key]})
    assert _settings(tid) == {"theme": "x"}


@pytest.mark.parametrize("key", list(STORED))
def test_an_outdated_screen_does_not_erase_a_protected_value(key):
    tid = _school({key: STORED[key], "theme": "y"})
    _patch(tid, "{id}/", {"theme": "x"})
    assert _settings(tid) == {key: STORED[key], "theme": "x"}


@pytest.mark.parametrize("path,role", [("{id}/", "DIRECTOR"), ("settings/", "DIRECTOR"), ("{id}/", "SUPER_ADMIN")])
def test_every_role_goes_through_the_dedicated_circuit(path, role):
    tid = _school(dict(STORED))
    _patch(tid, path, {"quotas": OTHER["quotas"]}, role=role)
    assert _settings(tid).get("quotas") == STORED["quotas"]


@pytest.mark.parametrize("path", ["{id}/", "settings/"])
def test_the_end_of_the_subscription_cannot_be_prepared_in_advance(path):
    """mark_subscription_ended garde une date déjà présente : la poser à l'avance évitait le blocage."""
    tid = _school({"theme": "y"})
    _patch(tid, path, {"subscription_ended_at": "2099-01-01T00:00:00"})
    with SessionLocal() as db:
        mark_subscription_ended(db.get(Tenant, uuid.UUID(tid)), datetime(2026, 12, 1))
        db.commit()
    assert _settings(tid)["subscription_ended_at"] == "2026-12-01T00:00:00"


def test_billing_still_updates_its_own_values():
    # Une limite propre à l'école l'emporterait sur celle de l'offre (test_platform_capacity.py).
    tid = _school({key: value for key, value in STORED.items() if key != "platform_capacity"})
    with SessionLocal() as db:
        tenant = db.get(Tenant, uuid.UUID(tid))
        apply_quota_limits(tenant, 2000, 50)
        clear_subscription_ended(tenant)
        db.commit()
    assert _settings(tid)["quotas"] == {"max_students": 2000, "max_storage_mb": 50 * 1024}
    assert "subscription_ended_at" not in _settings(tid)


def test_ordinary_settings_are_still_replaced_or_merged():
    tid = _school({"theme": "y", "old": 1})
    _patch(tid, "settings/", {"theme": "x"})
    assert _settings(tid) == {"theme": "x", "old": 1}
    _patch(tid, "{id}/", {"theme": "z"})
    assert _settings(tid) == {"theme": "z"}
