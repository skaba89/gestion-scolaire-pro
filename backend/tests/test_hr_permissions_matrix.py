"""Droits RH par donnée (LOT-03, HR-PERMS-01, HR-AUDIT-01, HR-RBAC-SYNC-01).

Matrice validée le 2026-11-30, docs/PERMISSIONS_MATRIX.md.
"""
import re
import uuid
from datetime import date
from pathlib import Path

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import ROLE_PERMISSIONS, get_current_user, user_has_permission  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Employee  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

API = "/api/v1/hr"
HEADERS = {"Authorization": "Bearer mock-token"}
TODAY = str(date.today())
IBAN = "GN00SECRETIBAN"
PROTECTED = {"bank_name": "Banque", "bank_iban": IBAN, "bank_bic": "BICX", "social_security_number": "SS-123"}

# (lecture, écriture) par rôle
MATRIX = {
    "TENANT_ADMIN": {"directory": "rw", "leave": "rw", "contracts": "rw", "payroll": "rw"},
    "DIRECTOR": {"directory": "rw", "leave": "rw", "contracts": "rw", "payroll": "r"},
    "ACCOUNTANT": {"directory": "r", "leave": "r", "contracts": "r", "payroll": "rw"},
    "SECRETARY": {"directory": "rw", "leave": "rw", "contracts": "", "payroll": ""},
    "STAFF": {"directory": "r", "leave": "", "contracts": "", "payroll": ""},
    "TEACHER": {}, "DEPARTMENT_HEAD": {}, "STUDENT": {}, "PARENT": {}, "ALUMNI": {},
}
PATHS = {"directory": "employees", "leave": "leave-requests", "contracts": "contracts", "payroll": "payslips"}
CASES = [(role, data, rights.get(data, "")) for role, rights in MATRIX.items() for data in PATHS]


@pytest.fixture
def school():
    tid, eid = uuid.uuid4(), uuid.uuid4()
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="RH", slug=f"hr-mx-{tid}", type="secondary", country="GN", is_active=True,
                      settings={}))
        db.flush()
        db.add(Employee(id=eid, tenant_id=tid, employee_number=f"E-{eid}", first_name="Fatou", last_name="Diallo",
                        hire_date=date(2025, 9, 1), is_active=True, **PROTECTED))
        db.commit()
    yield {"tid": str(tid), "eid": str(eid)}
    app.dependency_overrides.pop(get_current_user, None)


def _as(school, *roles, tenant=None):
    user = {"id": str(uuid.uuid4()), "roles": list(roles), "tenant_id": tenant or school["tid"]}
    app.dependency_overrides[get_current_user] = lambda: user
    return user


def _payload(school, data):
    n = uuid.uuid4().hex[:8]
    return {
        "directory": {"employee_number": n, "first_name": "A", "last_name": "B", "hire_date": TODAY},
        "leave": {"leave_type": "ANNUAL", "start_date": TODAY, "end_date": TODAY, "total_days": 1,
                  "employee_id": school["eid"]},
        "contracts": {"contract_number": n, "contract_type": "CDI", "start_date": TODAY, "job_title": "Prof",
                      "gross_monthly_salary": 1.0, "employee_id": school["eid"]},
        "payroll": {"period_month": 1, "period_year": 2026, "gross_salary": 1.0, "net_salary": 1.0,
                    "pay_date": TODAY, "employee_id": school["eid"]},
    }[data]


def _employee(school):
    with SessionLocal() as db:
        return db.query(Employee).filter(Employee.id == school["eid"]).one()


def _audits(user):
    with SessionLocal() as db:
        return db.query(AuditLog).filter(AuditLog.user_id == user["id"]).order_by(AuditLog.created_at).all()


class TestMatrix:
    @pytest.mark.parametrize("role,data,rights", CASES)
    def test_read(self, school, role, data, rights):
        _as(school, role)
        resp = client.get(f"{API}/{PATHS[data]}/", headers=HEADERS)
        assert resp.status_code == (200 if "r" in rights else 403), resp.text

    @pytest.mark.parametrize("role,data,rights", CASES)
    def test_create(self, school, role, data, rights):
        _as(school, role)
        resp = client.post(f"{API}/{PATHS[data]}/", json=_payload(school, data), headers=HEADERS)
        assert resp.status_code == (200 if "w" in rights else 403), resp.text

    @pytest.mark.parametrize("role,data,rights", CASES)
    @pytest.mark.parametrize("verb", ["put", "delete"])
    def test_update_and_delete(self, school, role, data, rights, verb):
        _as(school, role)
        kwargs = {"json": {}} if verb == "put" else {}
        resp = getattr(client, verb)(f"{API}/{PATHS[data]}/{uuid.uuid4()}/", headers=HEADERS, **kwargs)
        allowed = "w" in rights or (role == "ACCOUNTANT" and data == "directory" and verb == "put")
        assert resp.status_code == (404 if allowed else 403), resp.text

    @pytest.mark.parametrize("path", PATHS.values())
    def test_anonymous_is_refused(self, path):
        assert client.get(f"{API}/{path}/").status_code == 401

    def test_other_school_is_invisible(self, school):
        other = uuid.uuid4()
        with SessionLocal() as db:
            db.add(Tenant(id=other, name="Autre", slug=f"hr-mx-{other}", type="secondary", country="GN",
                          is_active=True, settings={}))
            db.commit()
        _as(school, "TENANT_ADMIN", tenant=str(other))
        assert client.get(f"{API}/employees/{school['eid']}/", headers=HEADERS).status_code == 404
        assert client.put(f"{API}/employees/{school['eid']}/", json={"bank_iban": "X"}, headers=HEADERS).status_code == 404
        assert client.get(f"{API}/employees/", headers=HEADERS).json() == []

    @pytest.mark.parametrize("role", ["ACCOUNTANT", "SECRETARY", "STAFF", "DIRECTOR", "TENANT_ADMIN"])
    def test_alumni_and_careers_access_is_unchanged(self, role):
        """hr:read/write ouvrent toujours ces écrans, et plus rien d'autre."""
        assert user_has_permission({"roles": [role]}, "hr:read")
        assert user_has_permission({"roles": [role]}, "hr:write")


class TestProtectedFields:
    @pytest.mark.parametrize("role,visible", [("TENANT_ADMIN", True), ("DIRECTOR", True), ("ACCOUNTANT", True),
                                              ("SECRETARY", False), ("STAFF", False)])
    def test_bank_and_social_security_visibility(self, school, role, visible):
        _as(school, role)
        one = client.get(f"{API}/employees/{school['eid']}/", headers=HEADERS)
        many = client.get(f"{API}/employees/", headers=HEADERS)
        for body in (one.json(), many.json()[0]):
            assert {k: body[k] for k in PROTECTED} == (PROTECTED if visible else dict.fromkeys(PROTECTED))
        assert (IBAN in one.text + many.text) is visible

    def test_secretary_saving_the_whole_record_erases_nothing(self, school):
        """L'écran renvoie la fiche reçue, valeurs masquées comprises (null)."""
        _as(school, "SECRETARY")
        body = client.get(f"{API}/employees/{school['eid']}/", headers=HEADERS).json()
        resp = client.put(f"{API}/employees/{school['eid']}/", json={**body, "first_name": "Aïcha"}, headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["first_name"] == "Aïcha" and resp.json()["bank_iban"] is None
        saved = _employee(school)
        assert saved.first_name == "Aïcha"
        assert {k: getattr(saved, k) for k in PROTECTED} == PROTECTED

    @pytest.mark.parametrize("value", ["FR76", IBAN])
    def test_secretary_cannot_write_nor_guess_the_iban(self, school, value):
        """Même réponse pour la bonne et une mauvaise valeur : rien n'est révélé."""
        _as(school, "SECRETARY")
        resp = client.put(f"{API}/employees/{school['eid']}/", json={"first_name": "X", "bank_iban": value},
                          headers=HEADERS)
        assert resp.status_code == 403
        assert _employee(school).first_name == "Fatou" and _employee(school).bank_iban == IBAN

    @pytest.mark.parametrize("role,code", [("SECRETARY", 403), ("DIRECTOR", 403), ("TENANT_ADMIN", 200)])
    def test_create_with_bank_details(self, school, role, code):
        _as(school, role)
        resp = client.post(f"{API}/employees/", json={**_payload(school, "directory"), "bank_iban": "X"}, headers=HEADERS)
        assert resp.status_code == code

    @pytest.mark.parametrize("value,code", [(IBAN, 200), ("FR76", 403), (None, 403)])
    def test_director_reads_but_cannot_change_the_iban(self, school, value, code):
        _as(school, "DIRECTOR")
        resp = client.put(f"{API}/employees/{school['eid']}/", json={"job_title": "Prof", "bank_iban": value},
                          headers=HEADERS)
        assert resp.status_code == code
        assert _employee(school).bank_iban == IBAN

    def test_accountant_changes_the_bank_only(self, school):
        _as(school, "ACCOUNTANT")
        url = f"{API}/employees/{school['eid']}/"
        body = client.get(url, headers=HEADERS).json()
        assert client.put(url, json={**body, "bank_iban": "NEW"}, headers=HEADERS).status_code == 200
        assert client.put(url, json={"bank_iban": "X", "first_name": "Autre"}, headers=HEADERS).status_code == 403
        saved = _employee(school)
        assert (saved.bank_iban, saved.first_name) == ("NEW", "Fatou")

    def test_combined_roles_add_up(self, school):
        _as(school, "SECRETARY", "ACCOUNTANT")
        resp = client.put(f"{API}/employees/{school['eid']}/", json={"first_name": "Z", "bank_iban": "N"}, headers=HEADERS)
        assert resp.status_code == 200 and resp.json()["bank_iban"] == "N"


class TestAudit:
    @pytest.mark.parametrize("data,resource,update", [
        ("directory", "EMPLOYEE", {"job_title": "Prof"}), ("contracts", "CONTRACT", {"notes": "n"}),
        ("leave", "LEAVE_REQUEST", {"status": "APPROVED"}), ("payroll", "PAYSLIP", {"pdf_url": "u"}),
    ])
    def test_each_write_is_recorded(self, school, data, resource, update):
        user = _as(school, "TENANT_ADMIN")
        created = client.post(f"{API}/{PATHS[data]}/", json=_payload(school, data), headers=HEADERS).json()
        url = f"{API}/{PATHS[data]}/{created['id']}/"
        assert client.put(url, json=update, headers=HEADERS).status_code == 200
        client.delete(url, headers=HEADERS)
        rows = [r for r in _audits(user) if r.resource_type == resource]
        assert {"CREATE_" + resource, "UPDATE_" + resource} <= {r.action for r in rows}
        assert all(r.resource_id == created["id"] and str(r.tenant_id) == school["tid"] for r in rows)

    def test_delete_is_recorded(self, school):
        user = _as(school, "TENANT_ADMIN")
        assert client.delete(f"{API}/employees/{school['eid']}/", headers=HEADERS).status_code == 200
        assert [r.action for r in _audits(user)] == ["DELETE_EMPLOYEE"]

    def test_field_names_are_kept_but_never_values(self, school):
        user = _as(school, "TENANT_ADMIN")
        client.put(f"{API}/employees/{school['eid']}/", json={"bank_iban": "GN99NEWSECRET"}, headers=HEADERS)
        row = _audits(user)[-1]
        assert "bank_iban" in str(row.details)
        assert "NEWSECRET" not in str(row.details) and IBAN not in str(row.details)

    def test_refused_or_empty_update_writes_nothing(self, school):
        user = _as(school, "SECRETARY")
        url = f"{API}/employees/{school['eid']}/"
        client.put(url, json={"bank_iban": "X"}, headers=HEADERS)
        client.put(url, json={"first_name": "Fatou"}, headers=HEADERS)
        assert _audits(user) == []


def test_frontend_mirrors_the_backend():
    """Les deux sources RBAC ne peuvent plus diverger sur la RH (HR-RBAC-SYNC-01)."""
    source = Path(__file__).resolve().parents[2] / "src" / "lib" / "permissions.ts"
    if not source.exists():
        pytest.skip("frontend absent de cet environnement")
    text = source.read_text(encoding="utf-8").split("export const ROLE_PERMISSIONS", 1)[1]
    for role in MATRIX:
        block = re.search(rf"\n  {role}: \[(.*?)\n  \],", text, re.S).group(1)
        front = set(re.findall(r'"(hr_\w+:\w+)"', block))
        assert front == {p for p in ROLE_PERMISSIONS[role] if p.startswith("hr_")}, role
