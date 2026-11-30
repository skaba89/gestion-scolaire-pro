"""CMS-1a : chaque modification d'une page publique conserve la version précédente, restaurable vers
un brouillon qui n'est jamais visible du public (plan validé le 2026-11-30)."""
import uuid

import pytest
from sqlalchemy import text

from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402

API = "/api/v1/public-pages/"
CONTENT = [{"type": "hero", "title": "Bannière"}, {"type": "text", "content": "<p>Texte</p>"}]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school():
    tenant_id, author = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Versions", slug=f"ver-{tenant_id[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
        db.add(User(id=author, email=f"v-{author[:8]}@example.gn", username=f"v-{author[:8]}", tenant_id=tenant_id,
                    password_hash="x", first_name="Aïcha", last_name="Camara", is_active=True))
        db.commit()
    return {"id": tenant_id, "slug": f"ver-{tenant_id[:8]}", "author": author}


def _as(school, role="DIRECTOR", user_id=None):
    user = {"id": user_id or school["author"], "tenant_id": school["id"], "roles": [role], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _page(school):
    resp = client.post(API, headers=_as(school), json={
        "title": "Présentation", "slug": "presentation", "content": CONTENT, "is_published": True,
        "meta_title": "SEO", "primary_color": "#112233"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _put(school, page_id, **body):
    resp = client.put(f"{API}{page_id}/", headers=_as(school), json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _versions(school, page_id, role="DIRECTOR"):
    resp = client.get(f"{API}{page_id}/versions/", headers=_as(school, role))
    assert resp.status_code == 200, resp.text
    return resp.json()


def _restore(school, page_id, version_id, role="DIRECTOR"):
    return client.post(f"{API}{page_id}/versions/{version_id}/restore/", headers=_as(school, role))


def test_an_update_keeps_the_previous_version_even_when_content_is_wiped():
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Vide", content=[], meta_title=None)
    [version] = _versions(school, page_id)
    assert (version["number"], version["status"], version["title"]) == (1, "ARCHIVED", "Présentation")
    detail = client.get(f"{API}{page_id}/versions/{version['id']}/", headers=_as(school)).json()
    assert detail["snapshot"]["content"] == CONTENT
    assert detail["snapshot"]["meta_title"] == "SEO"
    assert detail["snapshot"]["primary_color"] == "#112233"


def test_versions_are_numbered_and_listed_newest_first_with_their_author():
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Deux")
    _put(school, page_id, title="Trois")
    versions = _versions(school, page_id)
    assert [(v["number"], v["title"]) for v in versions] == [(2, "Deux"), (1, "Présentation")]
    assert versions[0]["author_name"] == "Aïcha Camara"


@pytest.mark.parametrize("body", [{"title": "Présentation"}, {"is_published": False}, {"sort_order": 4}])
def test_no_version_when_the_page_content_does_not_change(body):
    school = _school()
    page_id = _page(school)
    _put(school, page_id, **body)
    assert _versions(school, page_id) == []


def test_restoring_creates_a_draft_and_leaves_the_published_page_unchanged():
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Nouveau", content=[])
    [old] = _versions(school, page_id)
    resp = _restore(school, page_id, old["id"])
    assert resp.status_code == 201, resp.text
    draft = resp.json()
    assert draft["status"] == "DRAFT" and draft["snapshot"]["content"] == CONTENT
    public = client.get(f"/api/v1/tenants/public/{school['slug']}/pages/presentation/")
    assert public.json()["title"] == "Nouveau" and public.json()["content"] == []


def test_a_second_restore_keeps_the_first_draft_in_the_history():
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Nouveau")
    [old] = _versions(school, page_id)
    first, second = (_restore(school, page_id, old["id"]).json() for _ in range(2))
    by_id = {v["id"]: v["status"] for v in _versions(school, page_id)}
    assert by_id[first["id"]] == "ARCHIVED" and by_id[second["id"]] == "DRAFT"
    assert len(by_id) == 3


@pytest.mark.parametrize("role,expected", [("STAFF", 403), ("TEACHER", 403), ("DIRECTOR", 201), ("TENANT_ADMIN", 201)])
def test_only_administration_and_direction_restore(role, expected):
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Nouveau")
    [old] = _versions(school, page_id)
    assert _restore(school, page_id, old["id"], role).status_code == expected


@pytest.mark.parametrize("role,expected", [("STAFF", 200), ("TEACHER", 403), ("PARENT", 403)])
def test_reading_the_history_follows_the_existing_page_rights(role, expected):
    school = _school()
    page_id = _page(school)
    _put(school, page_id, title="Nouveau")
    [old] = _versions(school, page_id)
    for url in (f"{API}{page_id}/versions/", f"{API}{page_id}/versions/{old['id']}/"):
        assert client.get(url, headers=_as(school, role)).status_code == expected


def test_another_school_never_reaches_the_history():
    school, other = _school(), _school()
    page_id, other_page = _page(school), _page(other)
    _put(school, page_id, title="Nouveau")
    [old] = _versions(school, page_id)
    assert client.get(f"{API}{page_id}/versions/", headers=_as(other)).status_code == 404
    for target in (page_id, other_page):
        assert client.get(f"{API}{target}/versions/{old['id']}/", headers=_as(other)).status_code == 404
        assert _restore(other, target, old["id"]).status_code == 404


def test_an_author_without_account_in_the_school_does_not_block_the_update():
    """Compte plateforme : l'auteur reste vide, la modification et la version sont conservées."""
    school = _school()
    page_id = _page(school)
    headers = _as(school, "SUPER_ADMIN", user_id=str(uuid.uuid4()))
    assert client.put(f"{API}{page_id}/", headers=headers, json={"title": "Plateforme"}).status_code == 200
    [version] = _versions(school, page_id)
    assert version["author_name"] is None


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="RLS : PostgreSQL seulement")
def test_the_table_is_isolated_by_forced_rls():
    with engine.connect() as conn:
        assert conn.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                                 "WHERE relname = 'public_page_versions'")).scalar() is True
        qual, check = conn.execute(text("SELECT qual, with_check FROM pg_policies "
                                        "WHERE tablename = 'public_page_versions'")).one()
        assert "app.current_tenant_id" in qual and "app.current_tenant_id" in check
