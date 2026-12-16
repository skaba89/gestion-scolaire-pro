"""IA indisponible : l'utilisateur reçoit un message clair, sans détail de configuration.

Constat FINAL99 phase 3 (V16, 2026-12-15) : sur une instance sans fournisseur
d'IA, un parent recevait « Veuillez configurer GROQ_API_KEY, OPENROUTER_API_KEY… ».
Le détail technique doit rester dans les journaux du serveur.
"""
import asyncio
import logging

from app.core.config import settings
from app.services.groq_service import AI_UNAVAILABLE_MESSAGE, GroqService

_CONFIG_NAMES = ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "GLM_API_KEY", "DSIG_AI")


def _service_without_provider(monkeypatch) -> GroqService:
    monkeypatch.setattr(settings, "AI_PROVIDER_MODE", "external")
    for name in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "GLM_API_KEY"):
        monkeypatch.setattr(settings, name, "")
    service = GroqService()
    assert not service._is_available()
    return service


def test_full_completion_hides_configuration_from_user(monkeypatch, caplog):
    service = _service_without_provider(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="app.services.groq_service"):
        result = asyncio.run(service.chat_completion("Bonjour"))
    assert result["provider"] == "none"
    assert result["content"] == AI_UNAVAILABLE_MESSAGE
    assert not any(n in result["content"] for n in _CONFIG_NAMES)
    assert "GROQ_API_KEY" in caplog.text  # le détail reste côté serveur


def test_stream_hides_configuration_from_user(monkeypatch, caplog):
    service = _service_without_provider(monkeypatch)

    async def collect():
        return [chunk async for chunk in service._stream_completion([{"role": "user", "content": "Bonjour"}])]

    with caplog.at_level(logging.WARNING, logger="app.services.groq_service"):
        chunks = asyncio.run(collect())
    text = "".join(chunks)
    assert text == AI_UNAVAILABLE_MESSAGE
    assert not any(n in text for n in _CONFIG_NAMES)
    assert "GROQ_API_KEY" in caplog.text
