"""Connecteurs directs Wave et Orange Money : contrat avec l'opérateur.

Sans réseau : ``httpx.post`` est remplacé, seuls la requête envoyée et le
traitement de la réponse sont vérifiés. Aucune transaction réelle.
"""
import hashlib
import hmac
import json
import time

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.services import payment_gateways as gateways
from app.services.payment_gateways import (
    GatewayUnavailable,
    OrangeMoneyGateway,
    WaveGateway,
    get_gateway,
)

PAYMENT = {
    "amount": 150000,
    "currency": "GNF",
    "invoice_id": "11111111-1111-4111-8111-111111111111",
    "invoice_number": "TEST-INV-WO",
    "student_name": "Élève Fictif",
    "tenant_name": "École Fictive",
    "return_url": "https://example.invalid/return",
    "notify_url": "https://example.invalid/api/v1/parents/payments/webhook/orange-money/",
}
WAVE = {"waveApiKey": "synthetic-wave-key", "waveWebhookSecret": "synthetic-wave-secret"}
ORANGE = {"orangeMoneyClientId": "synthetic-id", "orangeMoneyClientSecret": "synthetic-secret",
          "orangeMoneyMerchantKey": "synthetic-merchant", "orangeMoneyCountry": "gn"}


class Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def _fresh_orange_token_cache():
    OrangeMoneyGateway._token_cache.clear()
    yield
    OrangeMoneyGateway._token_cache.clear()


def _use(monkeypatch, *responses) -> Recorder:
    recorder = Recorder(responses)
    monkeypatch.setattr(gateways.httpx, "post", recorder)
    return recorder


def _wave_signature(body: bytes, secret: str = WAVE["waveWebhookSecret"], ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    digest = hmac.new(secret.encode(), str(ts).encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


# ─── Wave ─────────────────────────────────────────────────────────────────────

class TestWaveInitiation:
    def test_request_carries_reference_amount_and_idempotency_key(self, monkeypatch):
        rec = _use(monkeypatch, httpx.Response(200, json={
            "id": "cos-synthetic", "wave_launch_url": "https://pay.wave.invalid/c/cos-synthetic"}))
        result = WaveGateway(api_key="synthetic").initiate(transaction_id="WV-0123456789ABCDEF", **PAYMENT)
        assert result.success and result.payment_url == "https://pay.wave.invalid/c/cos-synthetic"
        assert result.gateway_ref == "cos-synthetic"
        call = rec.calls[0]
        assert call["url"] == WaveGateway.API_URL
        assert call["json"] == {"amount": "150000", "currency": "GNF", "client_reference": "WV-0123456789ABCDEF",
                                "success_url": PAYMENT["return_url"], "error_url": PAYMENT["return_url"]}
        assert call["headers"]["Authorization"] == "Bearer synthetic"
        assert call["headers"]["Idempotency-Key"] == "WV-0123456789ABCDEF"

    def test_client_error_is_an_explicit_refusal(self, monkeypatch):
        _use(monkeypatch, httpx.Response(400, json={"code": "request-validation-error", "message": "devise"}))
        result = WaveGateway(api_key="synthetic").initiate(**PAYMENT)
        assert not result.success and not result.uncertain and result.error == "devise"

    @pytest.mark.parametrize("answer", [
        httpx.ReadTimeout("simulated"),
        httpx.Response(502, json={"message": "upstream"}),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"id": "cos-x"}),  # acceptée sans lien de paiement
    ])
    def test_unknown_outcome_is_uncertain(self, monkeypatch, answer):
        _use(monkeypatch, answer)
        result = WaveGateway(api_key="synthetic").initiate(**PAYMENT)
        assert not result.success and result.uncertain

    def test_fractional_amount_is_refused_without_call(self, monkeypatch):
        rec = _use(monkeypatch)
        result = WaveGateway(api_key="synthetic").initiate(**{**PAYMENT, "amount": 1000.5})
        assert not result.success and rec.calls == []


class TestWaveSignature:
    BODY = json.dumps({"type": "checkout.session.completed", "data": {
        "client_reference": "WV-0123456789ABCDEF", "amount": "150000", "currency": "GNF",
        "payment_status": "succeeded"}}).encode()

    def gw(self, secret=WAVE["waveWebhookSecret"]):
        return WaveGateway(api_key="synthetic", webhook_secret=secret)

    def test_valid_signature(self):
        assert self.gw().verify_signature(self.BODY, _wave_signature(self.BODY))

    def test_one_valid_among_several_v1(self):
        header = _wave_signature(self.BODY) + ",v1=" + "0" * 64
        assert self.gw().verify_signature(self.BODY, header)

    @pytest.mark.parametrize("case", ["wrong_secret", "tampered", "stale", "future", "missing", "garbage"])
    def test_invalid_signature_is_refused(self, case):
        header = {
            "wrong_secret": _wave_signature(self.BODY, secret="another-secret"),
            "tampered": _wave_signature(self.BODY),
            "stale": _wave_signature(self.BODY, ts=int(time.time()) - 3600),
            "future": _wave_signature(self.BODY, ts=int(time.time()) + 3600),
            "missing": None,
            "garbage": "v1=abc",
        }[case]
        body = self.BODY.replace(b"150000", b"1") if case == "tampered" else self.BODY
        assert not self.gw().verify_signature(body, header)

    def test_without_secret_every_notification_is_refused(self):
        assert not self.gw(secret="").verify_signature(self.BODY, _wave_signature(self.BODY, secret=""))

    def test_parse_event(self):
        ref, state, amount, currency = WaveGateway.parse_event(json.loads(self.BODY))
        assert (ref, state, amount, currency) == ("WV-0123456789ABCDEF", "COMPLETED", 150000.0, "GNF")
        failed = {"type": "checkout.session.payment_failed", "data": {"client_reference": "WV-1"}}
        assert WaveGateway.parse_event(failed)[1] == "FAILED"
        processing = {"type": "checkout.session.completed", "data": {"payment_status": "processing"}}
        assert WaveGateway.parse_event(processing)[1].startswith("IGNORED")


# ─── Orange Money ─────────────────────────────────────────────────────────────

def _token(n=1):
    return httpx.Response(200, json={"access_token": f"synthetic-token-{n}", "expires_in": 3600})


def _webpayment(pay_token="synthetic-pay-token"):
    return httpx.Response(201, json={"status": 201, "message": "OK", "pay_token": pay_token,
                                     "payment_url": f"https://webpayment.invalid/{pay_token}",
                                     "notif_token": "synthetic-notif"})


def _orange(env="test", country="gn"):
    return OrangeMoneyGateway(client_id="synthetic-id", client_secret="synthetic-secret",
                              merchant_key="synthetic-merchant", country=country, env=env)


class TestOrangeMoneyInitiation:
    def test_sandbox_uses_dev_path_and_fictitious_currency(self, monkeypatch):
        rec = _use(monkeypatch, _token(), _webpayment())
        result = _orange("test").initiate(transaction_id="OM-0123456789ABCDEF", **PAYMENT)
        assert result.success and result.gateway_ref == "synthetic-pay-token"
        token_call, pay_call = rec.calls
        assert token_call["url"] == OrangeMoneyGateway.TOKEN_URL
        assert token_call["data"] == {"grant_type": "client_credentials"}
        assert pay_call["url"] == "https://api.orange.com/orange-money-webpay/dev/v1/webpayment"
        assert pay_call["headers"]["Authorization"] == "Bearer synthetic-token-1"
        body = pay_call["json"]
        assert body["currency"] == "OUV" and body["amount"] == 150000
        assert body["order_id"] == "OM-0123456789ABCDEF" and body["merchant_key"] == "synthetic-merchant"
        assert body["notif_url"] == PAYMENT["notify_url"] + "?ref=OM-0123456789ABCDEF"

    def test_production_uses_country_and_invoice_currency(self, monkeypatch):
        rec = _use(monkeypatch, _token(), _webpayment())
        _orange("prod", "ci").initiate(**{**PAYMENT, "currency": "XOF"})
        assert rec.calls[1]["url"] == "https://api.orange.com/orange-money-webpay/ci/v1/webpayment"
        assert rec.calls[1]["json"]["currency"] == "XOF"

    def test_token_is_cached(self, monkeypatch):
        rec = _use(monkeypatch, _token(), _webpayment("a"), _webpayment("b"))
        gw = _orange()
        gw.initiate(**PAYMENT)
        gw.initiate(**PAYMENT)
        assert [c["url"] for c in rec.calls].count(OrangeMoneyGateway.TOKEN_URL) == 1

    def test_token_failure_is_a_certain_failure_without_payment_request(self, monkeypatch):
        rec = _use(monkeypatch, httpx.Response(401, json={"error": "invalid_client"}))
        result = _orange().initiate(**PAYMENT)
        assert not result.success and not result.uncertain
        assert len(rec.calls) == 1

    @pytest.mark.parametrize("answer", [
        httpx.ReadTimeout("simulated"),
        httpx.Response(503, json={"message": "indisponible"}),
        httpx.Response(201, json={"status": 201}),  # acceptée sans pay_token
    ])
    def test_unknown_outcome_is_uncertain(self, monkeypatch, answer):
        _use(monkeypatch, _token(), answer)
        result = _orange().initiate(**PAYMENT)
        assert not result.success and result.uncertain

    def test_client_error_is_an_explicit_refusal(self, monkeypatch):
        _use(monkeypatch, _token(), httpx.Response(400, json={"message": "Invalid merchant key"}))
        result = _orange().initiate(**PAYMENT)
        assert not result.success and not result.uncertain

    @pytest.mark.parametrize("country", ["", "gnb", "1n", None])
    def test_invalid_country_is_refused(self, country):
        with pytest.raises(ValueError):
            _orange(country=country)


class TestOrangeMoneyStatus:
    @pytest.mark.parametrize("status,expected", [
        ("SUCCESS", "COMPLETED"), ("INITIATED", "PENDING"), ("PENDING", "PENDING"),
        ("FAILED", "FAILED"), ("EXPIRED", "FAILED"),
    ])
    def test_status_mapping(self, monkeypatch, status, expected):
        rec = _use(monkeypatch, _token(), httpx.Response(200, json={"status": status, "order_id": "OM-1"}))
        check = _orange().check_transaction("OM-1", 150000.0, "synthetic-pay-token")
        assert check.status == expected
        assert check.amount == (150000.0 if expected == "COMPLETED" else None)
        assert rec.calls[1]["url"].endswith("/dev/v1/transactionstatus")
        assert rec.calls[1]["json"] == {"order_id": "OM-1", "amount": 150000, "pay_token": "synthetic-pay-token"}

    @pytest.mark.parametrize("answers", [
        [_token(), httpx.Response(200, json={"status": "WHATEVER"})],
        [_token(), httpx.Response(404, json={"message": "not found"})],
        [_token(), httpx.ConnectError("simulated")],
        [httpx.Response(401, json={})],
    ])
    def test_unknown_status_is_unavailable(self, monkeypatch, answers):
        _use(monkeypatch, *answers)
        with pytest.raises(GatewayUnavailable):
            _orange().check_transaction("OM-1", 150000.0, "synthetic-pay-token")

    def test_missing_pay_token_is_unavailable_without_call(self, monkeypatch):
        rec = _use(monkeypatch)
        with pytest.raises(GatewayUnavailable):
            _orange().check_transaction("OM-1", 150000.0, "")
        assert rec.calls == []


# ─── Choix de la passerelle et configuration ──────────────────────────────────

class TestFactoryAndSettings:
    def test_wave_disabled_by_default_even_with_keys(self, monkeypatch):
        assert Settings.model_fields["WAVE_ENABLED"].default is False
        monkeypatch.setattr(settings, "WAVE_ENABLED", False)
        assert get_gateway("WAVE", WAVE) is None

    def test_wave_enabled_requires_both_keys(self, monkeypatch):
        monkeypatch.setattr(settings, "WAVE_ENABLED", True)
        assert isinstance(get_gateway("WAVE", WAVE), WaveGateway)
        assert get_gateway("WAVE", {"waveApiKey": "only-key"}) is None

    def test_orange_money_requires_all_settings(self):
        assert isinstance(get_gateway("ORANGE_MONEY", ORANGE), OrangeMoneyGateway)
        for missing in ORANGE:
            assert get_gateway("ORANGE_MONEY", {k: v for k, v in ORANGE.items() if k != missing}) is None
        assert get_gateway("ORANGE_MONEY", {**ORANGE, "orangeMoneyCountry": "guinea"}) is None

    def test_mobile_money_preferred_gateway(self, monkeypatch):
        monkeypatch.setattr(settings, "WAVE_ENABLED", True)
        assert isinstance(get_gateway("MOBILE_MONEY", {**ORANGE, "mobileMoneyGateway": "ORANGE_MONEY"}),
                          OrangeMoneyGateway)
        assert isinstance(get_gateway("MOBILE_MONEY", {**WAVE, "mobileMoneyGateway": "WAVE"}), WaveGateway)

    def test_mobile_money_falls_back_to_direct_connections(self, monkeypatch):
        monkeypatch.setattr(settings, "WAVE_ENABLED", True)
        assert isinstance(get_gateway("MOBILE_MONEY", ORANGE), OrangeMoneyGateway)
        assert isinstance(get_gateway("MOBILE_MONEY", WAVE), WaveGateway)
        cinetpay = {"cinetPayApiKey": "k", "cinetPaySiteId": "s"}
        assert isinstance(get_gateway("MOBILE_MONEY", {**ORANGE, **cinetpay}), gateways.CinetPayGateway)
        monkeypatch.setattr(settings, "WAVE_ENABLED", False)
        assert get_gateway("MOBILE_MONEY", WAVE) is None

    def test_orange_money_env_default_and_validation(self):
        assert Settings.model_fields["ORANGE_MONEY_ENV"].default == "test"
        assert Settings.model_validate({"ORANGE_MONEY_ENV": " PROD "}).ORANGE_MONEY_ENV == "prod"
        for value in ("sandbox", "production", ""):
            with pytest.raises(ValidationError, match="ORANGE_MONEY_ENV"):
                Settings.model_validate({"ORANGE_MONEY_ENV": value})

    def test_gateway_env_follows_setting(self, monkeypatch):
        monkeypatch.setattr(settings, "ORANGE_MONEY_ENV", "prod")
        assert get_gateway("ORANGE_MONEY", ORANGE).env == "prod"
        monkeypatch.setattr(settings, "ORANGE_MONEY_ENV", "test")
        assert get_gateway("ORANGE_MONEY", ORANGE).env == "test"

    def test_new_secrets_are_hidden_from_readers(self):
        from app.api.v1.endpoints.core.tenants import _settings_visible_to

        stored = {**WAVE, **ORANGE, "currency": "GNF"}
        visible = _settings_visible_to({"id": "u", "roles": ["PARENT"], "permissions": []}, stored)
        for key in ("waveApiKey", "waveWebhookSecret", "orangeMoneyClientId", "orangeMoneyClientSecret",
                    "orangeMoneyMerchantKey"):
            assert key not in visible
        assert visible["orangeMoneyCountry"] == "gn" and visible["currency"] == "GNF"
