"""Socket temps réel : la relecture du compte ne bloque plus la boucle
d'événements (DB-POOL-DEADLOCK-01, suite — 2026-12-07).

À l'ouverture d'une socket, le compte (actif, rôles, restriction par cycle)
était relu en base directement dans le gestionnaire async, sur le pool
principal : l'attente d'une connexion et chaque requête SQL gelaient la
boucle d'événements de tout le worker, le même défaut que celui corrigé
pour get_current_user. Cette lecture passe désormais par le pool de threads
et le pool d'authentification dédié (AuthSessionLocal).

Ni Redis ni réseau : révocation, abonnement et relais sont simulés ; seule
la relecture du compte en base est réelle.
"""
import asyncio
import threading
import uuid
from unittest.mock import AsyncMock

import pytest
from conftest import get_test_client
from starlette.websockets import WebSocketDisconnect

client = get_test_client()

from app.api.v1.endpoints.core import realtime  # noqa: E402
from app.core import database as db_module  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402


def _account(*, is_active: bool = True) -> tuple[str, str]:
    tid, uid = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name="École WS pool", slug=f"ws-pool-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
        db.add(User(id=uid, tenant_id=tid, email=f"ws.{uid[:8]}@ecole.invalid", username=f"ws.{uid[:8]}",
                    first_name="Fatoumata", last_name="Camara", password_hash="x", is_active=is_active))
        db.flush()
        db.add(UserRole(id=str(uuid.uuid4()), tenant_id=tid, user_id=uid, role="TENANT_ADMIN"))
        db.commit()
    return tid, uid


@pytest.fixture
def socket_env(monkeypatch):
    """Révocation et Redis simulés ; pool principal interdit ; chaque
    ouverture de session d'authentification note si elle a lieu sur la
    boucle d'événements."""
    closed = threading.Event()

    class _PubSub:
        async def unsubscribe(self, *args):
            return None

        async def aclose(self):
            closed.set()

    async def subscribe(channel):
        return _PubSub()

    async def relay_returns_at_once(websocket, pubsub, *, tenant_id, user_id):
        return None

    monkeypatch.setattr(realtime, "_evaluate_revocation", AsyncMock(return_value=True))
    monkeypatch.setattr(realtime.redis_client, "subscribe", subscribe)
    monkeypatch.setattr(realtime, "_relay_tenant_events", relay_returns_at_once)

    on_event_loop = []
    real_auth_sessions = db_module.AuthSessionLocal

    def recording_auth_session():
        try:
            asyncio.get_running_loop()
            on_event_loop.append(True)
        except RuntimeError:
            on_event_loop.append(False)
        return real_auth_sessions()

    def main_pool_forbidden():
        raise AssertionError("la socket ne doit pas puiser dans le pool principal")

    monkeypatch.setattr(db_module, "AuthSessionLocal", recording_auth_session)
    monkeypatch.setattr(db_module, "SessionLocal", main_pool_forbidden)
    return {"closed": closed, "on_event_loop": on_event_loop}


def _url(tid: str, uid: str) -> str:
    token = create_access_token({"sub": uid, "tenant_id": tid, "roles": ["TENANT_ADMIN"]})
    return f"/api/v1/realtime/ws/{tid}/{uid}?token={token}"


def test_account_lookup_runs_off_the_event_loop_on_the_auth_pool(socket_env):
    tid, uid = _account()
    with client.websocket_connect(_url(tid, uid)):
        assert socket_env["closed"].wait(timeout=10)
    assert socket_env["on_event_loop"] == [False]


def test_inactive_account_is_still_refused(socket_env):
    tid, uid = _account(is_active=False)
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect(_url(tid, uid)):
            pass
    assert refused.value.code == 4001
    assert socket_env["on_event_loop"] == [False]
