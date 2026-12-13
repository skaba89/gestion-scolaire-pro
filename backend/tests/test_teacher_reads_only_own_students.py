"""Un enseignant ne voit que les élèves de ses classes (décision du 2026-12-13).

Avant : ``students:read`` / ``grades:read`` / ``attendance:read`` donnaient à tout
enseignant les élèves, notes, présences et contacts de TOUT l'établissement. Règle :
élèves inscrits (ACTIVE, année courante) dans une classe où il est affecté ou présent à
l'emploi du temps. Comptes et données : fixtures du périmètre par cycle, sans affectation
de cycle pour ``teacher``. ``teacher_assignments`` n'existe que sur PostgreSQL.
"""
from datetime import time
from uuid import uuid4

import pytest

from conftest import get_test_client

client = get_test_client()

from sqlalchemy import text  # noqa: E402

from app.core.cycle_scope import scoped_class_ids  # noqa: E402
from app.core.database import SessionLocal, engine, switch_tenant_context  # noqa: E402
from app.models import Student, User, UserRole  # noqa: E402
from app.models.schedule import ScheduleSlot  # noqa: E402
from test_cycle_scope_gate import school, structure  # noqa: E402,F401
from test_cycle_scope_schooling import schooling  # noqa: E402,F401
from test_cycle_scope_students import call, ids, world  # noqa: E402,F401

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="teacher_assignments est créée par migration (PostgreSQL)")


def _run(tenant, sql, **params):
    with SessionLocal() as db:
        switch_tenant_context(db, str(tenant))
        db.execute(text(sql), {k: str(v) for k, v in params.items()})
        db.commit()


@pytest.fixture
def teaching(school, schooling):
    """``teacher`` est affecté à la classe ``cls_cp`` (élève ``s_cp``) et à elle seule."""
    t = school["tenant"]
    _run(t, "INSERT INTO teacher_assignments (id, tenant_id, user_id, classroom_id) VALUES (:i, :t, :u, :c)",
         i=uuid4(), t=t, u=school["people"]["teacher"], c=schooling["cls_cp"])
    yield schooling
    _run(t, "DELETE FROM teacher_assignments WHERE tenant_id = :t", t=t)


def get(school, url, who="teacher", **params):
    return call(school, who, "GET", url, params=params)


def test_student_list_and_total(school, teaching):
    response = get(school, "/students/")
    assert ids(response) == {str(teaching["s_cp"])}
    assert response.json()["total"] == 1


@pytest.mark.parametrize("url", [
    "/students/{s}/", "/students/{s}/enrollment/", "/grades/student/{s}/average/",
    "/homework/submissions/{s}/", "/parents/students/{s}/parents/",
])
def test_student_pages_answer_404_outside_their_classes(school, teaching, url):
    assert get(school, url.format(s=teaching["s_cp"])).status_code == 200
    for hidden in ("s_6e", "s_none"):
        assert get(school, url.format(s=teaching[hidden])).status_code == 404, hidden


def test_semester_routes_answer_404_outside_their_classes(school, teaching):
    for route in ("progression", "validation"):
        url = f"/semesters/{teaching['semester']}/{route}/"
        assert get(school, f"{url}{teaching['s_6e']}/").status_code == 404
        assert get(school, f"{url}{teaching['s_cp']}/").status_code == 200


@pytest.mark.parametrize("url", [
    "/grades/", "/attendance/", "/school-life/grades/", "/school-life/attendance/",
])
def test_grades_and_attendance_lists(school, teaching, url):
    assert ids(get(school, url), key="student_id") == {str(teaching["s_cp"])}


def test_grade_detail_history_and_class_data(school, teaching):
    assert get(school, f"/grades/{teaching['g_cp']}/").status_code == 200
    assert get(school, f"/grades/{teaching['g_6e']}/").status_code == 404
    assert ids(get(school, "/grades/history/")) == {str(teaching["gh_cp"]), str(teaching["gh_cp_old"])}
    assert ids(get(school, "/assessments/")) == {str(teaching["a_cp"]), str(teaching["a_cp_empty"])}
    assert ids(get(school, "/homework/")) == {str(teaching["hw_cp"]), str(teaching["hw_cp2"])}


def test_homework_is_created_only_for_their_classes(school, teaching):
    for klass, expected in (("cls_cp", 201), ("cls_6e", 404)):
        body = {"title": "Devoir", "class_id": str(teaching[klass])}
        assert call(school, "teacher", "POST", "/homework/", json=body).status_code == expected, klass
    assert call(school, "teacher", "POST", "/homework/", json={"title": "Sans classe"}).status_code == 404


def test_family_lists(school, teaching):
    linked = {str(teaching["s_cp"]), str(teaching["s_6e"]), str(teaching["s_none"])}
    assert not ids(get(school, "/parents/unlinked-students/")) & (linked | {str(teaching["s_old_only"])})
    pending = {row["id"] for row in get(school, "/users/pending/").json() if row["type"] == "student"}
    assert pending <= {str(teaching["s_cp"])}
    links = call(school, "teacher", "GET", "/student-parents/",
                 params={"parent_id": str(school["people"]["parent"])})
    assert ids(links, key="student_id") == {str(teaching["s_cp"])}


def test_search_and_badge_lookup(school, teaching):
    found = get(school, "/search/", q="Test", types="students").json()["results"]["students"]["items"]
    assert {item["id"] for item in found} == {str(teaching["s_cp"])}
    with SessionLocal() as db:
        for name in ("s_cp", "s_6e"):
            db.query(Student).filter(Student.id == teaching[name]).update({"card_uid": f"carte-{teaching[name]}"})
        db.commit()
    lookup = "/school-life/check-ins/badges/"
    assert get(school, lookup, qr_code_data=f"carte-{teaching['s_cp']}").json()["student_id"] == str(teaching["s_cp"])
    assert get(school, lookup, qr_code_data=f"carte-{teaching['s_6e']}").json() is None


def test_parent_alert_is_limited_to_their_classes(school, teaching):
    for student, expected in (("s_cp", 200), ("s_6e", 404)):
        body = {"type": "absence", "student_id": str(teaching[student]), "student_name": "X", "details": {}}
        response = call(school, "teacher", "POST", "/notifications/send-parent-alert/", json=body)
        assert response.status_code == expected, (student, response.text)


def test_user_directory_hides_other_families(school, teaching):
    people, t = school["people"], school["tenant"]
    stranger = uuid4()
    with SessionLocal() as db:
        db.add(User(id=stranger, tenant_id=t, email=f"{stranger}@example.com", username=str(stranger), is_active=True))
        db.flush()
        db.add(UserRole(tenant_id=t, user_id=stranger, role="STUDENT"))
        db.query(Student).filter(Student.id == teaching["s_6e"]).update({"user_id": stranger})
        db.commit()
    try:
        seen = ids(get(school, "/users/", page_size=100))
        assert str(people["parent"]) in seen and str(people["director"]) in seen
        assert str(stranger) not in seen
        assert get(school, f"/users/{stranger}/").status_code == 404
        assert get(school, f"/users/{people['director']}/").status_code == 200
        assert str(stranger) in ids(get(school, "/users/", who="admin_residual", page_size=100))
    finally:
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == teaching["s_6e"]).update({"user_id": None})
            db.query(UserRole).filter(UserRole.user_id == stranger).delete()
            db.query(User).filter(User.id == stranger).delete()
            db.commit()


@pytest.mark.parametrize("url", [
    "/point-transactions/", "/student-achievements/", "/gamification/event-logs/",
    "/analytics/elearning/enrollments/", "/school-life/check-ins/sessions/", "/student-check-ins/",
])
def test_filtered_raw_sql_routes_still_answer(school, teaching, url):
    """Le fragment ajouté doit rester du SQL valide (ces listes avalent parfois l'erreur)."""
    assert get(school, url).status_code == 200, url


def test_points_follow_the_student_account(school, teaching):
    t = school["tenant"]
    # ``point_transactions.student_id`` désigne le compte : on emprunte deux comptes existants.
    mine, other = school["people"]["parent"], school["people"]["secretary_free"]
    with SessionLocal() as db:
        db.query(Student).filter(Student.id == teaching["s_cp"]).update({"user_id": mine})
        db.query(Student).filter(Student.id == teaching["s_6e"]).update({"user_id": other})
        db.commit()
    for account in (mine, other):
        _run(t, "INSERT INTO point_transactions (id, tenant_id, student_id, points, reason, category, created_at) "
                "VALUES (:i, :t, :s, 5, 'test', 'manual', NOW())", i=uuid4(), t=t, s=account)
    try:
        assert ids(get(school, "/point-transactions/"), key="student_id") == {str(mine)}
        assert len(ids(get(school, "/point-transactions/", who="admin_residual"), key="student_id")) == 2
    finally:
        _run(t, "DELETE FROM point_transactions WHERE tenant_id = :t", t=t)
        with SessionLocal() as db:
            db.query(Student).filter(Student.tenant_id == t).update({"user_id": None})
            db.commit()


def test_teacher_without_class_sees_no_student(school, schooling):
    assert ids(get(school, "/students/")) == set()
    assert get(school, "/grades/").json()["total"] == 0
    assert get(school, f"/students/{schooling['s_cp']}/").status_code == 404


def test_a_schedule_slot_is_enough(school, schooling):
    t = school["tenant"]
    slot = uuid4()
    with SessionLocal() as db:
        db.add(ScheduleSlot(id=slot, tenant_id=t, class_id=schooling["cls_6e"], subject_id=schooling["subject"],
                            teacher_id=school["people"]["teacher"], day_of_week=1,
                            start_time=time(8), end_time=time(9)))
        db.commit()
    try:
        assert ids(get(school, "/students/")) == {str(schooling["s_6e"])}
    finally:
        with SessionLocal() as db:
            db.query(ScheduleSlot).filter(ScheduleSlot.id == slot).delete()
            db.commit()


def test_teacher_who_is_also_a_parent_keeps_their_own_children(school, teaching):
    """Ses enfants restent visibles, sans ouvrir le reste de leur classe."""
    from app.core.cycle_scope import student_scope_clause, student_scope_sql

    t = school["tenant"]
    user = {"id": str(school["people"]["parent"]), "roles": ["TEACHER", "PARENT"], "_cycle_ids": None}
    with SessionLocal() as db:
        switch_tenant_context(db, str(t))
        scope = scoped_class_ids(db, t, user)
        assert list(scope) == []  # n'enseigne aucune classe
        seen = {row[0] for row in db.query(Student.id).filter(
            Student.tenant_id == t, student_scope_clause(Student.id, scope, tenant_id=t))}
        sql, binds = student_scope_sql("s.id", scope, tenant_id=t, tag="own")
        raw = {row[0] for row in db.execute(
            text(f"SELECT s.id FROM students s WHERE s.tenant_id = :t AND {sql}").bindparams(*binds), {"t": str(t)})}
    assert seen == raw == {teaching["s_cp"], teaching["s_6e"], teaching["s_none"]}


@pytest.mark.parametrize("roles", [["TEACHER", "DIRECTOR"], ["TENANT_ADMIN"], ["SECRETARY"], ["DEPARTMENT_HEAD", "STAFF"]])
def test_management_roles_stay_unrestricted(school, teaching, roles):
    with SessionLocal() as db:
        assert scoped_class_ids(
            db, school["tenant"], {"id": str(uuid4()), "roles": roles, "_cycle_ids": None}) is None


def test_student_sees_the_teachers_of_their_class(school, teaching):
    """« active » / « ACTIVE » : la liste des enseignants de l'élève était toujours vide."""
    t, account = school["tenant"], school["people"]["parent"]
    with SessionLocal() as db:
        db.query(Student).filter(Student.id == teaching["s_cp"]).update({"user_id": account})
        db.commit()
    try:
        assert str(school["people"]["teacher"]) in ids(get(school, "/students/messaging-recipients/", who="parent"))
    finally:
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == teaching["s_cp"]).update({"user_id": None})
            db.commit()
