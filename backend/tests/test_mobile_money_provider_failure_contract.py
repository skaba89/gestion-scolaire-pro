"""Contrats des prestataires Mobile Money sans réseau, sans transaction réelle.

Ils caractérisent les erreurs d'initiation et les références générées.
Ce fichier NE prétend PAS résoudre l'idempotence serveur de /payments/intent/.
"""
from unittest.mock import Mock, patch

import httpx

from app.services.payment_gateways import (
    CinetPayGateway,
    PayTechGateway,
    FRACTIONAL_AMOUNT_ERROR,
)


PAYMENT = {
    "amount": 100000,
    "currency": "GNF",
    "invoice_id": "11111111-1111-4111-8111-111111111111",
    "invoice_number": "TEST-INV-001",
    "student_name": "Etudiant Fictif",
    "tenant_name": "Ecole Fictive",
    "return_url": "https://example.invalid/return",
    "notify_url": "https://example.invalid/notify",
}


def test_cinetpay_fractional_amount_refused_before_network():
    gateway = CinetPayGateway(api_key="synthetic", site_id="synthetic")
    with patch("app.services.payment_gateways.httpx.post") as post:
        result = gateway.initiate(**{**PAYMENT, "amount": 12.5})
    assert result.success is False
    assert result.error == FRACTIONAL_AMOUNT_ERROR
    post.assert_not_called()


def test_paytech_fractional_amount_refused_before_network():
    gateway = PayTechGateway(api_key="synthetic", secret_key="synthetic")
    with patch("app.services.payment_gateways.httpx.post") as post:
        result = gateway.initiate(**{**PAYMENT, "amount": 12.5})
    assert result.success is False
    assert result.error == FRACTIONAL_AMOUNT_ERROR
    post.assert_not_called()


def test_cinetpay_timeout_has_no_false_success():
    gateway = CinetPayGateway(api_key="synthetic", site_id="synthetic")
    with patch("app.services.payment_gateways.httpx.post", side_effect=httpx.TimeoutException("simulation")):
        result = gateway.initiate(**PAYMENT)
    assert result.success is False
    assert result.payment_url is None
    assert result.transaction_id.startswith("CP-")
    # Important : une référence a déjà été émise ; aucune preuve de refus fournisseur.
    # Le caller doit conserver un état incertain avant de permettre un autre essai.


def test_cinetpay_success_returns_gateway_reference_only_from_mock():
    gateway = CinetPayGateway(api_key="synthetic", site_id="synthetic")
    response = Mock()
    response.json.return_value = {
        "code": "201",
        "data": {"payment_url": "https://example.invalid/checkout", "payment_token": "TOKEN-TEST"},
    }
    with patch("app.services.payment_gateways.httpx.post", return_value=response) as post:
        result = gateway.initiate(**PAYMENT)
    assert result.success is True
    assert result.payment_url == "https://example.invalid/checkout"
    assert result.gateway_ref == "TOKEN-TEST"
    assert post.call_count == 1
    assert post.call_args.kwargs["json"]["amount"] == 100000


def test_sequential_retries_use_distinct_provider_references_without_server_idempotency():
    gateway = CinetPayGateway(api_key="synthetic", site_id="synthetic")
    response = Mock()
    response.json.return_value = {
        "code": "201",
        "data": {"payment_url": "https://example.invalid/checkout", "payment_token": "TOKEN-TEST"},
    }
    with patch("app.services.payment_gateways.httpx.post", return_value=response) as post:
        first = gateway.initiate(**PAYMENT)
        second = gateway.initiate(**PAYMENT)
    assert first.transaction_id != second.transaction_id
    assert post.call_count == 2
    # Démonstration du risque actuel ; ce n'est pas un test de prévention.
    # Le traitement durable relève de la réservation idempotente côté API.


def test_paytech_timeout_cannot_be_interpreted_as_completed():
    gateway = PayTechGateway(api_key="synthetic", secret_key="synthetic")
    with patch("app.services.payment_gateways.httpx.post", side_effect=httpx.TimeoutException("simulation")):
        result = gateway.initiate(**PAYMENT)
    assert result.success is False
    assert result.payment_url is None
    assert result.transaction_id.startswith("PT-")
