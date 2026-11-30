"""CMS-1b : brouillon d'une page publique, publication avec verrou optimiste, et création par le
personnel limitée aux brouillons (PAGES-PUBLISH-01, décision D1)."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

API = "/api/v1/public-pages/"
CONTENT = [{"type": "text", "content": "<p>En ligne</p>"}]
NEW = [{"type": "text", "content": "<p>Brouillon</p>"}]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school():
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Brouillon", slug=f"bro-{tenant_id[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
    return {"id": tenant_id, "slug": f"bro-{tenant_id[:8]}"}


def _as(school, role="DIRECTOR"):
    user = {"id": str(uuid.uuid4()), "tenant_id": school["id"], "roles": [role], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _create(school, role="DIRECTOR", **body):
    payload = {"title": "Présentation", "slug": "presentation", "content": CONTENT, "is_published": True, **body}
    return client.post(API, headers=_as(school, role), json=payload)


def _page(school, **body):
    resp = _create(school, **body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _save(school, page_id, role="DIRECTOR", **body):
    return client.put(f"{API}{page_id}/draft/", headers=_as(school, role), json=body)


def _draft(school, page_id, role="DIRECTOR"):
    return client.get(f"{API}{page_id}/draft/", headers=_as(school, role))


def _publish(school, page_id, role="DIRECTOR", **body):
    return client.post(f"{API}{page_id}/publish/", headers=_as(school, role), json=body)


def _live(school, page_id):
    return client.get(f"{API}{page_id}/", headers=_as(school)).json()


def _statuses(school, page_id):
    return [v["status"] for v in client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()]


def _saved(school, page_id, **body):
    resp = _save(school, page_id, **(body or {"title": "Nouveau", "content": NEW}))
    assert resp.status_code == 200, resp.text
    return resp.json()


# -- brouillon ----------------------------------------------------------------

def test_a_draft_starts_from_the_live_page_and_never_changes_it():
    school = _school()
    page_id = _page(school, meta_title="SEO")
    draft = _saved(school, page_id)
    assert draft["status"] == "DRAFT" and draft["is_stale"] is False
    assert draft["snapshot"]["title"] == "Nouveau" and draft["snapshot"]["content"] == NEW
    assert draft["snapshot"]["meta_title"] == "SEO" and draft["snapshot"]["slug"] == "presentation"
    assert _draft(school, page_id).json()["snapshot"] == draft["snapshot"]
    live = _live(school, page_id)
    assert live["title"] == "Présentation" and live["content"] == CONTENT
    public = client.get(f"/api/v1/tenants/public/{school['slug']}/pages/presentation/")
    assert public.status_code == 200 and "Brouillon" not in public.text and "Nouveau" not in public.text


def test_a_page_without_draft_answers_404():
    school = _school()
    assert _draft(school, _page(school)).status_code == 404


def test_saving_again_updates_the_same_draft():
    school = _school()
    page_id = _page(school)
    first = _saved(school, page_id)
    second = _saved(school, page_id, title="Encore", revision=first["revision"])
    assert second["id"] == first["id"] and second["revision"] != first["revision"]
    assert second["snapshot"]["content"] == NEW
    assert _statuses(school, page_id) == ["DRAFT"]


@pytest.mark.parametrize("revision", [None, "perimee"])
def test_an_outdated_save_is_refused_and_loses_nothing(revision):
    school = _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    body = {"title": "Écrase"} if revision is None else {"title": "Écrase", "revision": revision}
    assert _save(school, page_id, **body).status_code == 409
    assert _draft(school, page_id).json()["snapshot"] == draft["snapshot"]


@pytest.mark.parametrize("body", [
    {"title": None}, {"title": " "}, {"title": "x" * 201}, {"slug": None}, {"slug": "x" * 201},
    {"page_type": None}, {"page_type": "INCONNU"}, {"meta_title": "x" * 201}, {"nav_label": "x" * 101},
    {"primary_color": "rouge"}, {"show_in_nav": None},
])
def test_an_invalid_draft_is_refused(body):
    school = _school()
    page_id = _page(school)
    assert _save(school, page_id, **body).status_code == 422
    assert _draft(school, page_id).status_code == 404


# -- publication --------------------------------------------------------------

def test_publishing_applies_the_draft_and_keeps_the_previous_version():
    school = _school()
    page_id = _page(school, is_published=False, sort_order=4)
    draft = _saved(school, page_id)
    resp = _publish(school, page_id, revision=draft["revision"])
    assert resp.status_code == 200, resp.text
    live = _live(school, page_id)
    assert (live["title"], live["content"], live["is_published"], live["sort_order"]) == ("Nouveau", NEW, True, 4)
    versions = client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()
    assert {(v["status"], v["title"]) for v in versions} == {("PUBLISHED", "Nouveau"), ("ARCHIVED", "Présentation")}
    assert _draft(school, page_id).status_code == 404


def test_a_restored_version_can_be_published():
    school = _school()
    page_id = _page(school)
    assert client.put(f"{API}{page_id}/", headers=_as(school), json={"content": [], "title": "Vide"}).status_code == 200
    [old] = client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()
    assert client.post(f"{API}{page_id}/versions/{old['id']}/restore/", headers=_as(school)).status_code == 201
    draft = _draft(school, page_id).json()
    assert draft["is_stale"] is False
    assert _publish(school, page_id, revision=draft["revision"]).status_code == 200
    live = _live(school, page_id)
    assert live["title"] == "Présentation" and live["content"] == CONTENT


def test_publishing_is_refused_when_the_live_page_changed_since():
    school = _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    assert client.put(f"{API}{page_id}/", headers=_as(school), json={"title": "Entre-temps"}).status_code == 200
    assert _draft(school, page_id).json()["is_stale"] is True
    assert _publish(school, page_id, revision=draft["revision"]).status_code == 409
    assert _live(school, page_id)["title"] == "Entre-temps"
    # Remplacement explicite : la version remplacée reste dans l'historique.
    assert _publish(school, page_id, revision=draft["revision"], replace_newer=True).status_code == 200
    titles = {v["title"] for v in client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()}
    assert {"Présentation", "Entre-temps", "Nouveau"} <= titles


def test_publishing_an_outdated_or_missing_draft_is_refused():
    school = _school()
    page_id = _page(school)
    assert _publish(school, page_id, revision="x").status_code == 409
    _saved(school, page_id)
    assert _publish(school, page_id, revision="x").status_code == 409
    assert _live(school, page_id)["title"] == "Présentation"


def test_publishing_an_address_already_used_is_refused():
    school = _school()
    _page(school, slug="campus")
    page_id = _page(school)
    draft = _saved(school, page_id, slug="campus")
    assert _publish(school, page_id, revision=draft["revision"]).status_code == 400
    assert _live(school, page_id)["slug"] == "presentation"
    assert _draft(school, page_id).status_code == 200


# -- droits et isolation -------------------------------------------------------

@pytest.mark.parametrize("role,read,write", [
    ("TENANT_ADMIN", 200, 200), ("DIRECTOR", 200, 200), ("STAFF", 200, 403), ("TEACHER", 403, 403), ("PARENT", 403, 403),
])
def test_draft_rights_follow_the_existing_page_rights(role, read, write):
    school = _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    assert _draft(school, page_id, role).status_code == read
    assert _save(school, page_id, role, title="Deux", revision=draft["revision"]).status_code == write
    revision = _draft(school, page_id).json()["revision"]
    assert _publish(school, page_id, role, revision=revision).status_code == write


def test_another_school_never_reaches_a_draft():
    school, other = _school(), _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    assert _draft(other, page_id).status_code == 404
    assert _save(other, page_id, title="X", revision=draft["revision"]).status_code == 404
    assert _publish(other, page_id, revision=draft["revision"]).status_code == 404
    assert _draft(school, page_id).json()["snapshot"] == draft["snapshot"]


@pytest.mark.parametrize("role,published", [("STAFF", False), ("DIRECTOR", True), ("TENANT_ADMIN", True)])
def test_staff_creates_drafts_only(role, published):
    """PAGES-PUBLISH-01 (D1) : le personnel ne publie pas par la création."""
    school = _school()
    resp = _create(school, role)
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_published"] is published
    public = client.get(f"/api/v1/tenants/public/{school['slug']}/pages/presentation/")
    assert public.status_code == (200 if published else 404)


# -- concurrence (PostgreSQL) ----------------------------------------------------

requires_postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Verrou de ligne : PostgreSQL seulement")


def _together(*calls):
    barrier = threading.Barrier(len(calls))

    def run(call):
        barrier.wait(timeout=10)
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return [f.result(timeout=60) for f in [pool.submit(run, c) for c in calls]]


@requires_postgres
def test_two_simultaneous_publications_have_one_winner():
    school = _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    headers, body = _as(school), {"revision": draft["revision"]}
    responses = _together(*[lambda: client.post(f"{API}{page_id}/publish/", headers=headers, json=body)] * 2)
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert sorted(_statuses(school, page_id)) == ["ARCHIVED", "PUBLISHED"]


@requires_postgres
def test_two_simultaneous_saves_of_the_same_draft_have_one_winner():
    school = _school()
    page_id = _page(school)
    draft = _saved(school, page_id)
    headers = _as(school)
    responses = _together(*[
        (lambda title: lambda: client.put(f"{API}{page_id}/draft/", headers=headers,
                                          json={"title": title, "revision": draft["revision"]}))(title)
        for title in ("Un", "Deux")])
    assert sorted(r.status_code for r in responses) == [200, 409]


@requires_postgres
def test_simultaneous_updates_of_the_live_page_keep_distinct_numbers():
    school = _school()
    page_id = _page(school)
    headers = _as(school)
    responses = _together(*[
        (lambda n: lambda: client.put(f"{API}{page_id}/", headers=headers, json={"title": f"T{n}"}))(n) for n in range(4)])
    assert [r.status_code for r in responses] == [200] * 4
    versions = client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()
    assert [v["number"] for v in versions] == [4, 3, 2, 1]
