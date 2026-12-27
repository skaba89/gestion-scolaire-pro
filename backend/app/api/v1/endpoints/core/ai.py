"""
AI endpoints for Academy Guinéenne.

Provides Groq-powered chat support and audit analysis.
All endpoints require JWT authentication.
"""

import asyncio
import json
import logging
from contextlib import aclosing
from typing import Any, AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from slowapi import Limiter
from app.core.client_ip import get_client_ip

from app.core.security import get_current_user, require_permission, require_plan, user_has_permission
from app.core.config import settings
from app.services.ai_business_assistant import BUSINESS_MODEL, answer_local
from app.services import capacity
from app.services.groq_service import groq_service, DsigGatewayError

logger = logging.getLogger(__name__)


# FINAL99 V2-016 : un modèle local lent pouvait laisser le flux SSE muet
# jusqu'au délai du socle (120 s), sans aucun octet pour les proxys ni pour le
# client. Tant qu'aucun morceau n'arrive, un commentaire SSE est envoyé à
# chaque intervalle : les clients SSE l'ignorent (src/lib/ai-chat-response.ts
# ne traite que event:/data:), il garde la connexion vivante.
STREAM_HEARTBEAT_SECONDS = 10.0
SSE_HEARTBEAT = ": ping\n\n"


async def _with_heartbeat(chunks: AsyncIterator[str]) -> AsyncIterator[Optional[str]]:
    """Relaye les morceaux de ``chunks`` ; produit ``None`` après chaque
    intervalle sans morceau. Les exceptions du flux amont sont propagées
    telles quelles. La lecture en attente est annulée si le client part."""
    iterator = chunks.__aiter__()
    pending: Optional[asyncio.Future] = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(iterator.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=STREAM_HEARTBEAT_SECONDS)
            if not done:
                yield None
                continue
            task, pending = pending, None
            try:
                chunk = task.result()
            except StopAsyncIteration:
                return
            yield chunk
    finally:
        if pending is not None and not pending.done():
            pending.cancel()
            try:
                await pending
            except (asyncio.CancelledError, StopAsyncIteration):
                pass

router = APIRouter()

# Every call below is paid for out of one shared Groq quota: these caps keep
# the cost of a single request bounded, whatever the caller sends.
MAX_MESSAGE_CHARS = 4000
MAX_HISTORY_MESSAGES = 20
MAX_AUDIT_DATA_BYTES = 50_000
MAX_CONTEXT_CHARS = 2000


def _ai_rate_key(request: Request) -> str:
    """Rate-limit per account, not per IP: a whole school behind one Wi-Fi
    shares a single public IP, so an IP bucket let one pupil exhaust the
    limit for every classmate (and let one account dodge it by switching
    networks). The key is set by the auth dependencies below, which FastAPI
    resolves before slowapi's wrapper runs."""
    return getattr(request.state, "ai_rate_key", None) or get_client_ip(request)


# AI endpoints use external LLM API calls — stricter rate limit to control cost
limiter = Limiter(key_func=_ai_rate_key)


# Décision du propriétaire (2026-12-19, docs/final99/phase6/12_DSIG_AI_GATEWAY.md
# IA-2) : l'assistant est réservé au personnel de l'établissement. Élèves
# (mineurs), parents, anciens élèves et rôles ministériels n'envoient pas de
# texte libre à un fournisseur d'IA. Liste blanche : un rôle nouveau ou inconnu
# est refusé tant qu'il n'est pas ajouté ici explicitement.
AI_CHAT_ROLES = frozenset({
    "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD",
    "TEACHER", "STAFF", "ACCOUNTANT", "SECRETARY",
})


def _chat_user(request: Request, current_user: dict = Depends(get_current_user)) -> dict:
    roles = {str(role).upper() for role in (current_user.get("roles") or [])}
    if not roles & AI_CHAT_ROLES:
        raise HTTPException(status_code=403, detail="Assistant réservé au personnel de l'établissement.")
    request.state.ai_rate_key = f"user:{current_user['id']}"
    return current_user


def _audit_user(
    request: Request,
    current_user: dict = Depends(require_permission("ai:audit")),
) -> dict:
    request.state.ai_rate_key = f"user:{current_user['id']}"
    return current_user


def _bounded_history(items: list[tuple[Any, Any]]) -> Optional[list[dict[str, str]]]:
    """Keep only user/assistant turns (a client-supplied "system" turn would
    override the server prompt), the last MAX_HISTORY_MESSAGES of them, each
    cut to MAX_MESSAGE_CHARS. Truncated rather than rejected: ChatBot.tsx
    resends the whole conversation every turn, so a long chat must keep
    working."""
    kept = [
        {"role": role, "content": content[:MAX_MESSAGE_CHARS]}
        for role, content in items
        if role in ("user", "assistant") and isinstance(content, str) and content
    ]
    return kept[-MAX_HISTORY_MESSAGES:] or None


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: str = Field(..., description="Role du message (user ou assistant)")
    content: str = Field(..., description="Contenu du message")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, description="Message de l'utilisateur")
    history: Optional[list[ChatMessage]] = Field(
        None, description="Historique de conversation pour le contexte"
    )
    stream: bool = Field(False, description="Activer le streaming de la réponse")


class ChatRequestV2(BaseModel):
    """Alternative format used by ChatBot.tsx and useAIStream.ts"""
    messages: Optional[list[dict]] = None
    sessionId: Optional[str] = None
    userContext: Optional[dict] = None
    tenantId: Optional[str] = None
    tenantName: Optional[str] = Field(None, max_length=200)
    userId: Optional[str] = None
    language: Optional[str] = "fr"
    # Chiffres agrégés de la page « Insights IA ». Séparés de la question : collés devant elle, ils
    # faisaient passer toute question (« Bonjour ») pour une demande de statistiques.
    context: Optional[str] = Field(None, max_length=MAX_CONTEXT_CHARS)
    stream: bool = False


class AuditRequest(BaseModel):
    module_description: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Description du module audité (ex: paiements, présences, notes)",
    )
    data: Any = Field(
        ...,
        description="Données à analyser (objet JSON, texte, etc.)",
    )
    stream: bool = Field(False, description="Activer le streaming de la réponse")
    platform_name: Optional[str] = Field(
        None,
        max_length=200,
        description="Nom de l'établissement à utiliser dans les réponses IA (remplace 'Academy Guinéenne')",
    )


def _server_platform_name(current_user: dict) -> str:
    """Nom inséré dans le prompt système : uniquement celui du tenant lu en base
    par get_current_user (IA-3, docs/final99/phase6/12_DSIG_AI_GATEWAY.md).
    `tenantName` / `platform_name` du client restent acceptés pour la
    rétrocompatibilité du contrat, mais ne sont jamais recopiés dans le prompt."""
    return current_user.get("tenant_name") or "Academy Guinéenne"


# `POST /ai/generate/` (retiré le 2026-11-11) renvoyait un résumé et un QCM
# FICTIFS (« Résumé généré par IA pour la leçon … », « Question 1 générée par
# IA? ») que la page e-learning présentait comme du contenu généré. Aucune
# génération réelle n'existe pour les leçons (non enregistrées côté serveur).


async def _require_ai_enabled(current_user: dict = Depends(get_current_user)) -> None:
    """IA coupée par la plateforme pour cette école (page « Capacités et services »)."""
    if tenant_id := current_user.get("tenant_id"):
        await run_in_threadpool(capacity.require_ai_enabled, str(tenant_id))


async def _count_request(current_user: dict) -> None:
    """Juste avant l'appel au fournisseur : ni réponse locale, ni IA non configurée ne sont décomptées."""
    tenant_id = current_user.get("tenant_id")
    if tenant_id and groq_service.provider_kind:
        await run_in_threadpool(capacity.consume_ai_request, str(tenant_id))


@router.post("/chat")
@limiter.limit("20/minute")
async def chat(
    request: Request,
    body: ChatRequest | ChatRequestV2,
    current_user: dict = Depends(_chat_user),
    _plan: dict = Depends(require_plan("standard")),
    _ai: None = Depends(_require_ai_enabled),
):
    """
    Chat support endpoint.

    Accepts two request body formats:
      - V1: {message, history, stream} — original format
      - V2: {messages, sessionId, userContext, ...} — from ChatBot.tsx / useAIStream.ts

    Returns AI-generated responses in French tailored to school management.
    Supports streaming via SSE when `stream=true`.
    """
    # Normalize both formats to the same internal representation
    if isinstance(body, ChatRequestV2) and body.messages:
        # V2 format from ChatBot.tsx / useAIStream.ts
        # Extract last user message as the primary message
        if body.messages[-1].get("role") != "user":
            raise HTTPException(status_code=422, detail="Le dernier message doit venir de l'utilisateur.")
        message = body.messages[-1].get("content")
        # Build history from all messages except the last user message
        history_dicts = _bounded_history([(m.get("role"), m.get("content")) for m in body.messages[:-1]])
        stream = body.stream
    elif isinstance(body, ChatRequest):
        message = body.message
        history_dicts = _bounded_history([(m.role, m.content) for m in body.history or []])
        stream = body.stream
    else:
        # Matched neither format (ChatRequestV2 has only optional fields, so
        # any JSON object lands here) — previously a 500 on `req.stream`.
        raise HTTPException(status_code=422, detail="Requête invalide : 'message' ou 'messages' requis.")

    if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_CHARS:
        raise HTTPException(
            status_code=422,
            detail=f"Message trop long : {MAX_MESSAGE_CHARS} caractères maximum.",
        )

    platform_name = _server_platform_name(current_user)

    logger.info(
        "AI chat request from user_id=%s (stream=%s)",
        current_user.get("id"),
        stream,
    )

    # Voie rapide métier : uniquement règles locales, après tous les
    # contrôles de la route. Aucun historique, accès aux dossiers ou LLM.
    local_answer = answer_local(
        message,
        roles=current_user.get("roles") or [],
        can=lambda permission: user_has_permission(current_user, permission),
        synthetic_enabled=settings.DSIG_AI_SYNTHETIC_DATA,
    )
    if local_answer is not None:
        if not stream:
            return {
                "response": local_answer,
                "conversation_id": None,
                "model": BUSINESS_MODEL,
                "tokens": {"prompt": 0, "completion": 0, "total": 0},
            }

        async def local_events():
            # Une réponse calculée localement est disponible immédiatement.
            # Pas de simulation de génération token par token.
            if isinstance(body, ChatRequestV2):
                yield f"event: delta\ndata: {json.dumps({'text': local_answer}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps({'model': BUSINESS_MODEL})}\n\n"
            else:
                yield f"data: {local_answer}\n\n"
                yield "data: [DONE]\n\n"

        return StreamingResponse(
            local_events(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-store, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    # Après la voie locale, qui ne juge que la question : le contexte ne sert qu'au fournisseur.
    context = body.context.strip() if isinstance(body, ChatRequestV2) and body.context else ""
    if context:
        message = f"{context}\n\nQuestion: {message}"

    await _count_request(current_user)

    if stream:
        chunks = await groq_service.chat_completion(
            message=message,
            history=history_dicts,
            stream=True,
            platform_name=platform_name,
        )

        typed_sse = isinstance(body, ChatRequestV2)

        def frame(event: str, payload: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        async def event_generator():
            try:
                # Fermeture dans l'ordre inverse : le battement (et sa lecture
                # en attente) d'abord, puis le flux amont.
                async with aclosing(chunks) as active, aclosing(_with_heartbeat(active)) as beats:
                    async for chunk in beats:
                        if chunk is None:
                            yield SSE_HEARTBEAT
                            continue
                        if typed_sse:
                            yield frame("delta", {"text": chunk})
                        else:
                            yield "".join(f"data: {line}\n" for line in chunk.split("\n")) + "\n"
                yield frame("done", {}) if typed_sse else "data: [DONE]\n\n"
            except DsigGatewayError as exc:
                yield frame("error", {"message": exc.user_message}) if typed_sse else f"data: {exc.user_message}\n\n"
            except Exception:
                # Ne journaliser ni texte utilisateur ni détail fournisseur.
                logger.warning("Flux IA interrompu")
                message = "Erreur de streaming : réponse interrompue, veuillez réessayer."
                yield frame("error", {"message": message}) if typed_sse else f"data: {message}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-store, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    result = await groq_service.chat_completion(
        message=message,
        history=history_dicts,
        stream=False,
        platform_name=platform_name,
    )
    # Wrap backend response in frontend-expected format
    return {
        "response": result.get("content", ""),
        "conversation_id": None,
        "model": result.get("model"),
        "tokens": result.get("tokens"),
    }


@router.post("/audit")
@limiter.limit("10/minute")
async def audit(
    request: Request,
    req: AuditRequest,
    current_user: dict = Depends(_audit_user),
    _plan: dict = Depends(require_plan("standard")),
    _ai: None = Depends(_require_ai_enabled),
):
    """
    Audit analysis endpoint.

    Accepts a module description and data payload, returns a structured
    audit report in French. Supports streaming via SSE when `stream=true`.
    Restricted to establishment management (ai:audit).
    """
    data_size = len(json.dumps(req.data, default=str, ensure_ascii=False).encode())
    if data_size > MAX_AUDIT_DATA_BYTES:
        raise HTTPException(
            status_code=422,
            detail=f"Données trop volumineuses : {MAX_AUDIT_DATA_BYTES // 1000} Ko maximum.",
        )
    # Determine platform name for branded audit responses
    platform_name = _server_platform_name(current_user)

    logger.info(
        "AI audit request from user_id=%s module=%s platform=%s (stream=%s)",
        current_user.get("id"),
        req.module_description,
        platform_name,
        req.stream,
    )

    await _count_request(current_user)

    if req.stream:
        chunks = await groq_service.audit_analysis(
            module_description=req.module_description,
            data=req.data,
            stream=True,
            platform_name=platform_name,
        )

        async def event_generator():
            try:
                # Fermeture dans l'ordre inverse : le battement (et sa lecture
                # en attente) d'abord, puis le flux amont.
                async with aclosing(chunks) as active, aclosing(_with_heartbeat(active)) as beats:
                    async for chunk in beats:
                        if chunk is None:
                            yield SSE_HEARTBEAT
                            continue
                        yield "".join(f"data: {line}\n" for line in chunk.split("\n")) + "\n"
                yield "data: [DONE]\n\n"
            except DsigGatewayError as exc:
                yield f"data: {exc.user_message}\n\n"
            except Exception:
                logger.warning("Flux d'audit IA interrompu")
                yield "data: ❌ Erreur de streaming : réponse interrompue, veuillez réessayer.\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    result = await groq_service.audit_analysis(
        module_description=req.module_description,
        data=req.data,
        stream=False,
        platform_name=platform_name,
    )
    # Wrap backend response in frontend-expected format
    return {
        "analysis": result.get("content", ""),
        "recommendations": None,
        "score": None,
        "model": result.get("model"),
        "tokens": result.get("tokens"),
    }
