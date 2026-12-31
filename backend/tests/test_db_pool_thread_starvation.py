"""DB-POOL-DEADLOCK-02 — blocage par épuisement des threads (essai de charge #677).

Les requêtes en attente d'une connexion occupaient tous les threads du
processus ; celles qui en tenaient une ne pouvaient plus finir. Reproduit ici
avec 4 threads, 4 connexions et 30 requêtes simultanées sur le vrai get_db,
dans UNE boucle d'événements (TestClient en crée une par appel).
"""
import asyncio
import time

import anyio.to_thread
import httpx
import pytest
from conftest import get_test_client

get_test_client()

from fastapi import Depends, FastAPI, HTTPException  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import QueuePool  # noqa: E402

from app.core import database as db_module  # noqa: E402

THREADS, POOL, POOL_TIMEOUT, CONCURRENT = 4, 4, 3, 30


@pytest.fixture
def small_pool(monkeypatch):
    args = {"check_same_thread": False} if db_module.settings.is_sqlite else {}
    small = create_engine(db_module.engine.url, poolclass=QueuePool, pool_size=POOL, max_overflow=0,
                          pool_timeout=POOL_TIMEOUT, connect_args=args)
    monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=small, autoflush=False))
    monkeypatch.setattr(db_module.settings, "DATABASE_POOL_SIZE", POOL)
    monkeypatch.setattr(db_module.settings, "DATABASE_MAX_OVERFLOW", 0)
    yield small
    small.dispose()


def _app():
    app = FastAPI()

    @app.get("/lire")
    def lire(db=Depends(db_module.get_db)):
        time.sleep(0.02)
        return db.execute(text("SELECT 1")).scalar()

    @app.get("/refus")
    def refus(db=Depends(db_module.get_db)):
        raise HTTPException(status_code=404)

    @app.get("/lent")
    async def lent(db=Depends(db_module.get_db)):
        await asyncio.sleep(1)
        return 1

    return app


def _codes(*paths):
    async def run():
        anyio.to_thread.current_default_thread_limiter().total_tokens = THREADS
        transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=60) as c:
            out = []
            for path, n in paths:
                out.append([r.status_code for r in await asyncio.gather(*(c.get(path) for _ in range(n)))])
            return out

    return asyncio.run(run())


def test_more_requests_than_threads_and_connections_all_finish(small_pool):
    start = time.monotonic()
    assert _codes(("/lire", CONCURRENT)) == [[200] * CONCURRENT]
    assert time.monotonic() - start < POOL_TIMEOUT
    assert small_pool.pool.checkedout() == 0


def test_a_refused_request_gives_its_slot_back(small_pool):
    assert _codes(("/refus", 10), ("/lire", 10)) == [[404] * 10, [200] * 10]


def test_waiting_too_long_is_an_explicit_503(small_pool, monkeypatch):
    monkeypatch.setattr(db_module, "DB_SLOT_TIMEOUT", 0.2)
    codes = _codes(("/lent", 6))[0]
    assert sorted(codes) == [200, 200, 503, 503, 503, 503]
