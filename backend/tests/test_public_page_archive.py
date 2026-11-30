"""CMS-1d (D4) : supprimer une page publique l'archive ; contenu, messages et historique sont conservés."""
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.public_form_submission import PublicFormSubmission  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

API = "/api/v1/public-pages/"
CONTENT = [{"type": "text", "content": "<p>Texte</p>"}]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school():
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Archive", slug=f"arc-{tenant_id[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
    return {"id": tenant_id, "slug": f"arc-{tenant_id[:8]}"}


def _as(school, role="DIRECTOR"):
    user = {"id": str(uuid.uuid4()), "tenant_id": school["id"], "roles": [role], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _create(school, slug="presentation"):
    return client.post(API, headers=_as(school), json={
        "title": "Présentation", "slug": slug, "content": CONTENT, "is_published": True})


def _page(school, slug="presentation"):
    resp = _create(school, slug)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _archive(school, page_id, role="DIRECTOR"):
    return client.delete(f"{API}{page_id}/", headers=_as(school, role))


def _unarchive(school, page_id, role="DIRECTOR"):
    return client.post(f"{API}{page_id}/unarchive/", headers=_as(school, role))


def _list(school, **params):
    return [p["id"] for p in client.get(API, headers=_as(school), params=params).json()]


def test_deleting_a_page_archives_it_with_its_content_history_and_messages():
    school = _school()
    page_id = _page(school)
    assert client.put(f"{API}{page_id}/", headers=_as(school), json={"title": "Deux"}).status_code == 200
    with SessionLocal() as db:
        db.add(PublicFormSubmission(id=str(uuid.uuid4()), tenant_id=school["id"], page_id=page_id, name="Awa",
                                    email="awa@example.com", message="Bonjour"))
        db.commit()
    assert _archive(school, page_id).status_code == 200
    page = client.get(f"{API}{page_id}/", headers=_as(school)).json()
    assert page["archived_at"] and page["is_published"] is False
    assert page["title"] == "Deux" and page["content"] == CONTENT
    assert len(client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()) == 1
    with SessionLocal() as db:
        [message] = db.query(PublicFormSubmission).filter(PublicFormSubmission.tenant_id == uuid.UUID(school["id"])).all()
        assert str(message.page_id) == page_id


def test_an_archived_page_leaves_the_public_site_and_the_default_list():
    school = _school()
    page_id, kept = _page(school), _page(school, "campus")
    assert _archive(school, page_id).status_code == 200
    base = f"/api/v1/tenants/public/{school['slug']}"
    assert client.get(f"{base}/pages/presentation/").status_code == 404
    for route in ("pages", "nav"):
        assert [p["id"] for p in client.get(f"{base}/{route}/").json()] == [kept]
    assert _list(school) == [kept]
    assert _list(school, archived="true") == [page_id]


def test_public_lists_do_not_expose_the_archive_date():
    school = _school()
    _page(school)
    [page] = client.get(f"/api/v1/tenants/public/{school['slug']}/pages/").json()
    assert "archived_at" not in page


def test_unarchiving_gives_the_page_back_unpublished():
    school = _school()
    page_id = _page(school)
    _archive(school, page_id)
    resp = _unarchive(school, page_id)
    assert resp.status_code == 200, resp.text
    assert resp.json()["archived_at"] is None and resp.json()["is_published"] is False
    assert _list(school) == [page_id]


def test_an_archived_address_can_be_reused_and_blocks_a_conflicting_unarchive():
    school = _school()
    old = _page(school)
    _archive(school, old)
    new = _page(school)
    assert _unarchive(school, old).status_code == 409
    assert _list(school) == [new] and _list(school, archived="true") == [old]
    assert _archive(school, new).status_code == 200
    assert _unarchive(school, old).status_code == 200


def test_an_archived_page_cannot_be_changed_or_published():
    school = _school()
    page_id = _page(school)
    client.put(f"{API}{page_id}/", headers=_as(school), json={"title": "Deux"})
    draft = client.put(f"{API}{page_id}/draft/", headers=_as(school), json={"title": "Brouillon"}).json()
    [old] = [v for v in client.get(f"{API}{page_id}/versions/", headers=_as(school)).json() if v["status"] == "ARCHIVED"]
    _archive(school, page_id)
    headers = _as(school)
    calls = [
        client.put(f"{API}{page_id}/", headers=headers, json={"is_published": True}),
        client.put(f"{API}{page_id}/draft/", headers=headers, json={"title": "X", "revision": draft["revision"]}),
        client.post(f"{API}{page_id}/publish/", headers=headers, json={"revision": draft["revision"]}),
        client.post(f"{API}{page_id}/versions/{old['id']}/restore/", headers=headers),
    ]
    assert [c.status_code for c in calls] == [409] * 4
    page = client.get(f"{API}{page_id}/", headers=_as(school)).json()
    assert page["title"] == "Deux" and page["is_published"] is False


def test_archiving_twice_is_harmless_and_audited_once():
    school = _school()
    page_id = _page(school)
    assert [_archive(school, page_id).status_code for _ in range(2)] == [200, 200]
    first = client.get(f"{API}{page_id}/", headers=_as(school)).json()["archived_at"]
    _archive(school, page_id)
    assert client.get(f"{API}{page_id}/", headers=_as(school)).json()["archived_at"] == first
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.resource_id == page_id, AuditLog.action == "ARCHIVE_PUBLIC_PAGE").count() == 1


def test_unarchiving_an_active_page_changes_nothing():
    school = _school()
    page_id = _page(school)
    resp = _unarchive(school, page_id)
    assert resp.status_code == 200 and resp.json()["is_published"] is True


@pytest.mark.parametrize("role,expected", [("TENANT_ADMIN", 200), ("DIRECTOR", 200), ("STAFF", 403), ("TEACHER", 403)])
def test_only_administration_and_direction_archive_and_unarchive(role, expected):
    school = _school()
    page_id = _page(school)
    assert _archive(school, page_id, role).status_code == expected
    _archive(school, page_id)
    assert _unarchive(school, page_id, role).status_code == expected


def test_another_school_can_neither_archive_nor_unarchive():
    school, other = _school(), _school()
    page_id = _page(school)
    assert _archive(other, page_id).status_code == 404
    assert _unarchive(other, page_id).status_code == 404
    assert _list(school) == [page_id] and _list(other, archived="true") == []
