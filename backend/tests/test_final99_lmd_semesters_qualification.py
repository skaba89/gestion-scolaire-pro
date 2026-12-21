"""FINAL99 P05 : parcours de qualification LMD, établissements fictifs.

Le test ne peuple pas la DEMO ; il exerce les routes réelles dans la base
jetable du banc pytest. L'identité seule est substituée, pas les permissions.
"""
from datetime import date
import uuid

from conftest import get_test_client

from app.core.database import SessionLocal
from app.core.security import create_access_token, get_current_user
from app.main import app
from app.models.academic_year import AcademicYear
from app.models.tenant import Tenant

client = get_test_client()
PATH = "/api/v1/semesters/"


def test_university_semesters_are_created_and_listed_without_cross_tenant_rows(monkeypatch):
    university_id, other_id, year_id, other_year_id = (str(uuid.uuid4()) for _ in range(4))
    with SessionLocal() as db:
        for tenant_id in (university_id, other_id):
            db.add(Tenant(id=tenant_id, name="Université fictive", slug=f"lmd-{tenant_id[:8]}",
                          type="university", country="GN", is_active=True, settings={}))
        db.flush()
        for tenant_id, academic_year_id in ((university_id, year_id), (other_id, other_year_id)):
            db.add(AcademicYear(id=academic_year_id, tenant_id=tenant_id, name="2026-2027", code="2026-2027",
                                start_date=date(2026, 9, 15), end_date=date(2027, 6, 30), is_current=True))
        db.commit()

    def as_admin(tenant_id):
        user = {"id": str(uuid.uuid4()), "tenant_id": tenant_id, "roles": ["TENANT_ADMIN"]}
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
        token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": user["roles"]})
        return {"Authorization": f"Bearer {token}"}

    def payload(academic_year_id, number, start, end):
        return {"academic_year_id": academic_year_id, "name": f"Semestre {number}", "number": number,
                "start_date": start, "end_date": end, "is_active": number == 1}

    headers = as_admin(university_id)
    response = client.get(PATH, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == []

    foreign_year = client.post(PATH, headers=headers, json=payload(other_year_id, 1, "2026-09-15", "2027-01-31"))
    assert foreign_year.status_code == 404, foreign_year.text
    inverted_dates = client.post(PATH, headers=headers, json=payload(year_id, 1, "2027-01-31", "2026-09-15"))
    assert inverted_dates.status_code == 422, inverted_dates.text

    ids = []
    for number, start, end in ((1, "2026-09-15", "2027-01-31"), (2, "2027-02-01", "2027-06-30")):
        response = client.post(PATH, headers=headers, json=payload(year_id, number, start, end))
        assert response.status_code == 201, response.text
        ids.append(response.json()["id"])

    other_headers = as_admin(other_id)
    response = client.post(PATH, headers=other_headers,
                           json=payload(other_year_id, 1, "2026-09-15", "2027-01-31"))
    assert response.status_code == 201, response.text
    other_semester_id = response.json()["id"]
    assert client.get(f"{PATH}{ids[0]}/", headers=other_headers).status_code == 404

    headers = as_admin(university_id)
    response = client.get(PATH, headers=headers)
    assert response.status_code == 200, response.text
    semesters = response.json()
    assert [row["id"] for row in semesters] == ids
    assert [row["number"] for row in semesters] == [1, 2]
    assert [row["is_active"] for row in semesters] == [True, False]
    assert all(row["academic_year_id"] == year_id and row["tenant_id"] == university_id for row in semesters)
    assert client.get(f"{PATH}{other_semester_id}/", headers=headers).status_code == 404
