"""Nom en double pour un niveau, une matière ou un département : 409 clair, jamais 500.

Trouvé le 31-12-2026 par le balayage inter-établissements du ticket #675.
"""
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Les contraintes uq_*_tenant_name n'existent que sur PostgreSQL.",
)

if engine.dialect.name == "postgresql":
    from app.core.operational_tables import ensure_operational_tables
    ensure_operational_tables(engine)

ROUTES = [("/api/v1/levels/", "niveau"), ("/api/v1/subjects/", "matière"), ("/api/v1/departments/", "département")]


@pytest.fixture
def login():
    def _login() -> dict:
        tid, uid = str(uuid.uuid4()), str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Tenant(id=tid, name="École doublon", slug=f"doublon-{tid[:12]}", type="secondary",
                          country="GN", is_active=True, settings={}))
            db.commit()
        user = {"id": uid, "tenant_id": tid, "roles": ["TENANT_ADMIN"]}
        app.dependency_overrides[get_current_user] = lambda: user
        token = create_access_token({"sub": uid, "tenant_id": tid, "roles": user["roles"]})
        return {"Authorization": f"Bearer {token}"}

    yield _login
    app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize("route,label", ROUTES)
def test_duplicate_name_is_a_clear_conflict(login, route, label):
    headers = login()
    first = client.post(route, json={"name": "Alpha"}, headers=headers)
    assert first.status_code in (200, 201), first.text
    second = client.post(route, json={"name": "Beta"}, headers=headers)
    assert second.status_code in (200, 201), second.text

    created = client.post(route, json={"name": "Alpha"}, headers=headers)
    assert created.status_code == 409, created.text
    assert label in created.json()["detail"]

    renamed = client.put(f"{route}{second.json()['id']}/", json={"name": "Alpha"}, headers=headers)
    assert renamed.status_code == 409, renamed.text

    # Rien n'a changé, et garder son propre nom reste permis.
    assert sorted(x["name"] for x in client.get(route, headers=headers).json()) == ["Alpha", "Beta"]
    same = client.put(f"{route}{first.json()['id']}/", json={"name": "Alpha"}, headers=headers)
    assert same.status_code == 200, same.text


@pytest.mark.parametrize("route,label", ROUTES)
def test_another_school_may_use_the_same_name(login, route, label):
    assert client.post(route, json={"name": "Alpha"}, headers=login()).status_code in (200, 201)
    assert client.post(route, json={"name": "Alpha"}, headers=login()).status_code in (200, 201)
