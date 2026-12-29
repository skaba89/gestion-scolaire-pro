"""GSP-AI-01 : la passerelle IA DSIG comme fournisseur exclusif (dsig_only).

Prouve, sans réseau (transport httpx simulé) :
  - en dsig_only, aucun fournisseur externe n'est construit ni appelé, même si
    GROQ_API_KEY est renseignée ;
  - chaque échec de la passerelle donne un message d'erreur explicite, jamais
    une réponse inventée ni un repli externe ;
  - le prompt système et le dernier message ne sont jamais tronqués : des
    données d'audit trop volumineuses sont refusées sans appel ;
  - la clé n'apparaît jamais dans les journaux ;
  - la configuration refuse de démarrer si dsig_only est incomplet.
"""
from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.services import groq_service as svc_module
from app.services.groq_service import DSIG_MAX_PROMPT_CHARS, GroqService, build_dsig_prompt
from app.services.ai_answer_catalog import CATALOG, LABEL_MAX_TOKENS, UNSURE_REPLY

KEY = "dsig-test-key-" + "k" * 40
URL = "http://gateway.test"
# Transport seul (utilisé aussi par l'audit) ; le choix de la réponse est vérifié plus bas.
MESSAGES = [{"role": "user", "content": "Bonjour"}]


class _Gateway:
    """Passerelle simulée : enregistre les requêtes, renvoie la réponse prévue."""

    def __init__(self, status: int = 200, body: dict | None = None, exc: Exception | None = None):
        self.status = status
        self.body = body if body is not None else {
            "model": "qwen3:1.7b", "text": "notes",
            "usage": {"prompt_tokens": 12, "completion_tokens": 5},
        }
        self.exc = exc
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exc:
            raise self.exc
        return httpx.Response(self.status, json=self.body, headers={"X-Request-ID": "req-test-0001"})


@pytest.fixture
def dsig(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER_MODE", "dsig_only")
    monkeypatch.setattr(settings, "DSIG_AI_GATEWAY_URL", URL)
    monkeypatch.setattr(settings, "DSIG_AI_GATEWAY_KEY", KEY)
    monkeypatch.setattr(settings, "DSIG_AI_TIMEOUT_SECONDS", 10.0)
    # Une clé Groq configurée ne doit RIEN changer en dsig_only.
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_should_never_be_used")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or_should_never_be_used")

    def _forbidden(*_a, **_k):
        raise AssertionError("fournisseur externe construit en mode dsig_only")

    monkeypatch.setattr(svc_module, "AsyncGroq", _forbidden)
    monkeypatch.setattr(svc_module, "_OpenAICompatibleClient", _forbidden)

    def make(gateway: _Gateway) -> GroqService:
        return GroqService(dsig_transport=httpx.MockTransport(gateway.handler))

    return make


def run(coro):
    return asyncio.run(coro)


# ─── Mode exclusif ─────────────────────────────────────────────────────────────

def test_dsig_only_answers_through_gateway_without_external_provider(dsig):
    gw = _Gateway()
    service = dsig(gw)
    result = run(service.chat_completion("Comment saisir une note ?", platform_name="École Test"))

    assert result["content"] == CATALOG["notes"][1]  # texte du catalogue, pas du modèle
    assert result["provider"] == "dsig"
    assert result["model"] == "qwen3:1.7b"
    assert result["tokens"] == {"prompt": 12, "completion": 5, "total": 17}
    assert "error" not in result
    assert len(gw.requests) == 1
    req = gw.requests[0]
    assert str(req.url) == URL + "/v1/chat"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert set(body) == {"prompt", "max_tokens"}  # contrat strict de la passerelle
    assert body["max_tokens"] == LABEL_MAX_TOKENS
    assert "École Test" not in body["prompt"]  # début identique pour toutes les écoles
    assert body["prompt"].rstrip().endswith("Assistant :")
    assert "Question à trier : Comment saisir une note ?" in body["prompt"]


class _Stream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False
        self.sent = 0

    async def __aiter__(self):
        for chunk in self.chunks:
            self.sent += 1
            yield chunk

    async def aclose(self):
        self.closed = True


def test_dsig_only_streaming_yields_real_chunks_and_closes(dsig):
    upstream = _Stream([
        b'event: delta\ndata: {"text":"Bon"}\n\n',
        b'event: delta\ndata: {"text":"jour"}\n\n',
        b'event: done\ndata: {"model":"qwen3:8b","usage":{"completion_tokens":2}}\n\n',
    ])

    def handler(request):
        assert str(request.url) == URL + "/v1/chat/stream"
        assert request.headers["authorization"] == f"Bearer {KEY}"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)

    gw = _Gateway()
    gw.handler = handler
    service = dsig(gw)

    async def collect():
        chunks = service._stream_completion(MESSAGES)
        assert await anext(chunks) == "Bon"
        assert upstream.sent == 1  # second fragment pas encore consommé
        assert await anext(chunks) == "jour"
        with pytest.raises(StopAsyncIteration):
            await anext(chunks)

    run(collect())
    assert upstream.closed


def test_dsig_stream_closes_on_consumer_cancel(dsig):
    upstream = _Stream([b'event: delta\ndata: {"text":"Bon"}\n\n'] * 2)
    gw = _Gateway()
    gw.handler = lambda _request: httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)
    service = dsig(gw)

    async def collect():
        chunks = service._stream_completion(MESSAGES)
        assert await anext(chunks) == "Bon"
        await chunks.aclose()

    run(collect())
    assert upstream.closed and upstream.sent == 1


@pytest.mark.parametrize("terminal,reason", [
    (b'', "unavailable"),
    (b'event: error\ndata: {"code":"quota_exceeded"}\n\n', "quota"),
    (b'event: done\ndata: {"usage":{"completion_tokens":128},"finish_reason":"length"}\n\n', "truncated"),
    (b'event: done\ndata: not-json\n\n', "unavailable"),
])
def test_dsig_stream_errors_are_terminal(dsig, terminal, reason):
    upstream = _Stream([b'event: delta\ndata: {"text":"Bon"}\n\n', terminal])
    gw = _Gateway()
    gw.handler = lambda _request: httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)
    service = dsig(gw)

    async def collect():
        chunks = service._stream_completion(MESSAGES)
        assert await anext(chunks) == "Bon"
        with pytest.raises(svc_module.DsigGatewayError) as err:
            await anext(chunks)
        assert err.value.reason == reason

    run(collect())
    assert upstream.closed

@pytest.mark.parametrize(("gateway", "error", "fragment"), [
    (_Gateway(503, {"error": {"code": "no_model_available"}}), "dsig_unavailable", "indisponible"),
    (_Gateway(429, {"error": {"code": "quota_exceeded"}}), "dsig_quota", "quota"),
    (_Gateway(429, {"error": {"code": "busy"}}), "dsig_busy", "occupé"),
    (_Gateway(401, {"error": {"code": "unauthorized"}}), "dsig_misconfigured", "mal configuré"),
    (_Gateway(500, {}), "dsig_unavailable", "indisponible"),
    (_Gateway(exc=httpx.ConnectError("refused")), "dsig_unavailable", "indisponible"),
    (_Gateway(exc=httpx.ReadTimeout("slow")), "dsig_unavailable", "indisponible"),
])
def test_gateway_failure_is_explicit_and_never_falls_back(dsig, gateway, error, fragment):
    service = dsig(gateway)
    result = run(service.chat_completion("Bonjour"))
    assert result["error"] == error
    assert result["provider"] == "dsig"
    assert fragment in result["content"]
    assert result["tokens"]["total"] == 0
    assert len(gateway.requests) == 1  # un seul essai, aucun autre fournisseur


def test_oversized_audit_data_is_refused_without_calling_gateway(dsig):
    gw = _Gateway()
    service = dsig(gw)
    data = {"lignes": ["x" * 100] * 80}  # ~8 Ko > limite du prompt
    result = run(service.audit_analysis("paiements", data))
    assert result["error"] == "dsig_too_large"
    assert "trop volumineuses" in result["content"]
    assert gw.requests == []  # jamais de données d'audit tronquées envoyées


def test_key_never_logged_even_on_rejection(dsig, caplog):
    gw = _Gateway(403, {"error": {"code": "forbidden"}})
    service = dsig(gw)
    with caplog.at_level(logging.DEBUG):
        run(service.chat_completion("Bonjour"))
    assert caplog.records, "le refus de clé doit être journalisé"
    assert KEY not in caplog.text
    assert "req-test-0001" in caplog.text  # corrélation conservée



@pytest.mark.parametrize("payload", [
    None,
    [],
    {},
    {"text": ""},
    {"text": None},
    {"text": 42},
    {"text": "OK", "usage": []},
    {"text": "OK", "usage": {"prompt_tokens": "12", "completion_tokens": 2}},
    {"text": "OK", "usage": {"prompt_tokens": -1, "completion_tokens": 2}},
])
def test_success_http_with_invalid_contract_fails_closed(dsig, payload):
    gw = _Gateway(200)
    gw.body = payload
    result = run(dsig(gw).chat_completion("Bonjour"))
    assert result["error"] == "dsig_unavailable"
    assert result["provider"] == "dsig"
    assert result["tokens"]["total"] == 0
    assert len(gw.requests) == 1


def test_http_200_non_json_fails_closed_without_external_fallback(dsig):
    calls = []

    def invalid_response(request):
        calls.append(request)
        return httpx.Response(200, text="<html>upstream proxy error</html>")

    service = GroqService(dsig_transport=httpx.MockTransport(invalid_response))
    result = run(service.chat_completion("Bonjour"))
    assert result["error"] == "dsig_unavailable"
    assert result["provider"] == "dsig"
    assert len(calls) == 1


@pytest.mark.parametrize("body", [[], "bad", {"error": []}, {"error": "busy"}])
def test_malformed_gateway_error_never_raises_or_uses_external_provider(dsig, body):
    gw = _Gateway(429)
    gw.body = body
    result = run(dsig(gw).chat_completion("Bonjour"))
    assert result["error"] == "dsig_busy"
    assert result["provider"] == "dsig"
    assert len(gw.requests) == 1

# ─── Construction du prompt ───────────────────────────────────────────────────

def test_prompt_drops_oldest_history_first_and_keeps_last_message():
    messages = [{"role": "system", "content": "SYSTÈME"}]
    messages += [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"tour {i} " + "y" * 900}
        for i in range(20)
    ]
    messages.append({"role": "user", "content": "dernière question"})
    prompt = build_dsig_prompt(messages)
    assert prompt is not None
    assert len(prompt) <= DSIG_MAX_PROMPT_CHARS
    assert prompt.startswith("SYSTÈME")
    assert "Utilisateur : dernière question" in prompt
    assert "tour 19 " in prompt and "tour 0 " not in prompt


def test_prompt_refused_when_last_message_alone_exceeds_limit():
    messages = [{"role": "system", "content": "S"}, {"role": "user", "content": "z" * DSIG_MAX_PROMPT_CHARS}]
    assert build_dsig_prompt(messages) is None


# ─── Mode par défaut inchangé ─────────────────────────────────────────────────

def test_default_mode_does_not_use_gateway(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER_MODE", "external")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "GLM_API_KEY", "")
    service = GroqService()
    assert service._dsig is None
    result = run(service.chat_completion("Bonjour"))
    assert result["provider"] == "none"


# ─── Configuration : refus de démarrer si dsig_only incomplet ─────────────────

def _settings(**overrides) -> Settings:
    base = {"AI_PROVIDER_MODE": "dsig_only", "DSIG_AI_GATEWAY_URL": URL,
            "DSIG_AI_GATEWAY_KEY": KEY, "DSIG_AI_SYNTHETIC_DATA": True}
    return Settings(**{**base, **overrides})


def test_config_accepts_complete_dsig_only():
    assert _settings().AI_PROVIDER_MODE == "dsig_only"


def test_config_default_is_external(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER_MODE", raising=False)
    assert Settings().AI_PROVIDER_MODE == "external"
    assert Settings(AI_PROVIDER_MODE="External").AI_PROVIDER_MODE == "external"


@pytest.mark.parametrize(("overrides", "message"), [
    ({"DSIG_AI_GATEWAY_URL": ""}, "DSIG_AI_GATEWAY_URL"),
    ({"DSIG_AI_GATEWAY_URL": "ftp://gateway"}, "DSIG_AI_GATEWAY_URL"),
    ({"DSIG_AI_GATEWAY_KEY": ""}, "DSIG_AI_GATEWAY_KEY"),
    ({"DSIG_AI_GATEWAY_KEY": "short"}, "DSIG_AI_GATEWAY_KEY"),
    ({"DSIG_AI_SYNTHETIC_DATA": False}, "DSIG_AI_SYNTHETIC_DATA"),
    ({"AI_PROVIDER_MODE": "groq_then_dsig"}, "AI_PROVIDER_MODE"),
    ({"DSIG_AI_TIMEOUT_SECONDS": 0.5}, "DSIG_AI_TIMEOUT_SECONDS"),
])
def test_config_refuses_incomplete_dsig_only(overrides, message):
    with pytest.raises(ValidationError, match=message):
        _settings(**overrides)


def test_stream_read_timeout_releases_connection(dsig):
    class SlowStream(_Stream):
        async def __aiter__(self):
            yield b'event: delta\ndata: {"text":"Bon"}\n\n'
            raise httpx.ReadTimeout("timeout")

    upstream = SlowStream([])
    gw = _Gateway()
    gw.handler = lambda _request: httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)

    async def collect():
        chunks = dsig(gw)._stream_completion(MESSAGES)
        assert await anext(chunks) == "Bon"
        with pytest.raises(svc_module.DsigGatewayError) as err:
            await anext(chunks)
        assert err.value.reason == "unavailable"

    run(collect())
    assert upstream.closed


# ─── Assistant : le modèle choisit, il ne rédige pas ──────────────────────────

def _streaming(dsig, *parts):
    upstream = _Stream(list(parts))
    gw = _Gateway()
    gw.handler = lambda _request: httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)
    return dsig(gw), upstream


async def _collect(service, received):
    async for chunk in await service.chat_completion("Bonjour", stream=True):
        received.append(chunk)


def test_chat_stream_emits_only_the_written_reply(dsig):
    service, upstream = _streaming(
        dsig, b'event: delta\ndata: {"text":"no"}\n\n', b'event: delta\ndata: {"text":"tes"}\n\n',
        b'event: done\ndata: {"usage":{"completion_tokens":2}}\n\n')
    received = []
    run(_collect(service, received))
    assert received == [CATALOG["notes"][1]]
    assert upstream.closed


@pytest.mark.parametrize("text", [
    "School management assistant for École Test. Respond in French.", "La somme totale est de 1 950 000.", "notes ou bulletins",
])
def test_free_text_from_the_model_is_never_shown(dsig, text):
    gw = _Gateway(200, {"text": text, "usage": {"prompt_tokens": 1, "completion_tokens": 9}})
    assert run(dsig(gw).chat_completion("x"))["content"] == UNSURE_REPLY


def test_chat_stream_too_long_is_not_a_choice(dsig):
    service, upstream = _streaming(
        dsig, b'event: delta\ndata: {"text":"Here is the translation"}\n\n',
        b'event: done\ndata: {"usage":{"completion_tokens":12},"finish_reason":"length"}\n\n')
    received = []
    run(_collect(service, received))
    assert received == [UNSURE_REPLY]
    assert upstream.closed


@pytest.mark.parametrize("terminal,reason", [
    (b"", "unavailable"), (b'event: error\ndata: {"code":"quota_exceeded"}\n\n', "quota"),
])
def test_chat_stream_failure_is_explicit_and_shows_nothing(dsig, terminal, reason):
    service, upstream = _streaming(dsig, b'event: delta\ndata: {"text":"notes"}\n\n', terminal)
    received = []
    with pytest.raises(svc_module.DsigGatewayError) as err:
        run(_collect(service, received))
    assert err.value.reason == reason and received == []
    assert upstream.closed


def test_chat_stream_cancelled_by_the_user_releases_the_gateway(dsig):
    class Waiting(_Stream):
        async def __aiter__(self):
            yield b'event: delta\ndata: {"text":"no"}\n\n'
            await asyncio.sleep(60)

    upstream = Waiting([])
    gw = _Gateway()
    gw.handler = lambda _request: httpx.Response(200, headers={"Content-Type": "text/event-stream"}, stream=upstream)

    async def cancel():
        task = asyncio.create_task(_collect(dsig(gw), []))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(cancel())
    assert upstream.closed


def test_long_message_and_history_fit_the_gateway_limit(dsig):
    gw = _Gateway()
    history = [{"role": "user", "content": "h" * 4000}, {"role": "assistant", "content": "a" * 4000}]
    result = run(dsig(gw).chat_completion("x" * 6200, history=history))
    assert "error" not in result
    assert len(json.loads(gw.requests[0].content)["prompt"]) <= DSIG_MAX_PROMPT_CHARS
