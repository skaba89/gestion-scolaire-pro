"""Pagination des listes de factures et de paiements (QA FINAL99 V2, V2-017).

Les listes étaient triées sur une seule colonne (created_at / payment_date). À
égalité, PostgreSQL ne garantit aucun ordre d'une page à l'autre : sur la
démonstration (680 factures, 4 horodatages distincts), 100 factures n'étaient
jamais servies et 100 l'étaient deux fois. Un critère de départage unique (id)
rend chaque page déterministe.
"""
import uuid
from datetime import date, datetime, timezone

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="ordre des égalités propre à PostgreSQL (job CI PostgreSQL).",
)

N, PAGE = 240, 7
SAME_INSTANT = datetime(2026, 9, 1, 8, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(scope="module")
def tenant_id():
    tid, sid = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École Pagination", slug=f"page-{tid[:8]}",
                      type="primary", country="GN", is_active=True, settings={}))
        db.commit()
        db.add(Student(id=sid, tenant_id=tid, registration_number=f"REG-{uuid.uuid4().hex[:8]}",
                       first_name="Aïssatou", last_name="Bah", date_of_birth=date(2012, 1, 1),
                       gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
        db.commit()
        for k in range(N):
            iid = str(uuid.uuid4())
            db.add(Invoice(id=iid, tenant_id=tid, student_id=sid, invoice_number=f"FAC-P-{k:04d}-{uuid.uuid4().hex[:4]}",
                           issue_date=date(2026, 9, 1), due_date=date(2026, 10, 1), subtotal=1000,
                           total_amount=1000, paid_amount=0, currency="GNF", status=InvoiceStatus.PENDING,
                           created_at=SAME_INSTANT))
            db.add(Payment(id=str(uuid.uuid4()), tenant_id=tid, student_id=sid, invoice_id=iid, amount=10,
                           payment_method=PaymentMethod.CASH, reference=f"P-{uuid.uuid4().hex[:10]}",
                           status=PaymentStatus.COMPLETED, payment_date=SAME_INSTANT))
        db.commit()
    return tid


def _headers(tid):
    user = {"id": str(uuid.uuid4()), "roles": ["ACCOUNTANT"], "tenant_id": tid, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tid, "roles": ["ACCOUNTANT"]})
    return {"Authorization": f"Bearer {token}"}


def _walk(url, tid):
    headers, ids, page = _headers(tid), [], 1
    while True:
        r = client.get(url, params={"page": page, "page_size": PAGE}, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        items = body["items"] if isinstance(body, dict) else body
        ids += [i["id"] for i in items]
        if len(items) < PAGE:
            return ids
        page += 1


@pytest.mark.parametrize("url", ["/api/v1/payments/invoices/", "/api/v1/invoices/", "/api/v1/payments/payments/"])
def test_every_row_is_served_exactly_once_across_pages(url, tenant_id):
    ids = _walk(url, tenant_id)
    assert len(ids) == N
    assert len(set(ids)) == N, f"{N - len(set(ids))} ligne(s) servie(s) en double, autant jamais servies"
