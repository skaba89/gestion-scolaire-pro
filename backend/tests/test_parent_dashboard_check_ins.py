"""Un pointage au badge faisait planter le tableau de bord du parent (KeyError: check_in_type).

La requête lisait une colonne absente de student_check_ins, qui porte « direction ».
Même test de bout en bout du 2026-12-14 : périodes aux dates inversées acceptées.
"""
import uuid
from datetime import date, datetime, timezone

import pytest
from conftest import get_test_client
from pydantic import ValidationError

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.student_check_in import StudentCheckIn  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.schemas.academic import AcademicYearCreate, SemesterCreate, TermCreate, TermUpdate  # noqa: E402
from app.schemas.school_life import SchoolEventCreate, SchoolEventUpdate  # noqa: E402


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="requête = ANY(...) propre à PostgreSQL")
def test_parent_dashboard_opens_after_a_child_is_scanned():
    tenant, parent, student = (str(uuid.uuid4()) for _ in range(3))
    with SessionLocal() as db:
        db.add(Tenant(id=tenant, name="École badge", slug=f"badge-{tenant[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.flush()
        db.add(User(id=parent, tenant_id=tenant, email=f"{parent[:8]}@example.com", username=parent[:8],
                    first_name="P", last_name="T", is_active=True))
        db.add(Student(id=student, tenant_id=tenant, registration_number=f"B-{student[:8]}", first_name="E",
                       last_name="T", date_of_birth=date(2015, 1, 1), gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.flush()
        db.add(ParentStudent(tenant_id=tenant, parent_id=parent, student_id=student, is_primary=True))
        for hour, direction in ((8, "IN"), (16, "OUT")):
            db.add(StudentCheckIn(tenant_id=tenant, student_id=student, direction=direction, source="MANUAL",
                                  checked_at=datetime(2026, 12, 14, hour, tzinfo=timezone.utc)))
        db.commit()
    app.dependency_overrides[get_current_user] = lambda: {
        "id": parent, "tenant_id": tenant, "roles": ["PARENT"], "email": "p@example.com"}
    try:
        response = client.get("/api/v1/parents/dashboard/", headers={"Authorization": "Bearer mock-token"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200, response.text
    assert [scan["check_in_type"] for scan in response.json()["latestScans"]] == ["EXIT", "ENTRY"]


YEAR = str(uuid.uuid4())


@pytest.mark.parametrize("schema, extra", [
    (AcademicYearCreate, {"name": "A", "code": "A"}),
    (TermCreate, {"name": "T", "academic_year_id": YEAR}),
    (TermUpdate, {}),
    (SemesterCreate, {"name": "S", "academic_year_id": YEAR}),
    (SchoolEventCreate, {"title": "E"}),
    (SchoolEventUpdate, {}),
])
def test_period_must_not_end_before_it_starts(schema, extra):
    schema(start_date="2026-01-01", end_date="2026-01-02", **extra)
    with pytest.raises(ValidationError, match="date de fin"):
        schema(start_date="2026-01-02", end_date="2026-01-01", **extra)


def test_partial_update_and_mixed_timezones_are_accepted():
    TermUpdate(end_date="2026-01-01")
    SchoolEventCreate(title="E", start_date="2026-01-01T10:00:00Z", end_date="2026-01-01T12:00:00")
