"""PAYTECH_ENV : l'environnement PayTech n'est plus figé sur « prod ».

Sans réseau ni transaction réelle : l'appel HTTP est intercepté et seul le
champ « env » de la requête envoyée à PayTech est vérifié.
"""
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.services.payment_gateways import PayTechGateway, get_gateway

PAYMENT = {
    "amount": 100000,
    "currency": "XOF",
    "invoice_id": "11111111-1111-4111-8111-111111111111",
    "invoice_number": "TEST-INV-ENV",
    "student_name": "Etudiant Fictif",
    "tenant_name": "Ecole Fictive",
    "return_url": "https://example.invalid/return",
    "notify_url": "https://example.invalid/notify",
}


def _sent_env(gateway: PayTechGateway) -> str:
    response = Mock(status_code=200)
    response.json.return_value = {"success": 1, "redirect_url": "https://example.invalid/pay", "token": "t"}
    with patch("app.services.payment_gateways.httpx.post", return_value=response) as post:
        gateway.initiate(**PAYMENT)
    post.assert_called_once()
    return post.call_args.kwargs["json"]["env"]


def test_default_environment_is_sandbox():
    assert Settings.model_fields["PAYTECH_ENV"].default == "test"


def test_gateway_sends_configured_environment(monkeypatch):
    monkeypatch.setattr(settings, "PAYTECH_ENV", "test")
    assert _sent_env(PayTechGateway(api_key="synthetic", secret_key="synthetic")) == "test"
    monkeypatch.setattr(settings, "PAYTECH_ENV", "prod")
    assert _sent_env(PayTechGateway(api_key="synthetic", secret_key="synthetic")) == "prod"


def test_tenant_factory_uses_configured_environment(monkeypatch):
    monkeypatch.setattr(settings, "PAYTECH_ENV", "test")
    gateway = get_gateway("PAYTECH", {"paytechApiKey": "synthetic", "paytechSecretKey": "synthetic"})
    assert isinstance(gateway, PayTechGateway)
    assert _sent_env(gateway) == "test"


@pytest.mark.parametrize("value", ["sandbox", "production", ""])
def test_invalid_environment_is_refused(value):
    with pytest.raises(ValidationError, match="PAYTECH_ENV"):
        Settings.model_validate({"PAYTECH_ENV": value})


def test_environment_is_normalised():
    assert Settings.model_validate({"PAYTECH_ENV": " PROD "}).PAYTECH_ENV == "prod"


def test_gateway_refuses_unknown_environment():
    with pytest.raises(ValueError):
        PayTechGateway(api_key="synthetic", secret_key="synthetic", env="sandbox")
