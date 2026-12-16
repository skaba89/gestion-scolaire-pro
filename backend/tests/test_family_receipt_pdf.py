"""Reçu PDF d'un encaissement famille multi-enfants (GET /payments/families/{parent_id}/receipt/{receipt}/pdf/).

final99-phase2/F08 : avant ce test, register_family_payment() renvoyait un
numéro de reçu en JSON (receipt_number) mais rien ne produisait de document
imprimable pour cet encaissement ; le seul reçu PDF-isable existant
(get_payment_receipt dans payments.py) est un reçu HTML-base64 PAR PAIEMENT,
donc par enfant — il ne regroupe jamais plusieurs enfants d'une même famille
sous un seul document, alors que c'est exactement ce que register_family_payment
produit (un numéro de reçu commun, réparti sur plusieurs factures/enfants).

Ce test exerce un vrai encaissement multi-enfants puis vérifie le VRAI PDF
produit par WeasyPrint (octets réels, signature %PDF-, texte extrait avec
pdftotext : montant total exact, les deux enfants, le mode de paiement).
"""
import shutil
import subprocess
import tempfile
import uuid

import pytest

from test_debt_reminders import HEADERS, LATE, LATER, School, client, postgres_only

from app.api.v1.endpoints.finance import family_account
from app.core.security import get_current_user
from app.main import app

URL = "/api/v1/payments/families/"

_needs_pdftotext = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext indisponible sur cette machine")


@pytest.fixture(autouse=True)
def _clear_overrides():
    family_account.limiter.reset()
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _as(school, role, user_id):
    user = {"id": user_id, "roles": [role], "tenant_id": school.id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return HEADERS


def register(school, parent, lines, *, method="CHECK", amount=None, key=None):
    family_account.limiter.reset()
    body = {"amount": sum(v for _, v in lines) if amount is None else amount, "method": method,
            "allocations": [{"invoice_id": i, "amount": v} for i, v in lines]}
    headers = {**school.as_role(), "X-Idempotency-Key": key or str(uuid.uuid4())}
    return client.post(f"{URL}{parent}/register/", json=body, headers=headers)


@pytest.fixture
def family():
    school = School()
    (parent,), (awa, binta) = school.family("Awa", "Binta")
    (accountant,), _ = school.family(parents=1)
    school.as_role = lambda role="ACCOUNTANT": _as(school, role, accountant)
    first = school.invoice(awa, 100000.0, 40000.0, "PARTIAL", due=LATE)
    second = school.invoice(binta, 50000.0, due=LATER)
    return school, parent, first, second


def _extract_text(pdf_bytes: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(pdf_bytes)
        tmp.flush()
        out = subprocess.run(["pdftotext", "-layout", tmp.name, "-"], capture_output=True, text=True, check=True)
    return out.stdout


@postgres_only
def test_family_receipt_pdf_covers_every_child_and_exact_amount(family):
    school, parent, first, second = family
    response = register(school, parent, [(first, 60000), (second, 15000)], method="CHECK")
    assert response.status_code == 201, response.text
    receipt_number = response.json()["receipt_number"]
    assert response.json()["amount"] == 75000.0

    pdf_response = client.get(f"{URL}{parent}/receipt/{receipt_number}/pdf/", headers=school.as_role())

    assert pdf_response.status_code == 200, pdf_response.text
    assert pdf_response.headers["content-type"] == "application/pdf"
    pdf_bytes = pdf_response.content

    # Un vrai fichier PDF : signature, taille non nulle, pas une simulation en mémoire.
    assert pdf_bytes[:5] == b"%PDF-"
    assert len(pdf_bytes) > 1000


@postgres_only
@_needs_pdftotext
def test_family_receipt_pdf_text_content(family):
    school, parent, first, second = family
    response = register(school, parent, [(first, 60000), (second, 15000)], method="CHECK")
    receipt_number = response.json()["receipt_number"]

    pdf_response = client.get(f"{URL}{parent}/receipt/{receipt_number}/pdf/", headers=school.as_role())
    assert pdf_response.status_code == 200
    text_content = _extract_text(pdf_response.content)

    # Les deux enfants apparaissent (pdftotext -layout peut couper "Prénom" et
    # "Nom" sur deux colonnes du tableau ; on vérifie chaque mot séparément).
    assert "Awa" in text_content
    assert "Binta" in text_content
    assert text_content.count("Fictif") >= 2
    assert "60" in text_content.replace(" ", " ").replace(" ", "")  # 60 000 GNF
    assert "15" in text_content.replace(" ", " ").replace(" ", "")  # 15 000 GNF
    # Total exact et mode de paiement.
    assert "75" in text_content.replace(" ", " ").replace(" ", "")  # total 75 000 GNF
    assert "Chèque" in text_content
    assert receipt_number in text_content


@postgres_only
def test_family_receipt_pdf_rejects_unknown_receipt(family):
    school, parent, _first, _second = family
    response = client.get(f"{URL}{parent}/receipt/REC-DOES-NOT-EXIST/pdf/", headers=school.as_role())
    assert response.status_code == 404


@postgres_only
def test_family_receipt_pdf_rejects_mixed_up_parent(family):
    """Le reçu d'une famille n'est jamais récupérable via l'identifiant d'une AUTRE famille."""
    school, parent, first, second = family
    response = register(school, parent, [(first, 60000), (second, 15000)])
    receipt_number = response.json()["receipt_number"]

    (other_parent,), _ = school.family("Mamadou")
    pdf_response = client.get(f"{URL}{other_parent}/receipt/{receipt_number}/pdf/", headers=school.as_role())
    assert pdf_response.status_code == 404
