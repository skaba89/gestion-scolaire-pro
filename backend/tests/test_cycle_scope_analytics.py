"""Lot B2e-1 : indicateurs académiques et tableau de bord par cycle.

Un compte du personnel limité à des cycles (ici le primaire : classes ``cls_cp`` et ``cls_old``)
ne voit dans les indicateurs que les élèves de son périmètre (règle Q1 : inscription ACTIVE de
l'année en cours) ; les classes et enseignants comptés sont ceux des classes du périmètre. Un
compte non restreint voit toujours tout l'établissement.

Données : ``s_cp`` (primaire, deux notes, une présence), ``s_6e`` (collège, trois notes, une
absence), ``s_none`` (sans inscription, une note, une absence), un autre établissement.
PostgreSQL uniquement (SQL brut : ``TO_CHAR``, ``INTERVAL``, tables créées hors ORM).
"""
from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4

import pytest

from conftest import get_test_client

client = get_test_client()

from sqlalchemy import text  # noqa: E402

from app.core.cycle_routes import Policy, policy_for  # noqa: E402
from app.core.database import SessionLocal, engine, switch_tenant_context  # noqa: E402
from app.models.assessment import Assessment  # noqa: E402
from app.models.attendance import Attendance  # noqa: E402
from app.models.grade import Grade  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus  # noqa: E402
from app.models.schedule import ScheduleSlot  # noqa: E402
from app.models.subject import Subject  # noqa: E402
from app.services.dashboard_home import admin_home, teacher_home  # noqa: E402
from test_cycle_scope_gate import school, structure  # noqa: E402,F401
from test_cycle_scope_students import call, world  # noqa: E402,F401

IS_SQLITE = engine.dialect.name == "sqlite"
needs_postgres = pytest.mark.skipif(IS_SQLITE, reason="SQL brut (TO_CHAR, INTERVAL, tables hors ORM) : PostgreSQL uniquement")

YESTERDAY = date.today() - timedelta(days=1)
RESTRICTED = ("secretary", "director")
UNRESTRICTED = ("secretary_free",)

LOT_ROUTES = (
    "/analytics/academic-kpis/", "/analytics/academic-stats/", "/analytics/students-at-risk/",
    "/analytics/operational-kpis/", "/analytics/attendance-trend/", "/analytics/grades-distribution/",
    "/analytics/dashboard-kpis/", "/analytics/risk-scores/summary/", "/analytics/risk-scores/",
    "/analytics/home/",
)


# Registre lu par test_cycle_scope_students::test_every_filtered_route_has_a_behavioural_test.
ANALYTICS_ROUTE_TESTS = {
    ("GET", "/analytics/academic-kpis/"): "test_academic_kpis_cover_only_the_scope",
    ("GET", "/analytics/academic-stats/"): "test_academic_stats_break_down_only_the_classes_of_the_scope",
    ("GET", "/analytics/students-at-risk/"): "test_students_at_risk_lists_only_students_of_the_scope",
    ("GET", "/analytics/operational-kpis/"): "test_operational_kpis_cover_only_the_scope",
    ("GET", "/analytics/attendance-trend/"): "test_attendance_trend_counts_only_the_scope",
    ("GET", "/analytics/grades-distribution/"): "test_grades_distribution_counts_only_the_scope",
    ("GET", "/analytics/dashboard-kpis/"): "test_dashboard_kpis_cover_only_the_scope",
    ("GET", "/analytics/home/"): "test_home_covers_only_the_scope",
    ("GET", "/analytics/risk-scores/summary/"): "test_risk_summary_counts_only_the_scope",
    ("GET", "/analytics/risk-scores/"): "test_risk_scores_never_list_a_student_out_of_scope_even_when_asked",
}


def test_the_routes_of_the_lot_are_filtered():
    for route in LOT_ROUTES:
        assert policy_for("GET", f"/api/v1{route}") is Policy.FILTERED, route


@pytest.mark.parametrize("route", [
    "/analytics/ministry-kpis/", "/analytics/ministry-stats/levels/", "/analytics/ministry-export/csv/",
    "/analytics/elearning/courses/",
])
def test_routes_outside_the_lot_stay_denied(route):
    assert policy_for("GET", f"/api/v1{route}") is Policy.DENY


def test_cash_flow_forecast_stays_denied():
    """Projection fictive (valeurs codées en dur) : jamais ouverte à un compte restreint."""
    assert policy_for("POST", "/api/v1/analytics/cash-flow-forecast/") is Policy.DENY


@pytest.fixture
def analytics(school, world):
    t, o = school["tenant"], school["other"]
    people = school["people"]
    with SessionLocal() as db:
        for tid, student, score in (
            (t, "s_cp", 15.0), (t, "s_cp", 8.0),
            (t, "s_6e", 18.0), (t, "s_6e", 4.0), (t, "s_6e", 12.0),
            (t, "s_none", 3.0),
            (o, "s_foreign", 2.0),
        ):
            db.add(Grade(tenant_id=tid, student_id=world[student], score=score, max_score=20.0,
                         academic_year_id=world["foreign_year"] if tid == o else world["year"]))
        for tid, student, status in (
            (t, "s_cp", "PRESENT"), (t, "s_6e", "ABSENT"), (t, "s_none", "ABSENT"), (o, "s_foreign", "ABSENT"),
        ):
            db.add(Attendance(tenant_id=tid, student_id=world[student], date=YESTERDAY, status=status))
        for tid, student, total, paid in (
            (t, "s_cp", 100000.0, 40000.0), (t, "s_6e", 50000.0, 0.0), (o, "s_foreign", 999000.0, 0.0),
        ):
            db.add(Invoice(tenant_id=tid, student_id=world[student], invoice_number=f"INV-A-{uuid4().hex[:10]}",
                           issue_date=YESTERDAY, due_date=YESTERDAY, subtotal=total, total_amount=total,
                           paid_amount=paid, status=InvoiceStatus.PARTIAL if paid else InvoiceStatus.PENDING))
        db.commit()

    with SessionLocal() as db:
        for tid in (t, o):
            switch_tenant_context(db, str(tid))
            if tid == t:
                for teacher, klass in (("teacher", "cls_cp"), ("teacher_residual", "cls_6e")):
                    db.execute(text(
                        "INSERT INTO teacher_assignments (tenant_id, user_id, classroom_id) "
                        "VALUES (CAST(:tid AS uuid), CAST(:uid AS uuid), CAST(:cid AS uuid))"
                    ), {"tid": str(t), "uid": str(people[teacher]), "cid": str(world[klass])})
                rows = (("s_cp", "HIGH", 0.7), ("s_6e", "CRITICAL", 0.9))
            else:
                rows = (("s_foreign", "CRITICAL", 0.95),)
            for student, level, score in rows:
                db.execute(text(
                    "INSERT INTO student_risk_scores (tenant_id, student_id, risk_level, risk_score, calculated_at) "
                    "VALUES (CAST(:tid AS uuid), CAST(:sid AS uuid), :lvl, :score, NOW())"
                ), {"tid": str(tid), "sid": str(world[student]), "lvl": level, "score": score})
        db.commit()

    yield world

    with SessionLocal() as db:
        for tid in (t, o):
            switch_tenant_context(db, str(tid))
            for table in ("teacher_assignments", "student_risk_scores"):
                db.execute(text(f"DELETE FROM {table} WHERE tenant_id = CAST(:tid AS uuid)"), {"tid": str(tid)})
            for model in (Grade, Attendance, Invoice):
                db.query(model).filter(model.tenant_id == tid).delete()
        db.commit()


def get(school, who, route, **params):
    response = call(school, who, "GET", route, params=params or None)
    assert response.status_code == 200, (who, route, response.text)
    return response.json()


# --- Indicateurs académiques ----------------------------------------------------------------

@needs_postgres
def test_academic_kpis_cover_only_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/academic-kpis/")
        # s_cp : notes 15 et 8, moyenne 11,5 : un élève, admis (taux toujours calculé sur les notes).
        assert body == {"overallSuccessRate": 50.0, "totalStudents": 1, "passingStudents": 1,
                        "failingStudents": 0, "averageGrade": 11.5}, who
    free = get(school, "secretary_free", "/analytics/academic-kpis/")
    # Établissement entier : 3 élèves notés (s_cp 11,5 et s_6e 11,33 admis ; s_none 3 en difficulté),
    # jamais le nombre de notes (6) ; 4 inscriptions actives de l'année (s_cp, s_6e, s_nolevel, s_nocycle).
    assert (free["passingStudents"], free["failingStudents"]) == (2, 1)
    assert free["totalStudents"] == 4


@needs_postgres
def test_academic_stats_break_down_only_the_classes_of_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/academic-stats/")
        assert [(c["class_name"], c["total_students"]) for c in body["byClass"]] == [("cls_cp", 2)], who
        assert sum(1 for _ in body["bySubject"]) <= 1
    free = get(school, "secretary_free", "/analytics/academic-stats/")
    assert "cls_6e" in {c["class_name"] for c in free["byClass"]}


@needs_postgres
def test_students_at_risk_lists_only_students_of_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/students-at-risk/")
        assert [s["student_id"] for s in body["students"]] == [str(analytics["s_cp"])], who
        assert body["summary"]["total"] == 1
    free = get(school, "secretary_free", "/analytics/students-at-risk/")
    assert {s["student_id"] for s in free["students"]} == {
        str(analytics["s_cp"]), str(analytics["s_6e"]), str(analytics["s_none"])}


@needs_postgres
def test_grades_distribution_counts_only_the_scope(school, analytics):
    for who in RESTRICTED:
        buckets = {b["range"]: b["count"] for b in get(school, who, "/analytics/grades-distribution/")}
        assert sum(buckets.values()) == 2 and buckets["14-16"] == 1 and buckets["5-10"] == 1, who
    free = {b["range"]: b["count"] for b in get(school, "secretary_free", "/analytics/grades-distribution/")}
    assert sum(free.values()) == 6


@needs_postgres
def test_attendance_trend_counts_only_the_scope(school, analytics):
    for who in RESTRICTED:
        days = get(school, who, "/analytics/attendance-trend/")
        assert [(d["présents"], d["absents"]) for d in days] == [(1, 0)], who
    free = get(school, "secretary_free", "/analytics/attendance-trend/")
    assert [(d["présents"], d["absents"]) for d in free] == [(1, 2)]


@needs_postgres
def test_operational_kpis_cover_only_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/operational-kpis/")
        assert body["studentAttendanceRate"] == 100.0 and body["totalEnrollments"] == 1, who
    free = get(school, "secretary_free", "/analytics/operational-kpis/")
    assert free["studentAttendanceRate"] == 33.33


@needs_postgres
def test_dashboard_kpis_cover_only_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/dashboard-kpis/")
        assert body["totalStudents"] == 1, who
        assert body["classroomCount"] == 2  # cls_cp et cls_old (niveau CP)
        assert body["teacherCount"] == 1    # seul l'enseignant affecté à cls_cp
        assert (body["totalRevenue"], body["collectedRevenue"]) == (100000.0, 40000.0)
        assert body["attendanceRate"] == 100.0 and body["avgGrade"] == 11.5
    free = get(school, "secretary_free", "/analytics/dashboard-kpis/")
    assert free["totalRevenue"] == 150000.0 and free["classroomCount"] >= 5


# --- Scores de risque -----------------------------------------------------------------------

@needs_postgres
def test_risk_summary_counts_only_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/risk-scores/summary/")
        assert (body["total"], body["high"], body["critical"]) == (1, 1, 0), who
    free = get(school, "secretary_free", "/analytics/risk-scores/summary/")
    assert (free["total"], free["high"], free["critical"]) == (2, 1, 1)


@needs_postgres
def test_risk_scores_never_list_a_student_out_of_scope_even_when_asked(school, analytics):
    for who in RESTRICTED:
        rows = get(school, who, "/analytics/risk-scores/")
        assert [r["student_id"] for r in rows] == [str(analytics["s_cp"])], who
        asked = get(school, who, "/analytics/risk-scores/", student_ids=str(analytics["s_6e"]))
        assert asked == []
    free = get(school, "secretary_free", "/analytics/risk-scores/")
    assert {r["student_id"] for r in free} == {str(analytics["s_cp"]), str(analytics["s_6e"])}


# --- Compte restreint sans classe -----------------------------------------------------------

@needs_postgres
def test_a_restricted_account_whose_cycle_has_no_class_gets_empty_indicators(school, analytics):
    """Un compte limité à un cycle qui n'a encore aucune classe (lycée) ne voit rien."""
    from app.models import EducationCycle, StaffCycleAssignment
    lycee = uuid4()
    with SessionLocal() as db:
        switch_tenant_context(db, str(school["tenant"]))
        db.add(EducationCycle(id=lycee, tenant_id=school["tenant"], code="LYCEE", name="lycee",
                              institution_type="secondary", period_type="TRIMESTER", order_index=9,
                              is_active=True, revision=1))
        db.flush()
        db.query(StaffCycleAssignment).filter(
            StaffCycleAssignment.tenant_id == school["tenant"],
            StaffCycleAssignment.user_id == school["people"]["secretary"],
        ).delete()
        db.add(StaffCycleAssignment(tenant_id=school["tenant"], user_id=school["people"]["secretary"],
                                    cycle_id=lycee))
        db.commit()
    body = get(school, "secretary", "/analytics/dashboard-kpis/")
    assert (body["totalStudents"], body["classroomCount"], body["teacherCount"], body["totalRevenue"]) == (0, 0, 0, 0)
    assert get(school, "secretary", "/analytics/risk-scores/") == []


# --- Accueil : à traiter aujourd'hui ---------------------------------------------------------

# Mercredi 10 h : le cours de 8 h a commencé, celui de 14 h est à venir.
WEDNESDAY = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def lessons(school, analytics):
    """cls_cp et cls_6e ont cours le mercredi à 8 h, l'enseignant « teacher » a aussi cls_cp à 14 h."""
    t, people = school["tenant"], school["people"]
    with SessionLocal() as db:
        switch_tenant_context(db, str(t))
        for klass, teacher, start in (("cls_cp", "teacher", 8), ("cls_6e", "teacher_residual", 8), ("cls_cp", "teacher", 14)):
            db.add(ScheduleSlot(tenant_id=t, class_id=analytics[klass], subject_id=analytics["subject"],
                                teacher_id=people[teacher], day_of_week=3, start_time=time(start), end_time=time(start + 2)))
        for name, klass, day in (("Contrôle CP", "cls_cp", 1), ("Contrôle 6e", "cls_6e", 1), ("Futur", "cls_cp", 20)):
            db.add(Assessment(tenant_id=t, name=name, max_score=20.0, date=datetime(2026, 12, day),
                              subject_id=analytics["subject"], class_id=analytics[klass]))
        db.commit()
    yield analytics
    with SessionLocal() as db:
        switch_tenant_context(db, str(t))
        for model in (ScheduleSlot, Grade, Assessment):
            db.query(model).filter(model.tenant_id == t).delete()
        db.commit()


def home_of(school, who, now=WEDNESDAY):
    cycles = {"secretary": frozenset({str(school["cycles"]["primaire"])}), "secretary_free": None}
    user = {"id": str(school["people"][who]), "roles": ["SECRETARY"], "_cycle_ids": cycles[who]}
    with SessionLocal() as db:
        switch_tenant_context(db, str(school["tenant"]))
        return admin_home(db, tenant_id=str(school["tenant"]), user=user, now=now)


def teacher_of(school, who, now=WEDNESDAY):
    with SessionLocal() as db:
        switch_tenant_context(db, str(school["tenant"]))
        return teacher_home(db, tenant_id=str(school["tenant"]), teacher_id=str(school["people"][who]), now=now)


@needs_postgres
def test_home_covers_only_the_scope(school, analytics):
    for who in RESTRICTED:
        body = get(school, who, "/analytics/home/")
        assert (body["finance"]["invoiced"], body["finance"]["collected"], body["finance"]["outstanding"]) == (
            100000.0, 40000.0, 60000.0), who
        assert all(row["id"] == str(analytics["cls_cp"]) for row in body["classesToWatch"]), who
    free = get(school, "secretary_free", "/analytics/home/")
    assert free["finance"]["outstanding"] == 110000.0
    # cls_6e : présence 0 % ; l'élève sans inscription n'ajoute aucune classe.
    watched = {row["id"]: row for row in free["classesToWatch"]}
    assert set(watched) == {str(analytics["cls_6e"])}
    assert watched[str(analytics["cls_6e"])]["attendanceRate"] == 0.0
    assert watched[str(analytics["cls_6e"])]["students"] == 1


@needs_postgres
def test_home_is_denied_to_teachers_and_families(school, analytics):
    for who in ("teacher", "parent"):
        assert call(school, who, "GET", "/analytics/home/").status_code == 403, who


@needs_postgres
def test_home_never_reports_a_missing_measure_as_zero(school, analytics):
    """Pas d'emploi du temps : « sans appel » est inconnu. Pas d'appel aujourd'hui : présence inconnue."""
    body = get(school, "secretary_free", "/analytics/home/")
    assert body["classesWithoutRollCall"] is None
    assert body["attendanceToday"] is None


@needs_postgres
def test_classes_without_roll_call_follow_the_schedule(school, lessons):
    names = {str(lessons["cls_cp"]), str(lessons["cls_6e"])}
    assert {row["id"] for row in home_of(school, "secretary_free")["classesWithoutRollCall"]} == names
    assert {row["id"] for row in home_of(school, "secretary")["classesWithoutRollCall"]} == {str(lessons["cls_cp"])}
    # Avant le premier cours, et un jour sans cours : rien à signaler.
    for moment in (WEDNESDAY.replace(hour=7), WEDNESDAY + timedelta(days=1)):
        assert home_of(school, "secretary_free", moment)["classesWithoutRollCall"] == []
    with SessionLocal() as db:
        # Un appel avec classe, et un appel ancien sans classe : les deux comptent.
        db.add(Attendance(tenant_id=school["tenant"], student_id=lessons["s_cp"], date=WEDNESDAY.date(),
                          status="PRESENT", classroom_id=lessons["cls_cp"]))
        db.add(Attendance(tenant_id=school["tenant"], student_id=lessons["s_6e"], date=WEDNESDAY.date(), status="ABSENT"))
        db.commit()
    body = home_of(school, "secretary_free")
    assert body["classesWithoutRollCall"] == []
    assert body["attendanceToday"] == 50.0


@needs_postgres
def test_overdue_invoices_and_monthly_payments(school, lessons):
    t = school["tenant"]
    with SessionLocal() as db:
        for number, status, due in (("OLD", "PARTIAL", date(2026, 11, 1)), ("VOID", "CANCELLED", date(2026, 1, 1)),
                                    ("NEW", "PENDING", date(2026, 12, 1))):
            db.add(Invoice(tenant_id=t, student_id=lessons["s_cp"], invoice_number=f"{number}-{uuid4().hex[:8]}",
                           issue_date=due, due_date=due, subtotal=1000.0, total_amount=1000.0,
                           paid_amount=300.0 if status == "PARTIAL" else 0.0, status=InvoiceStatus(status)))
        for month, status, amount in ((10, "COMPLETED", 500.0), (12, "COMPLETED", 70.0), (12, "REVERSED", 900.0)):
            db.add(Payment(tenant_id=t, student_id=lessons["s_cp"], amount=amount, payment_date=date(2026, month, 5),
                           payment_method=PaymentMethod.CASH, status=PaymentStatus(status)))
        db.commit()
    try:
        # Ni la facture annulée, ni celle échue depuis moins de 30 jours.
        finance = home_of(school, "secretary")["finance"]
        assert (finance["overdueCount"], finance["overdueAmount"]) == (1, 700.0)
        assert finance["collectedByMonth"] == [
            {"month": "2026-09", "amount": 0.0}, {"month": "2026-10", "amount": 500.0},
            {"month": "2026-11", "amount": 0.0}, {"month": "2026-12", "amount": 70.0}]
    finally:
        with SessionLocal() as db:
            switch_tenant_context(db, str(t))
            db.query(Payment).filter(Payment.tenant_id == t).delete()
            db.commit()


@needs_postgres
def test_teacher_home_shows_only_their_classes(school, lessons):
    body = teacher_of(school, "teacher")
    assert [(row["start_time"], row["roll_call"]) for row in body["lessonsToday"]] == [("08:00", "to_call"), ("14:00", "upcoming")]
    assert {row["class_id"] for row in body["lessonsToday"]} == {str(lessons["cls_cp"])}
    # Ni l'évaluation de l'autre classe, ni celle à venir.
    assert [(row["name"], row["graded"], row["expected"]) for row in body["assessmentsToGrade"]] == [("Contrôle CP", 0, 1)]
    followed = {row["id"] for row in body["studentsToFollow"]}
    assert str(lessons["s_6e"]) not in followed

    other = teacher_of(school, "teacher_residual")
    assert [row["name"] for row in other["assessmentsToGrade"]] == ["Contrôle 6e"]


@needs_postgres
def test_teacher_home_updates_once_the_work_is_done(school, lessons):
    t = school["tenant"]
    with SessionLocal() as db:
        switch_tenant_context(db, str(t))
        assessment = db.query(Assessment).filter(Assessment.tenant_id == t, Assessment.name == "Contrôle CP").one()
        db.add(Grade(tenant_id=t, student_id=lessons["s_cp"], assessment_id=assessment.id, score=6.0, max_score=20.0,
                     academic_year_id=lessons["year"]))
        db.add(Attendance(tenant_id=t, student_id=lessons["s_cp"], date=WEDNESDAY.date(), status="ABSENT",
                          classroom_id=lessons["cls_cp"]))
        db.commit()
    body = teacher_of(school, "teacher")
    assert {row["roll_call"] for row in body["lessonsToday"]} == {"done"}
    assert body["assessmentsToGrade"] == []
    followed = {row["id"]: row for row in body["studentsToFollow"]}
    assert followed[str(lessons["s_cp"])]["absences"] == 1


@needs_postgres
def test_teacher_average_ignores_the_subjects_of_colleagues(school, lessons):
    """L'enseignant n'enseigne que « subject » à cls_cp : une note d'une autre matière n'entre pas dans la moyenne."""
    t, stranger = school["tenant"], uuid4()
    with SessionLocal() as db:
        switch_tenant_context(db, str(t))
        db.execute(text("UPDATE teacher_assignments SET subject_id = CAST(:s AS uuid) WHERE tenant_id = CAST(:t AS uuid)"),
                   {"s": str(lessons["subject"]), "t": str(t)})
        db.query(Grade).filter(Grade.tenant_id == t).delete()
        db.add(Subject(id=stranger, tenant_id=t, name="Autre", code="AUT"))
        db.flush()
        for subject, score in ((lessons["subject"], 8.0), (stranger, 0.0)):
            db.add(Grade(tenant_id=t, student_id=lessons["s_cp"], subject_id=subject, score=score, max_score=20.0,
                         academic_year_id=lessons["year"]))
        db.commit()
    followed = teacher_of(school, "teacher")["studentsToFollow"]
    assert [(row["id"], row["average"]) for row in followed] == [(str(lessons["s_cp"]), 8.0)]


@needs_postgres
def test_teacher_dashboard_route_returns_the_home_blocks(school, lessons):
    body = get(school, "teacher", "/teachers/dashboard/")
    assert {"assignments", "schedule", "assessments", "lessonsToday", "assessmentsToGrade", "studentsToFollow"} <= set(body)
