"""CMS-1d : relecture des pages publiques, désactivée par défaut. Activée, rien n'est mis en ligne sans
la validation d'une personne de l'établissement autre que la dernière à avoir modifié le brouillon."""
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402

API = "/api/v1/public-pages/"
SETTING = f"{API}editorial-workflow/"
CONTENT = [{"type": "text", "content": "<p>En ligne</p>"}]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _school(workflow=True):
    school = {"id": str(uuid.uuid4()), "ana": str(uuid.uuid4()), "bob": str(uuid.uuid4())}
    settings = {"landing": {"tagline": "Garder"}}
    if workflow:
        settings["publicPages"] = {"editorialWorkflow": True}
    with SessionLocal() as db:
        db.add(Tenant(id=school["id"], name="École Relecture", slug=f"rel-{school['id'][:8]}", type="primary",
                      country="GN", is_active=True, settings=settings))
        db.commit()
        for key in ("ana", "bob"):
            db.add(User(id=school[key], email=f"{key}-{school[key][:8]}@example.gn", username=f"{key}-{school[key][:8]}",
                        tenant_id=school["id"], password_hash="x", first_name=key, last_name="T", is_active=True))
        db.commit()
    return school


def _as(school, who="ana", role="DIRECTOR"):
    user = {"id": school.get(who) or str(uuid.uuid4()), "tenant_id": school["id"], "roles": [role], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _create(school, **who):
    resp = client.post(API, headers=_as(school, **who), json={
        "title": "Présentation", "slug": "presentation", "content": CONTENT, "is_published": True})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _draft(school, page_id, title="Nouveau", revision=None, **who):
    resp = client.put(f"{API}{page_id}/draft/", headers=_as(school, **who), json={"title": title, "revision": revision})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _do(school, page_id, action, revision, who="ana", role="DIRECTOR", **body):
    return client.post(f"{API}{page_id}/draft/{action}/", headers=_as(school, who, role), json={"revision": revision, **body})


def _publish(school, page_id, revision, **who):
    return client.post(f"{API}{page_id}/publish/", headers=_as(school, **who), json={"revision": revision})


def _get(school, page_id, path="draft/"):
    return client.get(f"{API}{page_id}/{path}", headers=_as(school))


def _in_review():
    school = _school()
    page_id = _create(school)["id"]
    draft = _draft(school, page_id)
    assert _do(school, page_id, "submit", draft["revision"]).status_code == 200
    return school, page_id, draft["revision"]


# -- réglage ---------------------------------------------------------------------

def test_the_workflow_is_off_by_default_and_changes_nothing():
    school = _school(workflow=False)
    assert client.get(SETTING, headers=_as(school)).json() == {"enabled": False}
    page = _create(school)
    assert page["is_published"] is True
    assert client.put(f"{API}{page['id']}/", headers=_as(school), json={"title": "Direct"}).status_code == 200
    draft = _draft(school, page["id"])
    for action in ("submit", "approve"):
        assert _do(school, page["id"], action, draft["revision"]).status_code == 409
    assert _publish(school, page["id"], draft["revision"]).status_code == 200


@pytest.mark.parametrize("role,expected", [("TENANT_ADMIN", 200), ("DIRECTOR", 403), ("STAFF", 403), ("TEACHER", 403)])
def test_only_administration_changes_the_setting(role, expected):
    school = _school(workflow=False)
    resp = client.put(SETTING, headers=_as(school, role=role), json={"enabled": True})
    assert resp.status_code == expected
    assert client.get(SETTING, headers=_as(school)).json() == {"enabled": expected == 200}


def test_the_setting_keeps_every_other_setting_and_the_other_schools():
    school, other = _school(workflow=False), _school(workflow=False)
    assert client.put(SETTING, headers=_as(school, role="TENANT_ADMIN"), json={"enabled": True}).status_code == 200
    with SessionLocal() as db:
        settings = db.get(Tenant, uuid.UUID(school["id"])).settings
    assert settings["landing"] == {"tagline": "Garder"}
    assert client.get(SETTING, headers=_as(other)).json() == {"enabled": False}


@pytest.mark.parametrize("role", ["TENANT_ADMIN", "DIRECTOR"])
@pytest.mark.parametrize("replacement", [
    {"publicPages": {"editorialWorkflow": False}, "theme": "x"}, {"publicPages": None, "theme": "x"}, {"theme": "x"}])
@pytest.mark.parametrize("path,wrap", [("settings/", lambda s: s), ("{id}/", lambda s: {"settings": s})])
def test_the_generic_settings_routes_cannot_turn_the_review_off(role, replacement, path, wrap):
    """La direction a settings:write : elle ne doit pas pouvoir contourner le réglage de l'administration."""
    school = _school()
    resp = client.patch(f"/api/v1/tenants/{path.format(id=school['id'])}", headers=_as(school, role=role),
                        json=wrap(replacement))
    assert resp.status_code == 200, resp.text
    assert client.get(SETTING, headers=_as(school)).json() == {"enabled": True}
    with SessionLocal() as db:
        assert db.get(Tenant, uuid.UUID(school["id"])).settings["theme"] == "x"


def test_the_generic_settings_route_cannot_turn_the_review_on():
    school = _school(workflow=False)
    resp = client.patch("/api/v1/tenants/settings/", headers=_as(school),
                        json={"publicPages": {"editorialWorkflow": True}})
    assert resp.status_code == 200, resp.text
    assert client.get(SETTING, headers=_as(school)).json() == {"enabled": False}


# -- aucune mise en ligne sans validation ------------------------------------------

def test_nothing_goes_online_without_approval():
    school = _school()
    page = _create(school)
    assert page["is_published"] is False
    put = lambda **body: client.put(f"{API}{page['id']}/", headers=_as(school), json=body).status_code  # noqa: E731
    assert put(title="Direct") == 409
    assert put(is_published=True) == 409
    draft = _draft(school, page["id"])
    assert _publish(school, page["id"], draft["revision"]).status_code == 409
    assert _do(school, page["id"], "submit", draft["revision"]).status_code == 200
    assert _publish(school, page["id"], draft["revision"]).status_code == 409
    live = _get(school, page["id"], "").json()
    assert live["title"] == "Présentation" and live["is_published"] is False


def test_unpublishing_ordering_and_identical_values_stay_allowed():
    school = _school(workflow=False)
    page_id = _create(school)["id"]
    assert client.put(SETTING, headers=_as(school, role="TENANT_ADMIN"), json={"enabled": True}).status_code == 200
    for body in ({"sort_order": 5}, {"title": "Présentation", "is_published": True}, {"is_published": False}):
        assert client.put(f"{API}{page_id}/", headers=_as(school), json=body).status_code == 200, body


def test_an_approved_draft_can_be_published():
    school, page_id, revision = _in_review()
    assert _get(school, page_id).json()["status"] == "IN_REVIEW"
    resp = _do(school, page_id, "approve", revision, who="bob")
    assert resp.status_code == 200 and resp.json()["status"] == "APPROVED"
    assert _publish(school, page_id, revision).status_code == 200
    live = _get(school, page_id, "").json()
    assert live["title"] == "Nouveau" and live["is_published"] is True


def test_the_last_editor_cannot_approve_their_own_draft():
    school, page_id, revision = _in_review()
    assert _do(school, page_id, "approve", revision, who="ana").status_code == 403
    assert _do(school, page_id, "approve", revision, who="ana", role="TENANT_ADMIN").status_code == 403
    assert _get(school, page_id).json()["status"] == "IN_REVIEW"


def test_an_account_outside_the_school_cannot_approve():
    school, page_id, revision = _in_review()
    assert _do(school, page_id, "approve", revision, who="plateforme", role="SUPER_ADMIN").status_code == 403


def test_the_last_editor_is_the_one_who_changed_the_draft_last():
    school = _school()
    page_id = _create(school)["id"]
    first = _draft(school, page_id, who="ana")
    second = _draft(school, page_id, "Encore", first["revision"], who="bob")
    assert _do(school, page_id, "submit", second["revision"], who="ana").status_code == 200
    assert _do(school, page_id, "approve", second["revision"], who="bob").status_code == 403
    assert _do(school, page_id, "approve", second["revision"], who="ana").status_code == 200


def test_changing_an_approved_draft_cancels_the_approval():
    school, page_id, revision = _in_review()
    assert _do(school, page_id, "approve", revision, who="bob").status_code == 200
    changed = _draft(school, page_id, "Après validation", revision)
    assert changed["status"] == "DRAFT"
    assert _publish(school, page_id, changed["revision"]).status_code == 409


def test_requesting_changes_sends_the_draft_back_with_a_note():
    school, page_id, revision = _in_review()
    resp = _do(school, page_id, "request-changes", revision, who="bob", note="Corriger l'adresse")
    assert resp.status_code == 200, resp.text
    draft = _get(school, page_id).json()
    assert draft["status"] == "DRAFT" and draft["note"] == "Corriger l'adresse"
    assert _publish(school, page_id, revision).status_code == 409
    assert _do(school, page_id, "submit", revision).status_code == 200
    assert _get(school, page_id).json()["note"] is None


@pytest.mark.parametrize("note", [None, "", "  ", "x" * 2001])
def test_requesting_changes_needs_an_explanation(note):
    school, page_id, revision = _in_review()
    assert _do(school, page_id, "request-changes", revision, who="bob", note=note).status_code == 422


def test_restoring_during_a_review_keeps_the_reviewed_draft_in_the_history():
    school, page_id, revision = _in_review()
    [reviewed] = client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()
    resp = client.post(f"{API}{page_id}/versions/{reviewed['id']}/restore/", headers=_as(school))
    assert resp.status_code == 201, resp.text
    statuses = {v["id"]: v["status"] for v in client.get(f"{API}{page_id}/versions/", headers=_as(school)).json()}
    assert statuses[reviewed["id"]] == "ARCHIVED" and statuses[resp.json()["id"]] == "DRAFT"


def test_turning_the_workflow_off_does_not_lock_a_draft_under_review():
    school, page_id, revision = _in_review()
    assert client.put(SETTING, headers=_as(school, role="TENANT_ADMIN"), json={"enabled": False}).status_code == 200
    assert _publish(school, page_id, revision).status_code == 200


# -- transitions, droits, isolation -----------------------------------------------

def test_transitions_out_of_order_or_outdated_are_refused():
    school = _school()
    page_id = _create(school)["id"]
    assert _do(school, page_id, "submit", "x").status_code == 409
    draft = _draft(school, page_id)
    assert _do(school, page_id, "approve", draft["revision"], who="bob").status_code == 409
    assert _do(school, page_id, "request-changes", draft["revision"], who="bob", note="Non").status_code == 409
    assert _do(school, page_id, "submit", "perimee").status_code == 409
    assert _do(school, page_id, "submit", draft["revision"]).status_code == 200
    assert _do(school, page_id, "submit", draft["revision"]).status_code == 409


@pytest.mark.parametrize("role", ["STAFF", "TEACHER", "PARENT"])
def test_other_roles_cannot_review(role):
    school, page_id, revision = _in_review()
    for action in ("submit", "approve", "request-changes"):
        assert _do(school, page_id, action, revision, who="bob", role=role, note="Non").status_code == 403
    assert _get(school, page_id).json()["status"] == "IN_REVIEW"


def test_another_school_cannot_review():
    school, page_id, revision = _in_review()
    other = _school()
    for action in ("submit", "approve", "request-changes"):
        assert _do(other, page_id, action, revision, who="bob", note="Non").status_code == 404
    assert _get(school, page_id).json()["status"] == "IN_REVIEW"
