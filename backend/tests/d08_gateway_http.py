"""Recette opt-in avec deux backends scolaires isolés et une Gateway HTTP réelle."""

from __future__ import annotations

import os
import re
from io import BytesIO
from time import sleep
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

CHAT = "/api/v1/ai/chat"
AUDIT = "/api/v1/ai/audit"
OCR = "/v1/documents/extract"
RAG_QUERY = "/v1/rag/query"
RAG_DOCUMENTS = "/v1/rag/documents"
RAG_QUESTION = "Quelle est la salle réservée aux demandes de réservation de matériel ?"
GATEWAY_MIN_INTERVAL_SECONDS = 5


def _client(variable: str) -> httpx.Client:
    url = os.environ.get(variable, "")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or not parsed.port
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        pytest.fail(f"{variable} doit désigner un service HTTP isolé sur l'interface locale.")
    return httpx.Client(base_url=url, timeout=180, trust_env=False)


def _bearer(variable: str) -> dict[str, str]:
    token = os.environ.get(variable, "")
    if len(token) < 32:
        pytest.fail(f"{variable} doit contenir un jeton de la pile synthétique.")
    return {"Authorization": f"Bearer {token}"}


def _json(response: httpx.Response, expected: int = 200) -> dict:
    assert response.status_code == expected, (
        f"{response.request.method} {response.request.url.path} : HTTP {response.status_code}, "
        f"attendu {expected}, requête {response.headers.get('x-request-id', '-')}"
    )
    return response.json()


def _scan() -> bytes:
    image = Image.new("RGB", (1400, 360), "white")
    font = ImageFont.truetype("DejaVuSans.ttf", 50)
    draw = ImageDraw.Draw(image)
    draw.text((40, 35), "Registre administratif de recette", font=font, fill="black")
    draw.text((40, 125), "Dossier : FOURNITURES 257", font=font, fill="black")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_d08_administration_courrier_et_mode_degrade():
    assert re.fullmatch(r"[a-f0-9]{40}", os.environ.get("D08_GATEWAY_SHA", ""))
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", os.environ.get("D08_GATEWAY_DIGEST", ""))
    admin = _bearer("D08_SCHOOL_ADMIN_TOKEN")
    staff = _bearer("D08_SCHOOL_STAFF_TOKEN")
    tenant_id = UUID(os.environ["D08_SCHOOL_TENANT_ID"])
    other_tenant_id = UUID(os.environ["D08_SCHOOL_OTHER_TENANT_ID"])
    assert tenant_id != other_tenant_id
    assistance = {"message": "Donne deux étapes pour inventorier les fournitures d'un bureau."}
    letter = {
        "message": "Rédige un bref courrier fictif de réservation de la salle Indigo. "
        "Écris sans nom de personne et inclus le mot Indigo."
    }
    audit = {"module_description": "Inventaire fictif", "data": {"salles": 2, "armoires": 5}}
    with _client("D08_SCHOOL_URL") as school, _client("D08_SCHOOL_OFFLINE_URL") as offline:
        assert school.base_url != offline.base_url
        assert school.post(CHAT, json=assistance).status_code == 401
        assert school.post(AUDIT, json=audit, headers=staff).status_code == 403
        scope_path = f"/api/v1/tenants/{tenant_id}/"
        tenant = _json(school.get(scope_path, headers=admin))
        assert tenant["id"] == str(tenant_id)
        assert school.get(f"/api/v1/tenants/{other_tenant_id}/", headers=admin).status_code in {403, 404}

        supported = _json(school.post(CHAT, json=assistance, headers=admin))
        assert supported["model"] == "qwen3:4b-q4_K_M"
        assert supported["response"].strip() and supported["tokens"]["total"] > 0
        sleep(GATEWAY_MIN_INTERVAL_SECONDS)
        drafted = _json(school.post(CHAT, json=letter, headers=admin))
        assert drafted["model"] == supported["model"]
        assert "indigo" in drafted["response"].casefold()
        assert drafted["tokens"]["total"] > 0
        sleep(GATEWAY_MIN_INTERVAL_SECONDS)
        assessed = _json(school.post(AUDIT, json=audit, headers=admin))
        assert assessed["analysis"].strip()
        assert "indisponible" not in assessed["analysis"].casefold()

        outage = _json(offline.post(CHAT, json=assistance, headers=admin))
        assert outage["model"] == "dsig"
        assert outage["tokens"]["total"] == 0
        assert "indisponible" in outage["response"].casefold()
        assert _json(offline.get(scope_path, headers=admin)) == tenant


def test_d08_ocr_et_rag_direct_gateway_sur_le_corpus_synthetique():
    school = _bearer("D08_GATEWAY_SCHOOL_KEY")
    other_school = _bearer("D08_GATEWAY_OTHER_SCHOOL_KEY")
    chat_only = _bearer("D08_GATEWAY_CHAT_ONLY_KEY")
    assert len({credential["Authorization"] for credential in (school, other_school, chat_only)}) == 3
    collection = f"d08-{uuid4().hex}"
    with _client("D08_GATEWAY_URL") as gateway:
        scan = {"file": ("d08-registre.png", _scan(), "image/png")}
        assert gateway.post(OCR, files=scan).status_code == 401
        assert gateway.post(OCR, files=scan, headers=chat_only).status_code == 403
        pages = _json(gateway.post(OCR, files=scan, headers=school))["pages"]
        assert len(pages) == 1 and pages[0]["method"] == "tesseract"
        assert "FOURNITURES 257" in pages[0]["text"]

        regulation = (
            "Règlement administratif synthétique D08. "
            "La salle Indigo est réservée aux demandes de réservation de matériel. "
            "Le registre des fournitures est vérifié lors de l'inventaire mensuel."
        )
        document = _json(
            gateway.post(
                RAG_DOCUMENTS,
                files={"file": ("reglement-d08.txt", regulation.encode(), "text/plain")},
                data={"collection": collection},
                headers=school,
            )
        )
        query = {"question": RAG_QUESTION, "collection": collection}
        assert gateway.post(RAG_QUERY, json=query, headers=chat_only).status_code == 403
        # Indexing also consumes an inference slot for this credential.
        sleep(GATEWAY_MIN_INTERVAL_SECONDS)
        answer = _json(gateway.post(RAG_QUERY, json=query, headers=school))
        assert answer["grounded"] is True
        assert answer["insufficient_information"] is False
        assert "indigo" in answer["answer"].casefold()
        assert answer["citations"]
        assert {citation["document_id"] for citation in answer["citations"]} == {document["document_id"]}
        assert any("Indigo" in citation["excerpt"] for citation in answer["citations"])

        sleep(GATEWAY_MIN_INTERVAL_SECONDS)
        for headers, question in (
            (other_school, RAG_QUESTION),
            (school, "Quelle est la masse de la planète Neptune ?"),
        ):
            refusal = _json(gateway.post(RAG_QUERY, json={**query, "question": question}, headers=headers))
            assert refusal["insufficient_information"] is True
            assert refusal["grounded"] is not True
            assert refusal["citations"] == []
