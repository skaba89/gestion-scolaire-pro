"""Garde-fous HTTP : un challenge MFA invalide ne doit jamais ouvrir de session.

Les jetons synthétiques ont les bons types de challenge, mais leurs claims
sont invalides. Le rejet doit précéder toute recherche du compte ; sinon un
compte inexistant pourrait masquer une régression de la validation JWT.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from conftest import get_test_client


@pytest.fixture(scope="module")
def client():
    test_client = get_test_client()
    try:
        yield test_client
    finally:
        test_client.__exit__(None, None, None)


@pytest.mark.parametrize(
    ("path", "claim", "needs_code"),
    [
        ("/api/v1/mfa/login/verify/", "mfa_pending", True),
        ("/api/v1/mfa/setup/enroll/", "mfa_setup", False),
        ("/api/v1/mfa/setup/verify/", "mfa_setup", True),
    ],
)
@pytest.mark.parametrize("invalid_claim", ["expired", "audience", "issuer", "not_before"])
def test_invalid_challenge_is_rejected_before_account_lookup(
    client, monkeypatch, path, claim, needs_code, invalid_claim
):
    from app.api.v1.endpoints.core import mfa
    from app.core.config import settings

    monkeypatch.setattr(mfa.limiter, "enabled", False)
    lookup = Mock(side_effect=AssertionError("Recherche de compte avant validation du challenge"))
    monkeypatch.setattr(mfa, "find_user_in_owner_tenant", lookup)

    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(uuid4()),
        claim: True,
        "aud": "schoolflow-api",
        "iss": "schoolflow-pro",
        "iat": now - timedelta(minutes=2),
        "exp": now + timedelta(minutes=2),
    }
    if invalid_claim == "expired":
        claims["exp"] = now - timedelta(minutes=1)
    elif invalid_claim == "audience":
        claims["aud"] = "other-service"
    elif invalid_claim == "issuer":
        claims["iss"] = "other-issuer"
    elif invalid_claim == "not_before":
        claims["nbf"] = now + timedelta(minutes=1)

    token = jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    body = {"mfa_token": token}
    if needs_code:
        body["code"] = "123456"

    response = client.post(path, json=body)

    assert response.status_code == 401
    lookup.assert_not_called()
    payload = response.json()
    assert not payload.get("access_token")
    assert not payload.get("refresh_token")
    assert not payload.get("secret")
    assert not payload.get("uri")
