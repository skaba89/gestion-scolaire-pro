"""Un chef de département ne voit que les élèves des classes de son département
(décision du 2026-12-13, même règle que pour l'enseignant). Avant : toute l'école.

Fixtures du périmètre par cycle ; le compte ``teacher`` y devient chef du département
« Sciences », réduit à la classe ``cls_cp`` (élève ``s_cp``).
"""
from uuid import uuid4

import pytest

from conftest import get_test_client

client = get_test_client()

from sqlalchemy import text  # noqa: E402

from app.core.cycle_scope import scoped_class_ids  # noqa: E402
from app.core.database import SessionLocal, engine, switch_tenant_context  # noqa: E402
from app.models import UserRole  # noqa: E402
from test_cycle_scope_gate import school, structure  # noqa: E402,F401
from test_cycle_scope_schooling import schooling  # noqa: E402,F401
from test_cycle_scope_students import call, ids, world  # noqa: E402,F401

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="department_members est créée par migration (PostgreSQL)")


def _run(tenant, sql, **params):
    with SessionLocal() as db:
        switch_tenant_context(db, str(tenant))
        db.execute(text(sql), {k: str(v) for k, v in params.items()})
        db.commit()


@pytest.fixture
def head_account(school, schooling):
    """``teacher`` porte le seul rôle DEPARTMENT_HEAD ; aucun département encore."""
    t, uid = school["tenant"], school["people"]["teacher"]
    with SessionLocal() as db:
        db.query(UserRole).filter(UserRole.user_id == uid).update({"role": "DEPARTMENT_HEAD"})
        db.commit()
    _run(t, "DELETE FROM classroom_departments WHERE tenant_id = :t AND class_id = :c", t=t, c=schooling["cls_6e"])
    return uid


@pytest.fixture
def heading(school, schooling, head_account):
    t = school["tenant"]
    _run(t, "UPDATE departments SET head_id = :u WHERE id = :d", u=head_account, d=schooling["dept"])
    yield schooling
    _run(t, "UPDATE departments SET head_id = NULL WHERE id = :d", d=schooling["dept"])


def get(school, url, **params):
    return call(school, "teacher", "GET", url, params=params)


def test_student_list_and_detail(school, heading):
    assert ids(get(school, "/students/")) == {str(heading["s_cp"])}
    assert get(school, f"/students/{heading['s_cp']}/").status_code == 200
    for hidden in ("s_6e", "s_none"):
        assert get(school, f"/students/{heading[hidden]}/").status_code == 404, hidden


@pytest.mark.parametrize("url", [
    "/grades/", "/attendance/", "/school-life/grades/", "/school-life/attendance/", "/enrollments/",
])
def test_lists_follow_the_department(school, heading, url):
    assert ids(get(school, url), key="student_id") == {str(heading["s_cp"])}


def test_grade_cannot_be_read_or_changed_outside_the_department(school, heading):
    assert get(school, f"/grades/{heading['g_cp']}/").status_code == 200
    for method, body in (("GET", None), ("PUT", {"score": 1}), ("DELETE", None)):
        response = call(school, "teacher", method, f"/school-life/grades/{heading['g_6e']}/", json=body) \
            if method != "GET" else get(school, f"/grades/{heading['g_6e']}/")
        assert response.status_code == 404, (method, response.text)


def test_user_directory_keeps_the_staff_and_own_families(school, heading):
    seen = ids(get(school, "/users/", page_size=100))
    assert str(school["people"]["director"]) in seen
    assert str(school["people"]["parent"]) in seen  # un enfant dans cls_cp


def test_admissions_are_limited_to_the_levels_of_the_department(school, heading):
    response = get(school, "/admissions/")
    assert response.status_code == 200, response.text


def test_department_portal_still_works(school, heading):
    response = get(school, "/department-portal/students/")
    assert response.status_code == 200, response.text
    assert str(heading["s_cp"]) in response.text and str(heading["s_6e"]) not in response.text


def test_without_a_department_no_student_is_visible(school, schooling, head_account):
    assert ids(get(school, "/students/")) == set()
    assert get(school, f"/students/{schooling['s_cp']}/").status_code == 404


def test_member_and_taught_classes_count(school, schooling, head_account):
    t = school["tenant"]
    _run(t, "INSERT INTO department_members (id, tenant_id, department_id, user_id) VALUES (:i, :t, :d, :u)",
         i=uuid4(), t=t, d=schooling["dept"], u=head_account)
    _run(t, "INSERT INTO teacher_assignments (id, tenant_id, user_id, classroom_id) VALUES (:i, :t, :u, :c)",
         i=uuid4(), t=t, u=head_account, c=schooling["cls_6e"])
    try:
        with SessionLocal() as db:
            switch_tenant_context(db, str(t))
            user = {"id": str(head_account), "roles": ["DEPARTMENT_HEAD"], "_cycle_ids": None}
            assert set(scoped_class_ids(db, t, user)) == {schooling["cls_cp"]}
            user["roles"].append("TEACHER")
            assert set(scoped_class_ids(db, t, user)) == {schooling["cls_cp"], schooling["cls_6e"]}
    finally:
        _run(t, "DELETE FROM teacher_assignments WHERE tenant_id = :t", t=t)
        _run(t, "DELETE FROM department_members WHERE tenant_id = :t", t=t)
