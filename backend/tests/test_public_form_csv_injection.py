"""PAGES-CSV-01 : un visiteur ne peut pas placer de formule dans l'export CSV des messages.

Le fichier est séparé par des virgules, mais un tableur français le découpe au point-virgule : une
formule placée après « ; » ou un saut de ligne compte autant qu'en début de cellule.
"""
import csv
import io
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.public_form_submission import PublicFormSubmission  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

TRIGGERS = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _export(**fields) -> str:
    tenant_id = str(uuid.uuid4())
    values = {"name": "Awa", "email": "awa@example.com", "message": "Bonjour", **fields}
    with SessionLocal() as db:
        db.add(Tenant(
            id=tenant_id, name="École CSV", slug=f"csv-{tenant_id[:8]}",
            type="primary", country="GN", is_active=True, settings={},
        ))
        db.commit()
        db.add(PublicFormSubmission(id=str(uuid.uuid4()), tenant_id=tenant_id, **values))
        db.commit()
    app.dependency_overrides[get_current_user] = lambda: {
        "id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id,
    }
    resp = client.get(
        "/api/v1/public-pages/submissions/export/", headers={"Authorization": "Bearer mock-token"},
    )
    assert resp.status_code == 200, resp.text
    return resp.text


def _cells(text: str, delimiter: str) -> list[str]:
    return [c for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) for c in row]


@pytest.mark.parametrize("field", ["name", "subject", "message", "phone", "email"])
@pytest.mark.parametrize("trigger", TRIGGERS)
def test_formula_at_start_of_any_field_is_neutralised(field, trigger):
    text = _export(**{field: f"{trigger}1+2@example.com"})
    assert not [c for c in _cells(text, ",") if c.startswith(TRIGGERS)]


@pytest.mark.parametrize("message", [
    "Bonjour;=HYPERLINK(A1)",
    "Bonjour\n=HYPERLINK(A1)",
    "Bonjour\r\n=HYPERLINK(A1)",
    "Bonjour\r=HYPERLINK(A1)",
    "Bonjour\t=HYPERLINK(A1)",
    'Bonjour;"=HYPERLINK(A1)"',
    "Bonjour; =HYPERLINK(A1)",
    "  =HYPERLINK(A1)",
])
def test_formula_after_a_separator_is_neutralised(message):
    text = _export(message=message)
    for delimiter in (",", ";", "\t"):
        cells = _cells(text, delimiter)
        assert not [c for c in cells if c.lstrip(' "\r\n\t').startswith(TRIGGERS)], (delimiter, cells)


def test_ordinary_values_are_unchanged():
    message = "Bonjour, l'école ouvre-t-elle à 8 h ? Écrire à a@b.gn ; merci."
    rows = list(csv.reader(io.StringIO(_export(name="Aïssatou Bah-Diallo", message=message), newline="")))
    assert rows[0] == ["date", "nom", "email", "telephone", "sujet", "message", "lu"]
    assert rows[1][1:] == ["Aïssatou Bah-Diallo", "awa@example.com", "", "", message, "non"]
