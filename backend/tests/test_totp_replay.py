"""Un code TOTP accepté une fois à la connexion ne doit plus ouvrir de session
(RFC 6238 §5.2). Constat QA FINAL99 V2 (V2-013, 2026-12-21) : le même jeton
mfa_pending et le même code, rejoués pendant la fenêtre de validité, ouvraient
une seconde session ; un nouveau jeton mfa_pending avec le même code aussi.
Un code intercepté (hameçonnage, épaule, journal) restait donc réutilisable
jusqu'à ~90 s par un tiers connaissant le mot de passe.
"""
import os

os.environ.setdefault("BOOTSTRAP_SECRET", "test-bootstrap-secret-key-for-ci-32chars")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest-only-32chars")

import time

import pyotp
import pytest
from conftest import get_test_client

from test_totp_mfa_login import (  # noqa: F401 — fixture _setup réutilisée
    LOGIN_URL, MFA_LOGIN_VERIFY_URL, STRONG_PASSWORD, _auth_headers, _fresh_user, _setup,
)
from app.core.database import engine

client = get_test_client()

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="tables MFA opérationnelles en SQL brut : exercé par la CI PostgreSQL.",
)


def _enrolled_user():
    user_id, email, tenant_id = _fresh_user()
    headers = _auth_headers({"id": user_id, "email": email, "tenant_id": tenant_id})
    secret = client.post("/api/v1/mfa/totp/enroll/", headers=headers).json()["secret"]
    # Code de la fenêtre précédente pour l'activation : la connexion utilise
    # celui de la fenêtre courante, distinct.
    totp = pyotp.TOTP(secret)
    activation = totp.at(time.time() - 30)
    assert client.post("/api/v1/mfa/totp/verify/", json={"code": activation}, headers=headers).json()["valid"]
    return email, totp


def _pending(email):
    body = client.post(LOGIN_URL, data={"username": email, "password": STRONG_PASSWORD}).json()
    assert body["mfa_required"] is True
    return body["mfa_token"]


def _verify(token, code):
    return client.post(MFA_LOGIN_VERIFY_URL, json={"mfa_token": token, "code": code})


def test_same_pending_token_and_code_cannot_open_a_second_session():
    email, totp = _enrolled_user()
    token, code = _pending(email), totp.now()
    first = _verify(token, code)
    assert first.status_code == 200 and first.json().get("access_token"), first.text

    replay = _verify(token, code)
    assert not (replay.status_code == 200 and replay.json().get("access_token")), replay.text


def test_new_pending_token_cannot_reuse_an_accepted_code():
    email, totp = _enrolled_user()
    code = totp.now()
    assert _verify(_pending(email), code).json().get("access_token")

    replay = _verify(_pending(email), code)
    assert not (replay.status_code == 200 and replay.json().get("access_token")), replay.text


def test_an_older_code_is_refused_once_a_newer_one_was_accepted():
    email, totp = _enrolled_user()
    now = time.time()
    assert _verify(_pending(email), totp.at(now)).json().get("access_token")

    older = _verify(_pending(email), totp.at(now - 30))
    assert not (older.status_code == 200 and older.json().get("access_token")), older.text


def test_a_fresh_code_still_works_after_a_refused_replay():
    email, totp = _enrolled_user()
    now = time.time()
    assert _verify(_pending(email), totp.at(now - 30)).json().get("access_token")
    assert _verify(_pending(email), totp.at(now)).json().get("access_token")
