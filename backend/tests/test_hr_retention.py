"""Conservation des contrats et bulletins finalisés (LOT-04, HR-RETENTION-01)."""
import uuid
from datetime import date

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Contract, Employee, Payslip  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

API = "/api/v1/hr"
HEADERS = {"Authorization": "Bearer mock-token"}
DOC = "https://x.test/a"
FINAL = ["true", "True", " TRUE ", "1", "yes", "oui", "final"]
DRAFT = ["false", "False", " FALSE ", "0", "no", "non", "", None]


@pytest.fixture
def school():
    tid, eid = uuid.uuid4(), uuid.uuid4()
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="RH", slug=f"hr-rt-{tid}", type="secondary", country="GN", is_active=True,
                      settings={}))
        db.flush()
        db.add(Employee(id=eid, tenant_id=tid, employee_number=f"E-{eid}", first_name="Fatou", last_name="Diallo",
                        hire_date=date(2025, 9, 1), is_active=True))
        db.commit()
    user = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": str(tid)}
    app.dependency_overrides[get_current_user] = lambda: user
    yield {"tid": tid, "eid": eid, "user": user}
    app.dependency_overrides.pop(get_current_user, None)


def _contract(school, **over):
    cid = uuid.uuid4()
    with SessionLocal() as db:
        db.add(Contract(**{"id": cid, "tenant_id": school["tid"], "employee_id": school["eid"],
                           "contract_number": f"C-{cid}", "contract_type": "CDI", "start_date": date(2025, 9, 1),
                           "job_title": "Prof", "gross_monthly_salary": 1.0, "is_current": True, **over}))
        db.commit()
    return cid


def _payslip(school, is_final, pdf_url=None):
    pid = uuid.uuid4()
    with SessionLocal() as db:
        db.add(Payslip(id=pid, tenant_id=school["tid"], employee_id=school["eid"], period_month=1, period_year=2026,
                       gross_salary=1.0, net_salary=1.0, pay_date=date(2026, 1, 31), pdf_url=pdf_url))
        db.flush()
        # Écrit ensuite : la valeur par défaut remplacerait un NULL à l'insertion.
        db.query(Payslip).filter(Payslip.id == pid).update({"is_final": is_final})
        db.commit()
    return pid


def _row(model, row_id):
    with SessionLocal() as db:
        return db.query(model).filter(model.id == row_id).first()


def _audits(school):
    with SessionLocal() as db:
        return [a.action for a in db.query(AuditLog).filter(AuditLog.user_id == school["user"]["id"])]


def _delete(path, row_id):
    return client.delete(f"{API}/{path}/{row_id}/", headers=HEADERS)


def _put(path, row_id, body):
    return client.put(f"{API}/{path}/{row_id}/", json=body, headers=HEADERS)


class TestContract:
    @pytest.mark.parametrize("over", [{}, {"is_current": False}, {"end_date": date(2025, 12, 31)}],
                             ids=["en-cours", "termine", "echu"])
    def test_is_never_deleted(self, school, over):
        cid = _contract(school, **over)
        resp = _delete("contracts", cid)
        assert resp.status_code == 409, resp.text
        assert _row(Contract, cid) is not None and _audits(school) == []

    def test_can_still_be_ended(self, school):
        cid = _contract(school)
        assert _put("contracts", cid, {"is_current": False}).status_code == 200
        assert _row(Contract, cid).is_current is False and _audits(school) == ["UPDATE_CONTRACT"]

    def test_employee_stays_protected_after_the_attempt(self, school):
        _delete("contracts", _contract(school))
        assert _delete("employees", school["eid"]).status_code == 409


class TestFinalPayslip:
    @pytest.mark.parametrize("value", FINAL)
    def test_is_never_deleted(self, school, value):
        pid = _payslip(school, value)
        assert _delete("payslips", pid).status_code == 409
        assert _row(Payslip, pid) is not None and _audits(school) == []

    @pytest.mark.parametrize("body", [{"is_final": "false"}, {"is_final": None}, {"pdf_url": "https://x.test/b"},
                                      {"pdf_url": None}, {"is_final": "false", "pdf_url": DOC}])
    def test_is_never_changed(self, school, body):
        """Sinon repasser le bulletin en brouillon suffirait pour le supprimer."""
        pid = _payslip(school, "true", DOC)
        assert _put("payslips", pid, body).status_code == 409
        row = _row(Payslip, pid)
        assert (row.is_final, row.pdf_url) == ("true", DOC) and _audits(school) == []

    @pytest.mark.parametrize("body", [{}, {"is_final": "true"}, {"pdf_url": DOC},
                                      {"period_month": 5, "gross_salary": 9}])
    def test_request_changing_nothing_is_accepted(self, school, body):
        """L'écran renvoie le formulaire entier, sans ces deux champs."""
        pid = _payslip(school, "true", DOC)
        assert _put("payslips", pid, body).status_code == 200

    @pytest.mark.parametrize("empty", [None, ""])
    def test_missing_document_can_be_attached(self, school, empty):
        pid = _payslip(school, "true", empty)
        assert _put("payslips", pid, {"pdf_url": DOC}).status_code == 200
        assert _row(Payslip, pid).pdf_url == DOC

    def test_attaching_the_document_does_not_unlock_it(self, school):
        pid = _payslip(school, "true")
        assert _put("payslips", pid, {"pdf_url": DOC, "is_final": "false"}).status_code == 409
        assert _row(Payslip, pid).is_final == "true"


class TestDraftPayslip:
    @pytest.mark.parametrize("value", DRAFT)
    def test_can_be_deleted(self, school, value):
        pid = _payslip(school, value)
        assert _delete("payslips", pid).status_code == 200
        assert _row(Payslip, pid) is None and _audits(school) == ["DELETE_PAYSLIP"]

    def test_can_be_finalised_then_is_locked(self, school):
        pid = _payslip(school, "false")
        assert _put("payslips", pid, {"is_final": "true"}).status_code == 200
        assert _delete("payslips", pid).status_code == 409


@pytest.mark.parametrize("path", ["contracts", "payslips"])
class TestIsolation:
    def test_unknown_row_is_404(self, school, path):
        assert _delete(path, uuid.uuid4()).status_code == 404

    def test_other_school_gets_404(self, school, path):
        row_id = _contract(school) if path == "contracts" else _payslip(school, "true")
        app.dependency_overrides[get_current_user] = lambda: {**school["user"], "tenant_id": str(uuid.uuid4())}
        assert _delete(path, row_id).status_code == 404
