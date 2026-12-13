"""CSV-BOM-01 : un fichier CSV produit par l'API porte une seule marque UTF-8 (BOM).

Avec deux marques, la seconde reste collée au premier en-tête (« \\ufeffprenom ») : le modèle
d'import téléchargé puis renvoyé tel quel perdait sa colonne obligatoire « prenom »."""
import codecs
import uuid

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.services.student_import import parse_csv_bytes  # noqa: E402
from test_payment_receipt import _build_payment  # noqa: E402

postgres = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="SQL brut PostgreSQL")


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _admin(tenant_id):
    user = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": user["roles"]})
    return {"Authorization": f"Bearer {token}"}


def _download(url, headers):
    resp = client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.content


def _assert_single_bom(content):
    assert content.startswith(codecs.BOM_UTF8)
    assert content.count(codecs.BOM_UTF8) == 1


@postgres
@pytest.mark.parametrize("kind", ["students", "parents", "teachers"])
def test_import_template_can_be_sent_back_unchanged(kind):
    auth = _admin(str(_build_payment()["tenant_id"]))
    content = _download(f"/api/v1/import/{kind}/template/", auth)
    resp = client.post(f"/api/v1/import/{kind}/preview/", headers=auth,
                       files={"file": ("modele.csv", content, "text/csv")})
    assert resp.status_code == 200, resp.text
    assert resp.json()["required_missing"] == []
    assert resp.json()["mapping"]["first_name"] == "prenom"
    _assert_single_bom(content)


@postgres
def test_payments_export_first_header_is_readable():
    content = _download("/api/v1/payments/export/", _admin(str(_build_payment()["tenant_id"])))
    headers, rows = parse_csv_bytes(content)
    assert headers[0] == "reference"
    assert len(rows) == 1
    _assert_single_bom(content)


@postgres
def test_ministry_export_has_a_single_bom():
    _assert_single_bom(_download("/api/v1/analytics/ministry-export/csv/", _admin(str(_build_payment()["tenant_id"]))))
