"""FINAL99 P04 : droits des 16 rôles sur les agrégats institutionnels.

La dépendance identité est simulée ; la garde RBAC et les routes réelles
sont exercées. Ce test ne qualifie ni MFA ni l'authentification de bout en bout.
"""
import uuid

import pytest
from conftest import get_test_client

from app.core.security import ROLE_PERMISSIONS, create_access_token, get_current_user
from app.main import app

client = get_test_client()

TENANT_ROLES = (
    "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD", "TEACHER", "STAFF",
    "ACCOUNTANT", "SECRETARY", "STUDENT", "PARENT", "ALUMNI",
)
INSTITUTIONAL_ROLES = (
    "SUPER_ADMIN", "MINISTRY_ADMIN", "NATIONAL_INSPECTOR",
    "REGIONAL_DIRECTOR", "PREFECTURE_ADMIN", "COMMUNE_ADMIN",
)
PATHS = ("/api/v1/ministry/overview/", "/api/v1/ministry/overview/export/")


def test_all_registered_roles_are_covered():
    # Un nouveau rôle impose un arbitrage explicitement testé, pas une
    # extension implicite du périmètre des agrégats ministériels.
    assert set(ROLE_PERMISSIONS) == set(TENANT_ROLES) | set(INSTITUTIONAL_ROLES)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("role", TENANT_ROLES)
def test_tenant_role_cannot_access_national_aggregates(monkeypatch, path, role):
    user = {"id": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "roles": [role]}
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": user["roles"]})
    response = client.get(path, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("role", ("SUPER_ADMIN", "MINISTRY_ADMIN", "NATIONAL_INSPECTOR"))
def test_platform_role_can_read_national_aggregates(monkeypatch, path, role):
    user = {"id": str(uuid.uuid4()), "tenant_id": None, "roles": [role]}
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    token = create_access_token({"sub": user["id"], "tenant_id": None, "roles": user["roles"]})
    response = client.get(path, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("path", PATHS)
def test_national_aggregates_require_authentication(path):
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("role,field", (
    ("REGIONAL_DIRECTOR", "region"),
    ("PREFECTURE_ADMIN", "prefecture"),
    ("COMMUNE_ADMIN", "commune"),
))
def test_territorial_role_has_identical_scoping_in_json_and_csv(monkeypatch, role, field):
    from app.core.database import SessionLocal
    from app.models.tenant import Tenant

    own_id = str(uuid.uuid4())
    other_id = str(uuid.uuid4())
    own_scope = f"scope-{own_id[:8]}"
    other_scope = f"scope-{other_id[:8]}"
    with SessionLocal() as db:
        db.add_all([
            Tenant(id=own_id, slug=f"ministry-{own_id[:8]}", name="Fixture A",
                   type="primary", country="GN", is_active=True, settings={}, **{field: own_scope}),
            Tenant(id=other_id, slug=f"ministry-{other_id[:8]}", name="Fixture B",
                   type="primary", country="GN", is_active=True, settings={}, **{field: other_scope}),
        ])
        db.commit()

    user = {"id": str(uuid.uuid4()), "tenant_id": own_id, "roles": [role]}
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    token = create_access_token({"sub": user["id"], "tenant_id": own_id, "roles": user["roles"]})
    headers = {"Authorization": f"Bearer {token}"}
    json_response = client.get(PATHS[0], headers=headers)
    assert json_response.status_code == 200, json_response.text
    assert json_response.json()["total_establishments"] == 1
    assert json_response.json()[f"by_{field}"] == {own_scope: 1}
    csv_response = client.get(PATHS[1], headers=headers)
    assert csv_response.status_code == 200, csv_response.text
    assert f"{field},{own_scope},1" in csv_response.text
    assert other_scope not in csv_response.text
