"""P16 : absence automatique de l'élève inscrit qui n'a pas badgé, sans jamais inscrire de fausse absence."""
import asyncio
import uuid
from datetime import date, datetime, time, timedelta, timezone

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, StudentCheckIn  # noqa: E402
from app.models.academic_year import AcademicYear  # noqa: E402
from app.models.attendance import Attendance  # noqa: E402
from app.models.classroom import Classroom  # noqa: E402
from app.models.enrollment import Enrollment  # noqa: E402
from app.models.id_badge import IdBadge  # noqa: E402
from app.models.kiosk_device import KioskDevice  # noqa: E402
from app.models.room import Room  # noqa: E402
from app.models.schedule import ScheduleSlot  # noqa: E402
from app.models.school_event import SchoolEvent  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.subject import Subject  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services import badge_absence  # noqa: E402
from app.services.badge_absence import AUTO_ABSENCE_REASON, mark_absences  # noqa: E402
from app.workers.tasks import WorkerSettings, mark_badge_absences_job  # noqa: E402

postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="SQL propre à PostgreSQL")
DAY = date(2026, 11, 18)
NOW = datetime.combine(DAY, time(10, 35))   # cours de 8 h à 10 h, terminé depuis 35 min


@pytest.fixture(autouse=True)
def _clean():
    yield
    app.dependency_overrides.pop(get_current_user, None)
    with SessionLocal() as db:   # les autres tests ne doivent pas hériter d'écoles où l'option est active
        for tenant in db.query(Tenant).filter(Tenant.slug.like("abs-%")):
            tenant.is_active = False
        db.commit()


def at(hour: int, minute: int = 0) -> datetime:
    return datetime.combine(DAY, time(hour, minute))


class School:
    def __init__(self, *, on: bool = True, students: int = 2, start=time(8), end=time(10)):
        self.id, self.room, self.klass, self.subject, self.year, self.device = (uuid.uuid4() for _ in range(6))
        self.students = [uuid.uuid4() for _ in range(students)]
        with SessionLocal() as db:
            db.add(Tenant(id=self.id, name="École Absence", slug=f"abs-{self.id.hex[:8]}", type="secondary", country="GN",
                          is_active=True, settings={"autoAbsenceFromBadge": True} if on else {}))
            db.flush()
            db.add_all([
                Room(id=self.room, tenant_id=self.id, name="Salle 1"), Classroom(id=self.klass, tenant_id=self.id, name="6A"),
                Subject(id=self.subject, tenant_id=self.id, name="Maths"),
                AcademicYear(id=self.year, tenant_id=self.id, name="2026-2027", code=f"Y{self.id.hex[:6]}",
                             start_date=date(2026, 9, 1), end_date=date(2027, 7, 1))])
            db.flush()
            db.add(KioskDevice(id=self.device, tenant_id=self.id, label="Borne", token_hash=uuid.uuid4().hex, room_id=self.room))
            for sid in self.students:
                self._student(db, sid)
            db.commit()
        self.slot = self.add_slot(start, end)

    def _student(self, db, sid):
        db.add(Student(id=sid, tenant_id=self.id, registration_number=f"M-{sid.hex[:8]}", first_name="Awa", last_name="Fictive",
                       date_of_birth=date(2012, 1, 1), gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
        db.flush()
        db.add(Enrollment(tenant_id=self.id, student_id=sid, class_id=self.klass, academic_year_id=self.year, status="ACTIVE"))
        db.add(IdBadge(tenant_id=self.id, holder_type="STUDENT", student_id=sid, card_uid=f"C-{sid.hex}", status="ACTIVE"))

    def add_slot(self, start, end, subject=None):
        slot = uuid.uuid4()
        self.run(lambda db: db.add(ScheduleSlot(id=slot, tenant_id=self.id, class_id=self.klass, room_id=self.room,
                                                subject_id=subject or self.subject, day_of_week=DAY.isoweekday(),
                                                start_time=start, end_time=end)))
        return slot

    def run(self, action):
        with SessionLocal() as db:
            action(db)
            db.commit()

    def scan(self, student: int, when: datetime, direction="IN"):
        self.run(lambda db: db.add(StudentCheckIn(tenant_id=self.id, student_id=self.students[student], checked_at=when,
                                                  direction=direction, source="KIOSK", kiosk_device_id=self.device)))

    def attendance(self) -> list:
        with SessionLocal() as db:
            rows = db.query(Attendance).filter(Attendance.tenant_id == self.id).all()
            return sorted((self.students.index(r.student_id), r.status, r.reason) for r in rows)


ABSENT_1 = [(1, "ABSENT", AUTO_ABSENCE_REASON)]


def test_student_without_scan_is_absent_once_and_logged():
    school = School()
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    mark_absences(NOW + timedelta(minutes=15))
    assert school.attendance() == ABSENT_1
    with SessionLocal() as db:
        [entry] = db.query(AuditLog).filter(AuditLog.tenant_id == school.id, AuditLog.action == "AUTO_ABSENCE").all()
        assert entry.details["count"] == 1 and entry.user_id == badge_absence.SYSTEM_ACTOR


def test_option_is_off_by_default():
    school = School(on=False)
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    assert school.attendance() == []


@pytest.mark.parametrize("now", [at(9, 59), at(10, 29), at(16, 5)])
def test_nothing_before_30_minutes_nor_after_6_hours(now):
    school = School()
    school.scan(0, at(8, 5))
    mark_absences(now)
    assert school.attendance() == []


def test_course_without_any_scan_marks_nobody():
    school = School()
    mark_absences(NOW)
    assert school.attendance() == []


def test_holiday_marks_nobody():
    school = School()
    school.scan(0, at(8, 5))
    school.run(lambda db: db.add(SchoolEvent(tenant_id=school.id, title="Congé", event_type="holiday",
                                             start_date=at(0) - timedelta(days=1), end_date=at(0) + timedelta(days=1))))
    mark_absences(NOW)
    assert school.attendance() == []


def test_existing_record_is_never_changed():
    school = School()
    school.scan(0, at(8, 5))
    school.run(lambda db: db.add(Attendance(tenant_id=school.id, student_id=school.students[1], date=DAY, status="EXCUSED",
                                            reason="Malade", subject_id=school.subject, classroom_id=school.klass)))
    mark_absences(NOW)
    assert school.attendance() == [(1, "EXCUSED", "Malade")]


@pytest.mark.parametrize("change", [
    {"status": "REVOKED"}, {"expires_on": DAY - timedelta(days=1)}, {"issued_at": at(9)}])
def test_student_without_usable_card_is_not_marked(change):
    school = School()
    school.scan(0, at(8, 5))
    school.run(lambda db: db.query(IdBadge).filter(IdBadge.student_id == school.students[1]).update(change))
    mark_absences(NOW)
    assert school.attendance() == []


@pytest.mark.parametrize("change", [{"status": "WITHDRAWN"}, {"enrollment_date": DAY + timedelta(days=1)}])
def test_student_not_enrolled_that_day_is_not_marked(change):
    school = School()
    school.scan(0, at(8, 5))
    school.run(lambda db: db.query(Enrollment).filter(Enrollment.student_id == school.students[1]).update(change))
    mark_absences(NOW)
    assert school.attendance() == []


@pytest.mark.parametrize("left,expected", [(False, []), (True, ABSENT_1)])
def test_student_still_in_the_room_from_the_previous_course_is_not_marked(left, expected):
    school = School()
    school.scan(1, at(6, 30))
    if left:
        school.scan(1, at(7, 30), "OUT")
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    assert school.attendance() == expected


def test_absence_removed_by_the_school_does_not_come_back():
    school = School()
    school.scan(0, at(8, 5))
    # Le journal porte l'heure réelle : le cours doit être antérieur à maintenant.
    mark_absences(NOW)
    school.run(lambda db: db.query(AuditLog).filter(AuditLog.tenant_id == school.id).update({"created_at": NOW}))
    school.run(lambda db: db.query(Attendance).filter(Attendance.tenant_id == school.id).delete())
    mark_absences(NOW + timedelta(minutes=15))
    assert school.attendance() == []


def test_course_ending_just_before_midnight_is_processed_the_next_day():
    school = School(start=time(22), end=time(23, 50))
    school.scan(0, at(22, 5))
    mark_absences(datetime.combine(DAY + timedelta(days=1), time(0, 25)))
    assert school.attendance() == ABSENT_1


def test_schools_are_isolated_and_an_error_does_not_stop_the_others(monkeypatch):
    broken, healthy, silent = School(), School(), School()
    for school in (broken, healthy):
        school.scan(0, at(8, 5))
    original = badge_absence.mark_absences_for_tenant

    def flaky(db, tenant_id, now):
        if tenant_id == broken.id:
            raise RuntimeError("panne simulée")
        return original(db, tenant_id, now)

    monkeypatch.setattr(badge_absence, "mark_absences_for_tenant", flaky)
    assert mark_absences(NOW)["failed"] == 1
    assert (broken.attendance(), healthy.attendance(), silent.attendance()) == ([], ABSENT_1, [])


@pytest.mark.parametrize("delay,expected", [(-1, False), (1, True)])
def test_only_a_scan_made_before_the_absence_contradicts_it(delay, expected):
    school = School()
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    school.run(lambda db: db.query(Attendance).filter(Attendance.tenant_id == school.id).update({"created_at": NOW}))
    with SessionLocal() as db:
        assert badge_absence.drop_automatic_absence(
            db, tenant_id=school.id, student_id=school.students[1], day=DAY, subject_id=school.subject,
            scanned_at=NOW - timedelta(hours=delay)) is expected


def _headers(school: School, role: str = "TENANT_ADMIN") -> dict:
    user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": str(school.id), "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return {"Authorization": f"Bearer {create_access_token({'sub': user['id'], 'tenant_id': str(school.id), 'roles': [role]})}"}


@postgres_only
@pytest.mark.parametrize("bulk", [False, True])
def test_roll_call_entered_later_replaces_the_automatic_absence(bulk):
    school = School()
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    record = {"student_id": str(school.students[1]), "date": DAY.isoformat(), "status": "PRESENT",
              "subject_id": str(school.subject), "classroom_id": str(school.klass)}
    url, body = ("/api/v1/attendance/bulk/", {"records": [record]}) if bulk else ("/api/v1/attendance/", record)
    assert client.post(url, json=body, headers=_headers(school)).status_code == 201
    assert school.attendance() == [(1, "PRESENT", None)]
    # Une saisie humaine reste protégée des doublons.
    assert client.post(url, json=body, headers=_headers(school)).status_code == 409


@postgres_only
def test_confirmed_absence_is_no_longer_automatic():
    school = School()
    school.scan(0, at(8, 5))
    mark_absences(NOW)
    with SessionLocal() as db:
        row_id = db.query(Attendance.id).filter(Attendance.tenant_id == school.id).scalar()
    response = client.patch(f"/api/v1/attendance/{row_id}/", json={"status": "ABSENT", "reason": AUTO_ABSENCE_REASON},
                            headers=_headers(school))
    assert response.status_code == 200, response.text
    assert school.attendance() == [(1, "ABSENT", None)]


@postgres_only
def test_offline_scan_received_later_replaces_the_absence():
    """Borne hors connexion : le badge fait pendant le cours arrive après l'inscription de l'absence."""
    school = School(students=1, start=time(0), end=time(23, 59, 59))
    today, now = datetime.now(timezone.utc).date(), datetime.now(timezone.utc).replace(tzinfo=None)
    token = client.post("/api/v1/kiosk/devices/", json={"label": "Borne 2", "room_id": str(school.room)},
                        headers=_headers(school)).json()["token"]

    def prepare(db):
        db.query(ScheduleSlot).filter(ScheduleSlot.id == school.slot).update({"day_of_week": today.isoweekday()})
        db.query(Tenant).filter(Tenant.id == school.id).update(
            {"settings": {"autoAbsenceFromBadge": True, "lateThresholdMinutes": 1440}})
        db.query(Student).filter(Student.id == school.students[0]).update({"card_uid": f"C-{school.students[0].hex}"})
        db.add(Attendance(tenant_id=school.id, student_id=school.students[0], date=today, status="ABSENT",
                          reason=AUTO_ABSENCE_REASON, subject_id=school.subject, classroom_id=school.klass,
                          created_at=now + timedelta(minutes=1)))
    school.run(prepare)
    body = client.post("/api/v1/kiosk/scan/", json={"qr_payload": f"C-{school.students[0].hex}"},
                       headers={"X-Kiosk-Token": token}).json()
    assert body["attendance_status"] == "PRESENT", body
    assert [r[1] for r in school.attendance()] == ["PRESENT"]


def test_the_job_is_scheduled():
    assert set(asyncio.run(mark_badge_absences_job({}))) == {"schools", "marked", "failed"}
    assert any(job.coroutine is mark_badge_absences_job for job in WorkerSettings.cron_jobs)
