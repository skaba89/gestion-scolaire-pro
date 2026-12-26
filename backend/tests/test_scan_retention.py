"""P15-L7 : pointages et identités de visiteurs effacés après la durée de conservation."""
import asyncio
import uuid
from datetime import date, datetime, timedelta

from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.models import StudentCheckIn  # noqa: E402
from app.models.id_badge import IdBadge  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.services.scan_retention import ERASED_NAME, purge_old_scans  # noqa: E402
from app.workers.tasks import WorkerSettings, purge_old_scans_job  # noqa: E402


def _school(is_active: bool = True) -> dict:
    ids = {k: uuid.uuid4() for k in ("tenant", "student", "old", "recent", "v_old", "v_recent")}
    now = datetime.now()
    with SessionLocal() as db:
        db.add(Tenant(id=ids["tenant"], name="École", slug=f"ret-{ids['tenant'].hex[:8]}", type="primary",
                      country="GN", is_active=is_active, settings={}))
        db.flush()
        db.add(Student(id=ids["student"], tenant_id=ids["tenant"], registration_number=f"M-{ids['student'].hex[:8]}",
                       first_name="Awa", last_name="Fictive", date_of_birth=date(2014, 1, 1), gender=Gender.FEMALE,
                       status=StudentStatus.ACTIVE))
        db.flush()
        for key, age in (("old", 370), ("recent", 360)):
            db.add(StudentCheckIn(id=ids[key], tenant_id=ids["tenant"], student_id=ids["student"], direction="IN",
                                  source="KIOSK", checked_at=now - timedelta(days=age)))
        for key, age in (("v_old", 370), ("v_recent", 360)):
            day = (now - timedelta(days=age)).date()
            db.add(IdBadge(id=ids[key], tenant_id=ids["tenant"], holder_type="VISITOR", visitor_name="Visiteur Fictif",
                           visitor_company="Société fictive", visitor_host="Accueil", card_uid=f"VIS-{ids[key].hex}",
                           status="EXPIRED", expires_on=day))
        db.commit()
    return ids


def _check(ids: dict) -> None:
    with SessionLocal() as db:
        assert db.get(StudentCheckIn, ids["old"]) is None
        assert db.get(StudentCheckIn, ids["recent"]) is not None
        erased, kept = db.get(IdBadge, ids["v_old"]), db.get(IdBadge, ids["v_recent"])
        assert (erased.visitor_name, erased.visitor_company, erased.visitor_host) == (ERASED_NAME, None, None)
        assert kept.visitor_name == "Visiteur Fictif"


def test_purge_covers_every_school_and_is_repeatable():
    schools = [_school(), _school(is_active=False)]
    result = purge_old_scans(365)
    assert result["scans_deleted"] >= 2 and result["visitors_erased"] >= 2
    for ids in schools:
        _check(ids)
    again = purge_old_scans(365)
    assert (again["scans_deleted"], again["visitors_erased"]) == (0, 0)


def test_a_wrong_setting_never_erases_the_last_month():
    ids = _school()
    recent = uuid.uuid4()
    with SessionLocal() as db:
        db.add(StudentCheckIn(id=recent, tenant_id=ids["tenant"], student_id=ids["student"], direction="IN",
                              source="KIOSK", checked_at=datetime.now() - timedelta(days=20)))
        db.commit()
    assert purge_old_scans(0)["retention_days"] == 30
    with SessionLocal() as db:
        assert db.get(StudentCheckIn, recent) is not None


def test_the_job_runs_every_night():
    ids = _school()
    assert asyncio.run(purge_old_scans_job({}))["retention_days"] == 365
    _check(ids)
    assert any(job.coroutine is purge_old_scans_job for job in WorkerSettings.cron_jobs)
