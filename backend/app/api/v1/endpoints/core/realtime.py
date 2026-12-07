import asyncio
import logging
import jwt
from fastapi import HTTPException

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from fastapi.concurrency import run_in_threadpool
from app.core.cache import redis_client
from app.core.config import settings
from app.core.security import _evaluate_revocation, is_restricted_token

logger = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws/{tenant_id}/{user_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    tenant_id: str,
    user_id: str,
    token: str = Query(None),
):
    """Authenticated WebSocket endpoint.

    SECURITY: Requires a valid JWT token as a query parameter.
    The token must belong to the user_id in the URL path AND match the tenant_id.
    """
    # 1. Verify JWT token before accepting the connection
    if not token:
        await websocket.close(code=4001, reason="Authentication required: token query param missing")
        return

    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            audience="schoolflow-api",
            issuer="schoolflow-pro",
        )
    except jwt.ExpiredSignatureError:
        await websocket.close(code=4001, reason="Token expired")
        return
    except jwt.InvalidTokenError:
        await websocket.close(code=4001, reason="Invalid token")
        return

    # SECURITY (national-readiness audit, 2026-09, P1-5 follow-up): a
    # mfa_pending token (see app/core/security.py verify_token()) proves
    # only a correct password, not a completed second factor — it must
    # never authenticate anything beyond POST /mfa/login/verify/ (same for a
    # mfa_setup token — see RESTRICTED_TOKEN_CLAIMS).
    if is_restricted_token(payload):
        await websocket.close(code=4003, reason="MFA verification required")
        return

    # 2. Verify the token belongs to the claimed user and tenant
    token_sub = payload.get("sub")
    token_tenant = payload.get("tenant_id")

    if token_sub != user_id:
        logger.warning("WebSocket auth failed: token sub=%s != path user_id=%s", token_sub, user_id)
        await websocket.close(code=4003, reason="Token does not match user")
        return

    # SECURITY (institutional-readiness audit, 2026-09, 8th sweep): this
    # endpoint used to trust the JWT's own "roles" claim and skip every
    # revocation check get_current_user() enforces on every REST route
    # (blacklist, logout-all token-version, is_active, and re-reading
    # roles from the DB rather than the token — see the matching comments
    # in core/security.py::get_current_user for why each of those exists).
    # A still-unexpired token from a deactivated account, a logged-out
    # session, or a role since revoked in the DB kept authenticating here
    # with none of those checks applied.
    try:
        await _evaluate_revocation(token_sub, payload.get("jti"), payload.get("tv", 0), payload.get("sid"))
    except HTTPException:
        await websocket.close(code=4001, reason="Token has been revoked")
        return

    identity = await run_in_threadpool(_load_socket_identity, token_sub, token_tenant)
    if identity is None:
        await websocket.close(code=4001, reason="Account inactive")
        return
    db_roles, cycle_restricted = identity

    # For SUPER_ADMIN, allow cross-tenant access via X-Tenant-ID logic.
    # db_roles (not the token's roles claim) so a revoked SUPER_ADMIN role
    # loses cross-tenant access on the very next connection attempt.
    if token_tenant != tenant_id and "SUPER_ADMIN" not in db_roles:
        logger.warning("WebSocket auth failed: token tenant=%s != path tenant_id=%s", token_tenant, tenant_id)
        await websocket.close(code=4003, reason="Token does not match tenant")
        return

    if cycle_restricted:
        logger.warning("WebSocket refusée : compte restreint par cycle (user=%s)", user_id)
        await websocket.close(code=4003, reason="Cycle scope restriction")
        return

    # 3. Accept the connection — authentication passed
    await websocket.accept()
    pubsub = await redis_client.subscribe(f"tenant:{tenant_id}")

    try:
        await _relay_tenant_events(websocket, pubsub, tenant_id=tenant_id, user_id=user_id)
    finally:
        try:
            await pubsub.unsubscribe(f"tenant:{tenant_id}")
            await pubsub.aclose()
        except Exception as exc:
            logger.warning("WebSocket: Redis unsubscribe failed (tenant=%s): %s", tenant_id, exc)


def _load_socket_identity(token_sub: str, token_tenant: str | None) -> tuple[list[str], bool] | None:
    """Relit en base le compte d'une socket : None si absent ou inactif,
    sinon (rôles en base, restriction par cycle).

    DB-POOL-DEADLOCK-01 (suite, 2026-12-07) : ce bloc s'exécutait directement
    dans le gestionnaire async ; l'attente d'une connexion du pool et chaque
    requête SQL gelaient la boucle d'événements de tout le worker. Il tourne
    désormais dans le pool de threads (run_in_threadpool), sur le pool
    d'authentification dédié, comme get_current_user : il n'attend jamais le
    pool principal. Même URL, donc même rôle runtime NOBYPASSRLS et même RLS.
    """
    from app.core.cycle_scope import allowed_cycle_ids, needs_cycle_lookup
    from app.core.database import AuthSessionLocal, resolve_authenticated_user_row, switch_tenant_context
    from app.models.user_role import UserRole

    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # TenantMiddleware (BaseHTTPMiddleware) never runs for a WebSocket
    # connection, so nothing positions app.current_tenant_id here the way
    # it does for an HTTP request — this session's RLS context must be set
    # explicitly. resolve_authenticated_user_row() positions it from
    # token_tenant (this token's own tenant_id claim, signed and set at login
    # from the DB - never client-suppliable) and falls back to "no tenant"
    # only for a genuinely platform-level account (e.g. SUPER_ADMIN,
    # tenant_id IS NULL) - see its docstring.
    with AuthSessionLocal() as db:
        user_db = resolve_authenticated_user_row(db, token_sub, token_tenant)
        if not user_db or not user_db.is_active:
            return None
        db_roles = [role for (role,) in db.query(UserRole.role).filter(UserRole.user_id == user_db.id).all()]

        # Périmètre par cycle (lot B2a) : cette socket relaie tous les
        # événements du tenant sans filtre par cycle et n'est pas protégée
        # par get_current_user. Un compte restreint à des cycles en est
        # exclu tant que les événements ne sont pas filtrés (lots B2b+).
        cycle_restricted = False
        if user_db.tenant_id and needs_cycle_lookup(db_roles):
            switch_tenant_context(db, str(user_db.tenant_id))
            cycle_restricted = allowed_cycle_ids(
                db, tenant_id=str(user_db.tenant_id), user={"id": str(user_db.id), "roles": db_roles}
            ) is not None
    return db_roles, cycle_restricted


# Attente maximale d'un message Redis par itération : borne le coût d'une
# connexion inactive (quelques réveils par seconde au lieu d'une boucle à vide).
_PUBSUB_POLL_TIMEOUT_SECONDS = 1.0


async def _relay_tenant_events(websocket, pubsub, *, tenant_id: str, user_id: str) -> None:
    """Relaie les événements Redis du tenant vers la socket jusqu'à la
    déconnexion du client.

    Deux tâches concurrentes : l'une lit la socket (seul moyen de voir la
    déconnexion — l'endpoint ne reçoit rien d'autre du client), l'autre
    relaie Redis avec une attente bornée. La première qui se termine arrête
    l'autre. Auparavant la socket n'était jamais lue : une connexion fermée
    laissait sa boucle tourner sans fin, à pleine vitesse.
    """

    async def _watch_client() -> None:
        while True:
            event = await websocket.receive()
            if event.get("type") == "websocket.disconnect":
                return

    async def _forward_events() -> None:
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=_PUBSUB_POLL_TIMEOUT_SECONDS
            )
            if message:
                await websocket.send_text(message["data"])

    watch = asyncio.create_task(_watch_client())
    forward = asyncio.create_task(_forward_events())
    try:
        done, _ = await asyncio.wait({watch, forward}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (watch, forward):
            task.cancel()
        await asyncio.gather(watch, forward, return_exceptions=True)

    for task in done:
        exc = task.exception()
        if exc is not None and not isinstance(exc, WebSocketDisconnect):
            raise exc
    logger.info("WebSocket disconnected: user=%s tenant=%s", user_id, tenant_id)
