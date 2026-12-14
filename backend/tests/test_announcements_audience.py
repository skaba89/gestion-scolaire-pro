"""Une annonce n'est lue que par ses destinataires ; le secrétariat peut relier un parent.

Trouvé en jouant les scénarios d'utilisation le 2026-12-14 : un élève lisait une annonce
réservée aux parents, et le bouton « Ajouter parent » du secrétariat finissait en 403.
"""
import uuid
from datetime import date

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import get_current_user, user_has_permission  # noqa: E402
from app.main import app  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402

HEADERS = {"Authorization": "Bearer mock-token"}
URL = "/api/v1/communication/announcements/"
EVERYONE = ["TENANT_ADMIN", "DIRECTOR", "TEACHER", "STUDENT", "PARENT", "STAFF"]
requires_postgres = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="tables opérationnelles et jsonb propres à PostgreSQL")

if engine.dialect.name == "postgresql":
    from app.core.operational_tables import ensure_operational_tables
    ensure_operational_tables(engine)


def _tenant() -> str:
    tid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École annonces", slug=f"ann-{tid[:8]}", type="primary", country="GN",
                      is_active=True, settings={}, subscription_plan="starter", subscription_status="trialing"))
        db.commit()
    return tid


def _user(tid: str, role: str) -> dict:
    uid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(User(id=uid, tenant_id=tid, email=f"{uid[:8]}@example.com", username=uid[:8], password_hash="x",
                    first_name="T", last_name=role, is_active=True))
        db.flush()
        db.add(UserRole(tenant_id=tid, user_id=uid, role=role))
        db.commit()
    return {"id": uid, "roles": [role], "tenant_id": tid, "_cycle_ids": None}


def _student(tid: str) -> str:
    sid = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"A-{sid[:8]}", first_name="E", last_name="T",
                       date_of_birth=date(2015, 1, 1), gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.commit()
    return sid


def _call(user: dict, method: str, url: str, **kw):
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        return client.request(method, url, headers=HEADERS, **kw)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@requires_postgres
def test_announcement_is_read_only_by_its_audience():
    tid = _tenant()
    director = _user(tid, "DIRECTOR")
    for title, roles in (("parents", ["PARENT"]), ("profs", ["TEACHER"]), ("equipe", ["STAFF"]),
                         ("tous", EVERYONE), ("sans", [])):
        created = _call(director, "POST", URL, json={"title": title, "content": "c", "target_roles": roles})
        assert created.status_code == 200, created.text

    def seen(role):
        response = _call(_user(tid, role), "GET", URL)
        assert response.status_code == 200, response.text
        return {row["title"] for row in response.json()}

    everything = {"parents", "profs", "equipe", "tous", "sans"}
    assert seen("STUDENT") == {"tous", "sans"}
    assert seen("ALUMNI") == {"tous", "sans"}
    assert seen("PARENT") == {"parents", "tous", "sans"}
    assert seen("TEACHER") == {"profs", "tous", "sans"}
    assert seen("DEPARTMENT_HEAD") == {"profs", "equipe", "tous", "sans"}
    for manager in ("TENANT_ADMIN", "DIRECTOR", "SECRETARY", "STAFF"):
        assert seen(manager) == everything, manager


@requires_postgres
def test_page_size_counts_only_visible_announcements():
    tid = _tenant()
    director = _user(tid, "DIRECTOR")
    _call(director, "POST", URL, json={"title": "ancienne", "content": "c", "target_roles": ["PARENT"]})
    for i in range(3):
        _call(director, "POST", URL, json={"title": f"p{i}", "content": "c", "target_roles": ["TEACHER"]})
    rows = _call(_user(tid, "PARENT"), "GET", f"{URL}?page_size=3").json()
    assert [row["title"] for row in rows] == ["ancienne"]


@requires_postgres
@pytest.mark.parametrize("url", ["/api/v1/parents/link/", "/api/v1/student-parents/"])
def test_secretary_links_but_neither_unlinks_nor_creates(url):
    tid = _tenant()
    secretary, parent = _user(tid, "SECRETARY"), _user(tid, "PARENT")
    body = {"parent_id": parent["id"], "student_id": _student(tid), "relation_type": "parent"}
    linked = _call(secretary, "POST", url, json=body)
    assert linked.status_code == 201, linked.text
    assert _call(secretary, "DELETE", f"/api/v1/parents/link/{linked.json()['id']}/").status_code == 403
    assert _call(secretary, "POST", "/api/v1/parents/", json={
        "first_name": "A", "last_name": "B", "email": "nouveau@example.com"}).status_code == 403


@requires_postgres
@pytest.mark.parametrize("url", ["/api/v1/parents/link/", "/api/v1/student-parents/"])
def test_secretary_cannot_link_across_schools_or_a_non_parent(url):
    tid, other = _tenant(), _tenant()
    secretary, parent, teacher = _user(tid, "SECRETARY"), _user(tid, "PARENT"), _user(tid, "TEACHER")
    for parent_id, student_id in ((parent["id"], _student(other)), (_user(other, "PARENT")["id"], _student(tid)),
                                  (teacher["id"], _student(tid))):
        response = _call(secretary, "POST", url, json={"parent_id": parent_id, "student_id": student_id})
        assert response.status_code in (400, 404), response.text


def test_link_permission_is_limited_to_four_roles():
    def can(role):
        return user_has_permission({"roles": [role]}, "parents:link")
    assert all(can(r) for r in ("SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "SECRETARY"))
    assert not any(can(r) for r in ("STAFF", "ACCOUNTANT", "TEACHER", "DEPARTMENT_HEAD", "PARENT", "STUDENT", "ALUMNI"))
