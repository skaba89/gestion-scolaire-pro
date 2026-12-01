"""CSV-EXPORTS-01 : aucun texte saisi ne devient une formule dans les exports CSV de l'API, quel que soit
le séparateur du tableur (« ; » en français, « , » en anglais)."""
import csv
import io
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.student import Student  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from test_payment_receipt import _build_payment  # noqa: E402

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


def _get(url, headers, **params):
    resp = client.get(url, headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.text


def _formulas(text):
    """Cellules contenant la charge et qu'un tableur lirait comme une formule, pour chaque séparateur."""
    found = []
    for delimiter in ",;\t":
        for row in csv.reader(io.StringIO(text.lstrip("﻿"), newline=""), delimiter=delimiter):
            found += [c for c in row if "HYPERLINK" in c and c.lstrip(' "\r\n\t').startswith(("=", "+", "-", "@"))]
    return found


def _school_with_student_named(name):
    ctx = _build_payment()
    with SessionLocal() as db:
        student = db.query(Student).filter(Student.tenant_id == uuid.UUID(str(ctx["tenant_id"]))).one()
        student.first_name = name
        student.last_name = name
        db.commit()
    return str(ctx["tenant_id"])


@postgres
@pytest.mark.parametrize("payload", PAYLOADS)
def test_payments_export(payload):
    tenant_id = _school_with_student_named(payload)
    body = _get("/api/v1/payments/export/", _as("TENANT_ADMIN", tenant_id))
    assert "HYPERLINK" in body
    assert _formulas(body) == []


@postgres
@pytest.mark.parametrize("payload", PAYLOADS)
def test_official_report_student_list(payload):
    tenant_id = _school_with_student_named(payload)
    body = _get("/api/v1/analytics/ministry-export/csv/", _as("TENANT_ADMIN", tenant_id))
    assert "HYPERLINK" in body
    assert _formulas(body) == []


@postgres
@pytest.mark.parametrize("payload", PAYLOADS)
def test_official_report_header_and_parameter(payload):
    tenant_id = _school_with_student_named("Awa")
    with SessionLocal() as db:
        db.get(Tenant, uuid.UUID(tenant_id)).name = payload
        db.commit()
    body = _get("/api/v1/analytics/ministry-export/csv/", _as("TENANT_ADMIN", tenant_id), academic_year=payload)
    assert body.count("HYPERLINK") >= 2
    assert _formulas(body) == []


@pytest.mark.parametrize("payload", PAYLOADS)
def test_institutional_overview(payload):
    tenant_id = str(uuid.uuid4())
    region = f"{payload}{tenant_id[:8]}"
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École", slug=f"csvx-{tenant_id[:8]}", type="primary", country="GN",
                      region=region, is_active=True, settings={}))
        db.commit()
    body = _get("/api/v1/ministry/overview/export/", _as("REGIONAL_DIRECTOR", tenant_id))
    assert "HYPERLINK" in body
    assert _formulas(body) == []


@postgres
def test_ordinary_values_and_amounts_are_unchanged():
    tenant_id = _school_with_student_named("Aïssatou Bah-Diallo")
    body = _get("/api/v1/payments/export/", _as("TENANT_ADMIN", tenant_id))
    rows = list(csv.DictReader(io.StringIO(body.lstrip("﻿"), newline="")))
    assert rows[0]["eleve"] == "Aïssatou Bah-Diallo Aïssatou Bah-Diallo"
    assert float(rows[0]["montant"]) == 250000
