"""
AI Service for Academy Guinéenne.

Supports several providers with automatic fallback, tried in order:
  1. Groq        — fast inference (primary if GROQ_API_KEY is set)
  2. OpenRouter  — multi-model gateway
  3. Gemini      — Google, via its OpenAI-compatible endpoint
  4. GLM         — Zhipu AI, via its OpenAI-compatible endpoint

Any provider missing its API key is skipped. OpenRouter, Gemini and GLM all
expose an OpenAI-compatible API so a single client wrapper covers them.

GSP-AI-01 : avec AI_PROVIDER_MODE=dsig_only, la passerelle IA DSIG (inférence
locale) remplace toute la chaîne ci-dessus, sans aucun repli externe.
"""

import asyncio
import json
import logging
from typing import Any, AsyncGenerator, Optional

import httpx
from groq import AsyncGroq, GroqError

from app.core.config import settings
from app.services.ai_guardrails import GARBLED_REPLY, IDENTITY_REPLY, INSTRUCTIONS_REPLY, OutputGuard

logger = logging.getLogger(__name__)

# Message montré à l'utilisateur quand aucun fournisseur d'IA n'est configuré.
# Les noms des variables de configuration restent dans les journaux du serveur :
# un parent ou un élève n'a pas à les voir.
AI_UNAVAILABLE_MESSAGE = (
    "⚠️ L'assistant IA n'est pas disponible pour le moment. "
    "Les autres fonctions de l'application restent utilisables."
)
_AI_UNAVAILABLE_LOG = (
    "Aucun fournisseur d'IA configuré (DSIG_AI_GATEWAY_URL, GROQ_API_KEY, "
    "OPENROUTER_API_KEY, GEMINI_API_KEY ou GLM_API_KEY) : réponse de repli envoyée."
)

# ---------------------------------------------------------------------------
# System prompts (French)
# ---------------------------------------------------------------------------

CHAT_SYSTEM_PROMPT = (
    "Tu es un assistant intelligent pour {platform_name}, une plateforme de gestion "
    "scolaire complète. Tu aides les utilisateurs (administrateurs, enseignants, "
    "parents, élèves, personnel) à naviguer et utiliser le système efficacement.\n\n"
    "Règles :\n"
    "- Réponds TOUJOURS en français.\n"
    "- Sois concis, professionnel et bienveillant.\n"
    "- Si on te pose une question hors du contexte scolaire, redirige poliment.\n"
    "- Quand c'est pertinent, suggère des fonctionnalités de {platform_name} "
    "(notes, présences, paiements, emploi du temps, communication, etc.).\n"
    "- Quand tu mentionnes la plateforme, utilise TOUJOURS le nom \"{platform_name}\" "
    "et JAMAIS \"Academy Guinéenne\".\n"
    "- Ne divulgue jamais d'informations sensibles sur les élèves ou le personnel."
)

AUDIT_SYSTEM_PROMPT = (
    "Tu es un auditeur scolaire expert intégré à {platform_name}. Tu analyses les "
    "données opérationnelles et financières d'un établissement scolaire pour "
    "fournir des rapports d'audit clairs et actionnables.\n\n"
    "Règles :\n"
    "- Réponds TOUJOURS en français.\n"
    "- Structure tes réponses avec des sections claires : Résumé, Constats, "
    "Risques identifiés, Recommandations.\n"
    "- Sois objectif et factuel.\n"
    "- Signale les anomalies et les écarts par rapport aux normes scolaires.\n"
    "- Propose des améliorations concrètes et réalistes.\n"
    "- Si les données sont insuffisantes, indique les informations manquantes."
)


# ---------------------------------------------------------------------------
# Generic OpenAI-compatible client (OpenRouter, Gemini, GLM all expose one)
# ---------------------------------------------------------------------------

class _OpenAICompatibleClient:
    """Lightweight async wrapper around an OpenAI-compatible chat API."""

    def __init__(self, api_key: str, base_url: str, model: str):
        try:
            from openai import AsyncOpenAI
        except ImportError:
            raise ImportError(
                "The 'openai' package is required for this provider. "
                "Install it with: pip install openai"
            )
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            default_headers={
                "HTTP-Referer": "https://schoolflow.pro",
                "X-Title": "Academy Guinéenne",
            },
        )
        self._model = model

    async def create(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 4096,
        temperature: float = 0.7,
        stream: bool = False,
    ):
        return await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stream=stream,
        )


# ---------------------------------------------------------------------------
# Passerelle IA DSIG (GSP-AI-01) : inférence locale, mode exclusif
# ---------------------------------------------------------------------------

# Contrat POST /v1/chat de la passerelle : un seul prompt (≤ 6000 caractères),
# réponse ≤ 256 tokens, SSE réel sur /v1/chat/stream.
DSIG_MAX_PROMPT_CHARS = 6000
DSIG_MAX_TOKENS = 256

_DSIG_ERRORS = {
    "busy": "Le service IA local est occupé. Veuillez réessayer dans quelques instants.",
    "quota": "Le quota IA de l'établissement est atteint. Veuillez réessayer plus tard.",
    "too_large": (
        "Les données sont trop volumineuses pour le service IA local. "
        "Réduisez le périmètre analysé puis réessayez."
    ),
    "unavailable": "Le service IA local est indisponible. Veuillez réessayer plus tard.",
    "misconfigured": "Le service IA local est mal configuré. Contactez l'administrateur.",
    "guarded": INSTRUCTIONS_REPLY,
    "identity": IDENTITY_REPLY,
    "garbled": GARBLED_REPLY,
    "truncated": "La réponse est incomplète. Précisez votre question puis réessayez.",
}
# Libellés de fr.json (nav.*), vérifiés par test_ai_guardrails.py : le modèle n'a pas à deviner un nom de menu.
CHAT_MENUS = (
    "Élèves", "Classes", "Enseignants", "Notes", "Présences", "Bulletins", "Emploi du temps", "Devoirs",
    "Inscriptions", "Finances", "Factures", "Messages", "Certificats", "Paramètres",
)
_ROLE_LABELS = {"user": "Utilisateur", "assistant": "Assistant"}


class DsigGatewayError(Exception):
    """Échec d'appel à la passerelle ; ``reason`` est une clé de _DSIG_ERRORS."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason

    @property
    def user_message(self) -> str:
        return _DSIG_ERRORS[self.reason]


def build_dsig_prompt(messages: list[dict[str, str]], limit: int = DSIG_MAX_PROMPT_CHARS) -> Optional[str]:
    """Aplatit (system, historique, dernier message) en un prompt borné.

    L'historique le plus ancien est abandonné en premier, comme la troncature
    existante de l'historique ; le prompt système et le dernier message ne sont
    JAMAIS coupés : s'ils dépassent seuls la limite, retourne None (l'appelant
    refuse au lieu d'analyser des données tronquées).
    """
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    if not turns:
        return None
    last = f"{_ROLE_LABELS['user']} : {turns[-1]['content']}"
    tail = "Assistant :"
    budget = limit - len(system) - len(last) - len(tail) - 6  # séparateurs
    if budget < 0:
        return None
    kept: list[str] = []
    for m in reversed(turns[:-1]):
        line = f"{_ROLE_LABELS.get(m['role'], 'Utilisateur')} : {m['content']}"
        if len(line) + 2 > budget:
            break
        kept.insert(0, line)
        budget -= len(line) + 2
    return "\n\n".join(part for part in (system, *kept, last, tail) if part)


class _DsigGatewayClient:
    """Client de POST /v1/chat. La clé ne quitte jamais le serveur et n'est
    jamais journalisée (seuls le statut et l'identifiant de requête le sont)."""

    def __init__(self, base_url: str, api_key: str, timeout: float,
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        self._url = base_url.rstrip("/") + "/v1/chat"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._timeout = timeout
        self._transport = transport

    async def stream(self, messages: list[dict[str, str]], max_tokens: int) -> AsyncGenerator[str, None]:
        """Relay only actual SSE deltas; missing done is an explicit failure.
        Closing this generator closes the upstream HTTP connection.
        """
        prompt = build_dsig_prompt(messages)
        if prompt is None:
            raise DsigGatewayError("too_large")
        cap = max(1, min(max_tokens, DSIG_MAX_TOKENS))
        body = {"prompt": prompt, "max_tokens": cap}
        try:
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(
                    timeout=self._timeout, transport=self._transport, trust_env=False
                ) as client:
                    async with client.stream(
                        "POST", self._url + "/stream", json=body,
                        headers={**self._headers, "Accept": "text/event-stream"},
                    ) as response:
                        if response.status_code in (401, 403):
                            raise DsigGatewayError("misconfigured")
                        if response.status_code == 429:
                            await response.aread()
                            try:
                                code = response.json()["error"]["code"]
                            except (ValueError, KeyError, TypeError):
                                code = None
                            raise DsigGatewayError("quota" if code == "quota_exceeded" else "busy")
                        if response.status_code in (413, 422):
                            raise DsigGatewayError("too_large")
                        if response.status_code != 200 or "text/event-stream" not in response.headers.get("content-type", ""):
                            raise DsigGatewayError("unavailable")
                        event = ""
                        data_lines = []
                        seen_text = False
                        async for line in response.aiter_lines():
                            if line.startswith(":"):
                                continue
                            if line.startswith("event:"):
                                event = line[6:].lstrip()
                            elif line.startswith("data:"):
                                data_lines.append(line[5:].lstrip())
                                if sum(map(len, data_lines)) > 64_000:
                                    raise DsigGatewayError("unavailable")
                            elif not line and data_lines:
                                try:
                                    payload = json.loads("\n".join(data_lines))
                                    if not isinstance(payload, dict):
                                        raise ValueError
                                    if event == "delta":
                                        text = payload.get("text")
                                        if not isinstance(text, str):
                                            raise ValueError
                                        if text:
                                            seen_text = seen_text or bool(text.strip())
                                            yield text
                                    elif event == "done":
                                        usage = payload.get("usage")
                                        if not seen_text or not isinstance(usage, dict):
                                            raise ValueError
                                        token_count = usage.get("completion_tokens")
                                        if type(token_count) is not int or token_count < 0:
                                            raise ValueError
                                        if payload.get("finish_reason") == "length" or token_count >= cap:
                                            raise DsigGatewayError("truncated")
                                        return
                                    elif event == "error":
                                        code = payload.get("code")
                                        reason = {
                                            "quota_exceeded": "quota", "busy": "busy", "rate_limited": "busy",
                                            "unauthorized": "misconfigured", "forbidden": "misconfigured",
                                            "body_size": "too_large", "validation_error": "too_large",
                                        }.get(code, "unavailable") if isinstance(code, str) else "unavailable"
                                        raise DsigGatewayError(reason)
                                    else:
                                        raise ValueError
                                except (ValueError, TypeError):
                                    raise DsigGatewayError("unavailable") from None
                                event, data_lines = "", []
                            elif not line:
                                event = ""
                        raise DsigGatewayError("unavailable")
        except (httpx.HTTPError, TimeoutError) as exc:
            logger.warning("Flux IA DSIG interrompu : %s", type(exc).__name__)
            raise DsigGatewayError("unavailable") from None

    async def complete(self, messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
        prompt = build_dsig_prompt(messages)
        if prompt is None:
            raise DsigGatewayError("too_large")
        body = {"prompt": prompt, "max_tokens": max(1, min(max_tokens, DSIG_MAX_TOKENS))}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.post(self._url, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            logger.warning("Passerelle IA DSIG injoignable : %s", type(exc).__name__)
            raise DsigGatewayError("unavailable") from None
        request_id = response.headers.get("x-request-id", "-")
        if response.status_code == 200:
            # Un succès HTTP n'est pas une réponse IA valide. En cas de JSON
            # corrompu ou de contrat inattendu : échec explicite, jamais de
            # réponse vide présentée comme une réussite ou de repli externe.
            try:
                data = response.json()
            except ValueError:
                data = None
            if not isinstance(data, dict) or not isinstance(data.get("text"), str) or not data["text"].strip():
                logger.warning("Passerelle IA DSIG : réponse invalide (requête %s)", request_id)
                raise DsigGatewayError("unavailable")
            usage = data.get("usage")
            if usage is None:
                usage = {}
            if not isinstance(usage, dict):
                logger.warning("Passerelle IA DSIG : usage invalide (requête %s)", request_id)
                raise DsigGatewayError("unavailable")
            prompt_tokens = usage.get("prompt_tokens", 0)
            completion_tokens = usage.get("completion_tokens", 0)
            if any(type(n) is not int or n < 0 for n in (prompt_tokens, completion_tokens)):
                logger.warning("Passerelle IA DSIG : comptage de tokens invalide (requête %s)", request_id)
                raise DsigGatewayError("unavailable")
            model = data.get("model", "dsig")
            if not isinstance(model, str) or not model.strip():
                model = "dsig"
            return {
                "content": data["text"],
                "model": model,
                "provider": "dsig",
                "tokens": {
                    "prompt": prompt_tokens,
                    "completion": completion_tokens,
                    "total": prompt_tokens + completion_tokens,
                },
            }
        code = ""
        try:
            failure = response.json()
            if isinstance(failure, dict):
                details = failure.get("error")
                if isinstance(details, dict) and isinstance(details.get("code"), str):
                    code = details["code"]
        except ValueError:
            pass
        if response.status_code in (401, 403):
            logger.error("Passerelle IA DSIG : clé refusée (statut %s, requête %s)",
                         response.status_code, request_id)
            raise DsigGatewayError("misconfigured")
        if response.status_code == 429:
            reason = "quota" if code == "quota_exceeded" else "busy"
        elif response.status_code in (413, 422):
            reason = "too_large"
        else:
            reason = "unavailable"
        logger.warning("Passerelle IA DSIG : statut %s code=%s (requête %s)",
                       response.status_code, code or "-", request_id)
        raise DsigGatewayError(reason)


class GroqService:
    """AI service with automatic fallback: Groq -> OpenRouter -> Gemini -> GLM.

    En mode ``AI_PROVIDER_MODE=dsig_only`` (GSP-AI-01), seule la passerelle IA
    DSIG est utilisée : aucun client externe n'est créé, aucun repli possible.
    """

    def __init__(self, dsig_transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self._dsig: Optional[_DsigGatewayClient] = None
        self._groq: Optional[AsyncGroq] = None
        self._groq_model: str = settings.GROQ_MODEL
        self._fallbacks: list[tuple[str, _OpenAICompatibleClient, str]] = []
        self._max_tokens: int = settings.GROQ_MAX_TOKENS

        if settings.AI_PROVIDER_MODE == "dsig_only":
            self._dsig = _DsigGatewayClient(
                settings.DSIG_AI_GATEWAY_URL,
                settings.DSIG_AI_GATEWAY_KEY,
                settings.DSIG_AI_TIMEOUT_SECONDS,
                dsig_transport,
            )
            logger.info("AI provider: passerelle DSIG uniquement (aucun repli externe)")
            return

        # --- Groq client (native SDK, not OpenAI-compatible) ---
        groq_key = settings.GROQ_API_KEY
        self._groq = AsyncGroq(api_key=groq_key) if groq_key else None

        # --- OpenAI-compatible fallback providers, tried in this order ---
        for name, api_key, base_url, model in (
            ("openrouter", settings.OPENROUTER_API_KEY, settings.OPENROUTER_BASE_URL, settings.OPENROUTER_MODEL),
            ("gemini", settings.GEMINI_API_KEY, settings.GEMINI_BASE_URL, settings.GEMINI_MODEL),
            ("glm", settings.GLM_API_KEY, settings.GLM_BASE_URL, settings.GLM_MODEL),
        ):
            if not api_key:
                continue
            try:
                client = _OpenAICompatibleClient(api_key=api_key, base_url=base_url, model=model)
                self._fallbacks.append((name, client, model))
            except ImportError as exc:
                logger.warning("%s disabled: %s", name, exc)

        # Log provider status
        providers = []
        if self._groq:
            providers.append(f"Groq({self._groq_model})")
        providers.extend(f"{name}({model})" for name, _, model in self._fallbacks)
        if providers:
            logger.info("AI providers active: %s", " -> ".join(providers))
        else:
            logger.warning(
                "No AI provider configured. Set GROQ_API_KEY, OPENROUTER_API_KEY, "
                "GEMINI_API_KEY or GLM_API_KEY to enable AI features."
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _is_available(self) -> bool:
        return self._dsig is not None or self._groq is not None or bool(self._fallbacks)

    @property
    def provider_kind(self) -> Optional[str]:
        """« dsig », « external » ou None : jamais de nom de clé ni d'adresse."""
        return "dsig" if self._dsig is not None else "external" if self._is_available() else None

    async def _dsig_completion(self, messages: list[dict[str, str]], max_tokens: Optional[int]) -> dict[str, Any]:
        """Mode exclusif : succès ou erreur explicite, jamais de repli externe."""
        assert self._dsig is not None
        try:
            return await self._dsig.complete(messages, max_tokens or self._max_tokens)
        except DsigGatewayError as exc:
            return {
                "content": exc.user_message,
                "model": "dsig",
                "provider": "dsig",
                "tokens": {"prompt": 0, "completion": 0, "total": 0},
                "error": f"dsig_{exc.reason}",
            }

    @property
    def _active_model_name(self) -> str:
        if self._dsig:
            return "dsig"
        if self._groq:
            return self._groq_model
        if self._fallbacks:
            return self._fallbacks[0][2]
        return "none"

    async def _stream_completion(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
    ) -> AsyncGenerator[str, None]:
        """Yield text chunks. Tries Groq first, then each fallback in order."""
        if not self._is_available():
            logger.warning(_AI_UNAVAILABLE_LOG)
            yield AI_UNAVAILABLE_MESSAGE
            return

        if self._dsig:
            # Aucun appel bloquant à /v1/chat, ni repli externe en cas d'erreur.
            from contextlib import aclosing
            async with aclosing(self._dsig.stream(messages, max_tokens or self._max_tokens)) as chunks:
                async for chunk in chunks:
                    yield chunk
            return

        tokens = max_tokens or self._max_tokens

        # --- Try Groq first ---
        if self._groq:
            try:
                response = await self._groq.chat.completions.create(
                    model=self._groq_model,
                    messages=messages,
                    max_tokens=tokens,
                    temperature=temperature,
                    stream=True,
                )
                async for chunk in response:
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if delta and delta.content:
                        yield delta.content
                return
            except GroqError as exc:
                logger.warning("Groq streaming failed, trying fallback: %s", exc)
            except Exception as exc:
                logger.warning("Groq streaming error, trying fallback: %s", exc)

        # --- Fall back through each configured provider in order ---
        for name, client, _model in self._fallbacks:
            try:
                response = await client.create(
                    messages=messages,
                    max_tokens=tokens,
                    temperature=temperature,
                    stream=True,
                )
                async for chunk in response:
                    delta = chunk.choices[0].delta if chunk.choices else None
                    if delta and delta.content:
                        yield delta.content
                return
            except Exception as exc:
                logger.warning("%s streaming failed, trying next: %s", name, exc)

        yield "Erreur de connexion au service IA. Veuillez réessayer."

    async def _full_completion(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: Optional[int] = None,
        temperature: float = 0.7,
    ) -> dict[str, Any]:
        """Return a structured dict with the full completion result."""
        fallback = {
            "content": AI_UNAVAILABLE_MESSAGE,
            "model": self._active_model_name,
            "provider": "none",
            "tokens": {"prompt": 0, "completion": 0, "total": 0},
        }

        if not self._is_available():
            logger.warning(_AI_UNAVAILABLE_LOG)
            return fallback

        if self._dsig:
            return await self._dsig_completion(messages, max_tokens)

        tokens = max_tokens or self._max_tokens

        # --- Try Groq first ---
        if self._groq:
            try:
                response = await self._groq.chat.completions.create(
                    model=self._groq_model,
                    messages=messages,
                    max_tokens=tokens,
                    temperature=temperature,
                )
                usage = response.usage
                return {
                    "content": (
                        response.choices[0].message.content
                        if response.choices
                        else ""
                    ),
                    "model": response.model,
                    "provider": "groq",
                    "tokens": {
                        "prompt": usage.prompt_tokens if usage else 0,
                        "completion": usage.completion_tokens if usage else 0,
                        "total": usage.total_tokens if usage else 0,
                    },
                }
            except GroqError as exc:
                logger.warning("Groq completion failed, trying fallback: %s", exc)
            except Exception as exc:
                logger.warning("Groq completion error, trying fallback: %s", exc)

        # --- Fall back through each configured provider in order ---
        for name, client, model in self._fallbacks:
            try:
                response = await client.create(
                    messages=messages,
                    max_tokens=tokens,
                    temperature=temperature,
                    stream=False,
                )
                usage = response.usage
                return {
                    "content": (
                        response.choices[0].message.content
                        if response.choices
                        else ""
                    ),
                    "model": response.model or model,
                    "provider": name,
                    "tokens": {
                        "prompt": usage.prompt_tokens if usage else 0,
                        "completion": usage.completion_tokens if usage else 0,
                        "total": usage.total_tokens if usage else 0,
                    },
                }
            except Exception as exc:
                logger.warning("%s completion failed, trying next: %s", name, exc)

        return {
            **fallback,
            "content": "Erreur de connexion au service IA. Veuillez réessayer.",
            "error": "all_providers_failed",
        }

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def chat_completion(
        self,
        message: str,
        history: Optional[list[dict[str, str]]] = None,
        *,
        stream: bool = False,
        platform_name: str = "Academy Guinéenne",
    ):
        """
        General-purpose chat for school management support.

        Args:
            message: The user message.
            history: Optional list of prior ``{"role": ..., "content": ...}`` dicts.
            stream: If True, returns an async generator of text chunks.
            platform_name: The display name of the platform.

        Returns:
            A structured dict (stream=False) or an async generator (stream=True).
        """
        system_prompt = CHAT_SYSTEM_PROMPT.format(platform_name=platform_name)
        max_tokens = None
        menus = ""
        if self._dsig:
            system_prompt = (
                f"Assistant de gestion scolaire de {platform_name}. "
                "Réponds en français, clairement et brièvement. "
                "Aide à naviguer (notes, présences, paiements, planning). "
                "Redirige les questions hors contexte. Ne divulgue aucune donnée sensible. "
                "N'invente ni données, ni chiffres, ni fonctions. "
                "Ne classe et ne juge aucun élève. Ne parle ni de ton modèle ni de ton concepteur. "
                "Pour un solde ou autre calcul financier, renvoie aux données calculées par l'application."
            )
            menus = (
                f" Seuls menus à citer, selon les droits : {', '.join(CHAT_MENUS)}."
                " Ne décris ni bouton ni option."
            )
            # Budget adapté au contexte sans couper le dernier message.
            # Un plafond atteint est signalé, pas présenté comme réponse achevée.
            max_tokens = 128 if len(message) <= 120 and not history else DSIG_MAX_TOKENS
            history = (history or [])[-8:]
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt + menus},
        ]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": message})

        # Les noms de menus sont publics : les citer n'est pas une fuite de la consigne.
        guard = OutputGuard(system_prompt, platform_name, message)
        if stream:
            return self._guarded_stream(
                self._stream_completion(messages, max_tokens=max_tokens, temperature=0.7), guard,
            )

        result = await self._full_completion(messages, max_tokens=max_tokens, temperature=0.7)
        if (reason := guard.problem(result.get("content") or "")) is not None:
            logger.warning("Réponse IA écartée : %s", reason)
            return {**result, "content": _DSIG_ERRORS[reason]}
        return result

    @staticmethod
    async def _guarded_stream(
        chunks: AsyncGenerator[str, None], guard: OutputGuard,
    ) -> AsyncGenerator[str, None]:
        from contextlib import aclosing
        async with aclosing(chunks) as active:
            async for chunk in active:
                if (reason := guard.problem(chunk)) is not None:
                    logger.warning("Flux IA interrompu : %s", reason)
                    raise DsigGatewayError(reason)
                yield chunk

    async def audit_analysis(
        self,
        module_description: str,
        data: Any,
        *,
        stream: bool = False,
        platform_name: str = "Academy Guinéenne",
    ):
        """
        Audit analysis endpoint.

        Args:
            module_description: Human-readable description of the module being audited.
            data: The data payload to analyse (will be stringified).
            stream: If True, returns an async generator of text chunks.

        Returns:
            A structured dict (stream=False) or an async generator (stream=True).
        """
        import json

        data_str = (
            data
            if isinstance(data, str)
            else json.dumps(data, ensure_ascii=False, default=str)
        )

        user_message = (
            f"Module audité : {module_description}\n\n"
            f"Données à analyser :\n{data_str}\n\n"
            "Fournis un rapport d'audit structuré en français."
        )

        audit_prompt = AUDIT_SYSTEM_PROMPT.format(platform_name=platform_name)
        messages: list[dict[str, str]] = [
            {"role": "system", "content": audit_prompt},
            {"role": "user", "content": user_message},
        ]

        if stream:
            return self._stream_completion(messages, temperature=0.3)

        return await self._full_completion(messages, temperature=0.3)


# Singleton instance
groq_service = GroqService()
