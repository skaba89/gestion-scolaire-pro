"""SUPER_ADMIN manual subscription plan change (PATCH /platform/tenants/{id}/subscription/).

The requirement: super admin can change a tenant's plan, but "free" must
never be an accepted value — only starter/pro/enterprise exist.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.plan_catalog import (  # noqa: E402
    ACCESS_BLOCKED, ACCESS_FULL, ACCESS_READ_ONLY, ENDED_AT_KEY, subscription_access,
)

NOW = datetime.now(timezone.utc).replace(tzinfo=None)

HEADERS = {"Authorization": "Bearer mock-token"}
SUPER_ADMIN = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}


def _make_tenant() -> str:
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(
            id=tenant_id,
            name="Ecole Subscription Test",
            slug=f"sub-test-{tenant_id[:8]}",
            type="SCHOOL",
            country="GN",
            is_active=True,
            subscription_plan="starter",
            settings={},
        ))
        db.commit()
    return tenant_id


def _as(user: dict):
    app.dependency_overrides[get_current_user] = lambda: user
    return client


def test_super_admin_can_change_plan():
    tenant_id = _make_tenant()
    try:
        resp = _as(SUPER_ADMIN).patch(
            f"/api/v1/platform/tenants/{tenant_id}/subscription/",
            json={"plan": "enterprise"},
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["subscription_plan"] == "enterprise"
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        assert tenant.subscription_plan == "enterprise"


def test_free_plan_is_always_rejected():
    tenant_id = _make_tenant()
    try:
        resp = _as(SUPER_ADMIN).patch(
            f"/api/v1/platform/tenants/{tenant_id}/subscription/",
            json={"plan": "free"},
            headers=HEADERS,
        )
        assert resp.status_code == 422, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        assert tenant.subscription_plan == "starter"  # unchanged


def test_non_super_admin_cannot_change_plan():
    tenant_id = _make_tenant()
    tenant_admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}
    try:
        resp = _as(tenant_admin).patch(
            f"/api/v1/platform/tenants/{tenant_id}/subscription/",
            json={"plan": "enterprise"},
            headers=HEADERS,
        )
        assert resp.status_code == 403, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _patch(tenant_id, user=SUPER_ADMIN, **body):
    try:
        return _as(user).patch(f"/api/v1/platform/tenants/{tenant_id}/subscription/", json=body, headers=HEADERS)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _state(tenant_id):
    with SessionLocal() as db:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).one()
        return t.subscription_status, t.trial_ends_at, (t.settings or {}).get(ENDED_AT_KEY), subscription_access(t, NOW, 15)[0]


def _lapsed_trial(**values):
    """Cas de production du 2026-12-27 : essai fini depuis plus de 15 jours, établissement bloqué."""
    tenant_id = _make_tenant()
    with SessionLocal() as db:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).one()
        t.subscription_plan, t.subscription_status, t.trial_ends_at = "premium", "trialing", NOW - timedelta(days=32)
        for key, value in values.items():
            setattr(t, key, value)
        db.commit()
    assert _state(tenant_id)[3] == ACCESS_BLOCKED
    return tenant_id


def test_extending_a_lapsed_trial_restores_access():
    tenant_id = _lapsed_trial()
    assert _patch(tenant_id, expires_at=(NOW + timedelta(days=30)).isoformat() + "Z").status_code == 200
    assert _state(tenant_id)[3] == ACCESS_FULL


def test_reopening_a_trial_forgets_the_previous_grace_period():
    tenant_id = _lapsed_trial(subscription_status="expired",
                              settings={ENDED_AT_KEY: (NOW - timedelta(days=40)).isoformat()})
    response = _patch(tenant_id, status="trialing", expires_at=(NOW + timedelta(days=30)).isoformat() + "Z")
    assert response.status_code == 200, response.text
    assert _state(tenant_id)[2:] == (None, ACCESS_FULL)
    assert _patch(tenant_id, status="expired").status_code == 200
    assert _state(tenant_id)[3] == ACCESS_READ_ONLY   # nouveau délai complet, pas un blocage immédiat


def test_trial_without_a_future_end_is_refused_and_changes_nothing():
    tenant_id = _lapsed_trial()
    before = _state(tenant_id)
    assert _patch(tenant_id, status="trialing", plan="medium").status_code == 422
    assert _patch(tenant_id, status="trialing", expires_at="2020-01-01T00:00:00Z").status_code == 422
    assert _state(tenant_id) == before


def test_activation_needs_a_paid_plan():
    tenant_id = _make_tenant()   # « starter » : ancienne offre sans accès
    assert _patch(tenant_id, status="active").status_code == 422
    assert _patch(tenant_id, status="active", plan="premium").status_code == 200
    assert _state(tenant_id)[3] == ACCESS_FULL


def test_end_date_offset_is_converted_to_utc():
    tenant_id = _lapsed_trial()
    assert _patch(tenant_id, expires_at="2099-01-01T01:00:00+02:00").status_code == 200
    assert _state(tenant_id)[1] == datetime(2098, 12, 31, 23, 0)


def test_tenant_admin_cannot_extend_the_trial():
    tenant_id = _lapsed_trial()
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}
    assert _patch(tenant_id, admin, expires_at="2099-01-01T00:00:00Z").status_code == 403
    assert _state(tenant_id)[3] == ACCESS_BLOCKED


def test_request_without_token_is_401():
    assert client.patch(f"/api/v1/platform/tenants/{uuid.uuid4()}/subscription/", json={"status": "active"}).status_code == 401


@pytest.mark.skipif(engine.dialect.name == "sqlite", reason="la route lie des UUID natifs : PostgreSQL")
def test_stats_expose_the_trial_end():
    tenant_id = _lapsed_trial()
    try:
        rows = _as(SUPER_ADMIN).get("/api/v1/tenants/super-admin/stats/", headers=HEADERS).json()
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    row = next(r for r in rows if r["id"] == tenant_id)
    assert row["trial_ends_at"] == _state(tenant_id)[1].isoformat()
