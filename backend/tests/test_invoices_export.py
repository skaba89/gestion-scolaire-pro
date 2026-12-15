"""GET /api/v1/payments/invoices/export/ (F03 — industrialisation des exports).

Avant ce changement, seule la liste des PAIEMENTS était exportable en CSV
(`/payments/export/` — voir test_csv_exports_formulas.py). Aucun export
n'existait pour la liste des FACTURES, en particulier les impayés
(`status=OVERDUE`), alors que `GET /payments/invoices/` exposait déjà ce
même filtre pour l'écran. Ces tests couvrent : neutralisation des formules
(CSV-EXPORTS-01, même règle que les autres exports), filtrage par statut,
isolation entre tenants, et un volume réaliste (quelques centaines de
lignes, pas deux)."""
import csv
import io
import uuid
from datetime import date, timedelta

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="SQL brut PostgreSQL")
PAYLOADS = ["=HYPERLINK(1)", "+HYPERLINK(1)", "-HYPERLINK(1)", "@HYPERLINK(1)", " =HYPERLINK(1)", "\t=HYPERLINK(1)",
            "Awa;=HYPERLINK(1)", "Awa,=HYPERLINK(1)", "Awa\n=HYPERLINK(1)", 'Awa;"=HYPERLINK(1)"']


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _as(role, tenant_id):
    user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": tenant_id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def _formulas(text):
    found = []
    for delimiter in ",;\t":
        for row in csv.reader(io.StringIO(text.lstrip("﻿"), newline=""), delimiter=delimiter):
            found += [c for c in row if "HYPERLINK" in c and c.lstrip(' "\r\n\t').startswith(("=", "+", "-", "@"))]
    return found


def _build_school(*, tenant_name: str = "École Export Test", n_invoices: int = 1,
                   student_name: str = "Ibrahima", statuses=None):
    tenant_id = str(uuid.uuid4())
    statuses = statuses or [InvoiceStatus.OVERDUE] * n_invoices
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name=tenant_name, slug=f"invx-{tenant_id[:8]}",
                      type="primary", country="GN", is_active=True, settings={}))
        db.commit()
        invoice_ids = []
        for i in range(n_invoices):
            student_id = str(uuid.uuid4())
            db.add(Student(
                id=student_id, tenant_id=tenant_id,
                registration_number=f"REG-{student_id[:8]}",
                first_name=student_name, last_name=student_name,
                date_of_birth=date(2010, 3, 15), gender=Gender.MALE,
                status=StudentStatus.ACTIVE,
            ))
            db.commit()
            invoice_id = str(uuid.uuid4())
            invoice_ids.append(invoice_id)
            st = statuses[i % len(statuses)]
            db.add(Invoice(
                id=invoice_id, tenant_id=tenant_id, student_id=student_id,
                invoice_number=f"INV-{i:04d}-{invoice_id[:6]}",
                issue_date=date(2026, 9, 1), due_date=date(2026, 9, 1) - timedelta(days=i % 30),
                subtotal=100000, tax_amount=0, discount_amount=0, total_amount=100000,
                paid_amount=0 if st == InvoiceStatus.OVERDUE else 100000,
                currency="GNF", status=st,
            ))
        db.commit()
    return {"tenant_id": tenant_id, "invoice_ids": invoice_ids}


def _get(url, headers, **params):
    resp = client.get(url, headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.text


@postgres
@pytest.mark.parametrize("payload", PAYLOADS)
def test_invoices_export_neutralizes_formulas(payload):
    ctx = _build_school(student_name=payload)
    body = _get("/api/v1/payments/invoices/export/", _as("TENANT_ADMIN", ctx["tenant_id"]))
    assert "HYPERLINK" in body
    assert _formulas(body) == []


@postgres
def test_invoices_export_is_well_formed_csv_with_bom():
    ctx = _build_school(n_invoices=3, statuses=[InvoiceStatus.OVERDUE, InvoiceStatus.PAID, InvoiceStatus.PARTIAL])
    resp = client.get("/api/v1/payments/invoices/export/", headers=_as("TENANT_ADMIN", ctx["tenant_id"]))
    assert resp.status_code == 200
    assert resp.content.startswith("﻿".encode("utf-8"))
    rows = list(csv.DictReader(io.StringIO(resp.text.lstrip("﻿"), newline="")))
    assert len(rows) == 3
    assert {"facture", "date_emission", "echeance", "eleve", "matricule",
            "montant_total", "montant_paye", "solde_du", "devise", "statut"} <= set(rows[0].keys())


@postgres
def test_invoices_export_status_filter_returns_only_overdue():
    ctx = _build_school(n_invoices=12, statuses=[InvoiceStatus.OVERDUE, InvoiceStatus.PAID])
    body = _get("/api/v1/payments/invoices/export/", _as("TENANT_ADMIN", ctx["tenant_id"]), status="OVERDUE")
    rows = list(csv.DictReader(io.StringIO(body.lstrip("﻿"), newline="")))
    assert len(rows) == 6
    assert all(r["statut"] == "OVERDUE" for r in rows)
    assert all(float(r["solde_du"]) == float(r["montant_total"]) for r in rows)


@postgres
def test_invoices_export_realistic_volume():
    """Quelques centaines de lignes, pas deux — sans erreur ni timeout."""
    ctx = _build_school(n_invoices=300, statuses=[InvoiceStatus.OVERDUE, InvoiceStatus.PAID, InvoiceStatus.PARTIAL])
    resp = client.get("/api/v1/payments/invoices/export/", headers=_as("TENANT_ADMIN", ctx["tenant_id"]))
    assert resp.status_code == 200
    rows = list(csv.DictReader(io.StringIO(resp.text.lstrip("﻿"), newline="")))
    assert len(rows) == 300


@postgres
def test_invoices_export_does_not_leak_other_tenants():
    ctx_a = _build_school(tenant_name="École A", n_invoices=2)
    ctx_b = _build_school(tenant_name="École B", n_invoices=2)
    body = _get("/api/v1/payments/invoices/export/", _as("TENANT_ADMIN", ctx_a["tenant_id"]))
    rows = list(csv.DictReader(io.StringIO(body.lstrip("﻿"), newline="")))
    assert len(rows) == 2
    # Aucune facture de l'école B par son numéro.
    with SessionLocal() as db:
        other_numbers = {inv.invoice_number for inv in db.query(Invoice).filter(
            Invoice.tenant_id == uuid.UUID(ctx_b["tenant_id"])
        ).all()}
    assert not ({r["facture"] for r in rows} & other_numbers)


def test_invoices_export_requires_payments_read_permission():
    ctx = _build_school(n_invoices=1)
    # STUDENT n'a pas payments:read.
    resp = client.get("/api/v1/payments/invoices/export/", headers=_as("STUDENT", ctx["tenant_id"]))
    assert resp.status_code == 403, resp.text
