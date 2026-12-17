"""Fichiers déposés : le type enregistré est celui DÉTECTÉ, jamais celui déclaré.

FINAL99 phase 5 (P505, F1) : le contenu était bien contrôlé (libmagic, liste
blanche) mais l'objet était stocké avec le Content-Type fourni par l'envoyeur.
Une vraie image PNG déclarée « text/html » aurait été servie comme page HTML
par /minio-proxy/, c'est-à-dire sur le domaine de l'application (XSS stockée),
y compris via le dépôt PUBLIC de pièces d'admission (sans compte).
"""
from __future__ import annotations

import struct
import uuid
import zlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints.core import storage as storage_endpoint
from app.api.v1.endpoints.operational import admissions
from app.core.database import get_db
from app.core.security import get_current_user

magic = pytest.importorskip("magic")


def _png_with_html_payload() -> bytes:
    """PNG 1x1 valide suivi d'un contenu HTML (fichier « polyglotte »)."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
           + chunk(b"IEND", b""))
    return png + b"<html><script>alert(document.domain)</script></html>"


class _RecordingStorage:
    def __init__(self):
        self.uploads: list[dict] = []

    def upload_file(self, file_data, object_name, content_type=None):
        self.uploads.append({"object_name": object_name, "content_type": content_type})

    def get_presigned_url(self, object_name, **_kwargs):
        return f"/minio-proxy/bucket/{object_name}"


@pytest.fixture
def recording_storage(monkeypatch):
    fake = _RecordingStorage()
    monkeypatch.setattr(storage_endpoint, "storage_client", fake)
    monkeypatch.setattr(admissions, "storage_client", fake)
    storage_endpoint.limiter.reset()
    admissions.limiter.reset()
    assert magic.from_buffer(_png_with_html_payload(), mime=True) == "image/png"
    return fake


def test_authenticated_upload_stores_detected_type_not_declared_one(recording_storage):
    app = FastAPI()
    app.state.limiter = storage_endpoint.limiter
    app.include_router(storage_endpoint.router, prefix="/storage")
    app.dependency_overrides[get_current_user] = lambda: {"id": str(uuid.uuid4()), "roles": ["TEACHER"]}

    resp = TestClient(app).post(
        "/storage/upload/",
        files={"file": ("photo.png", _png_with_html_payload(), "text/html")},
    )
    assert resp.status_code == 200, resp.text
    assert recording_storage.uploads[-1]["content_type"] == "image/png"


def test_public_admission_upload_stores_detected_type_not_declared_one(recording_storage, monkeypatch):
    from app.services import education_modules

    monkeypatch.setattr(education_modules, "require_tenant_module", lambda *_args, **_kwargs: None)
    tenant = SimpleNamespace(id=str(uuid.uuid4()), is_active=True)

    class _Query:
        def filter(self, *_a, **_k):
            return self

        def first(self):
            return tenant

    app = FastAPI()
    app.state.limiter = admissions.limiter
    app.include_router(admissions.router, prefix="/admissions")
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(query=lambda *_a, **_k: _Query())

    resp = TestClient(app).post(
        "/admissions/public/upload-document/",
        data={"tenant_id": tenant.id, "document_type": "photo"},
        files={"file": ("piece.png", _png_with_html_payload(), "text/html")},
    )
    assert resp.status_code == 201, resp.text
    assert recording_storage.uploads[-1]["content_type"] == "image/png"
    assert recording_storage.uploads[-1]["object_name"].startswith(f"admissions/{tenant.id}/")
