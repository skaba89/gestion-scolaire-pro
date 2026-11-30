"""PAGES-LOCK-01 : attendre le verrou d'une page ne bloque jamais les autres requêtes du processus."""
import asyncio
import threading
import time
import uuid

import httpx
import pytest
from sqlalchemy import text

from conftest import get_test_client

get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.public_page import PublicPage  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

HOLD_SECONDS = 4.0


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Verrou de ligne : PostgreSQL seulement")
@pytest.mark.parametrize("method,path,body", [
    ("PUT", "{page}/", {"title": "Nouveau"}),
    ("DELETE", "{page}/", None),
    ("POST", "reorder/", {"pages": [{"page_id": "{page}", "sort_order": 3}]}),
])
def test_waiting_for_a_page_lock_does_not_freeze_the_event_loop(method, path, body):
    tenant_id, page_id = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Verrou", slug=f"lock-{tenant_id[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
        db.add(PublicPage(id=page_id, tenant_id=tenant_id, title="Page", slug="page", content=[]))
        db.commit()
    user = {"id": str(uuid.uuid4()), "tenant_id": tenant_id, "roles": ["DIRECTOR"], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": user["roles"]})
    if body and "pages" in body:
        body = {"pages": [{"page_id": page_id, "sort_order": 3}]}

    holder = engine.connect()
    holder.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant_id})
    assert holder.execute(text("SELECT id FROM public_pages WHERE id = :p FOR UPDATE"), {"p": page_id}).first()
    # Libéré par un autre fil : même une boucle figée finit par repartir.
    release = threading.Timer(HOLD_SECONDS, holder.rollback)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as http:
            release.start()
            request = asyncio.create_task(http.request(
                method, f"/api/v1/public-pages/{path.format(page=page_id)}", json=body,
                headers={"Authorization": f"Bearer {token}"}))
            started = time.monotonic()
            ticks = 0
            while time.monotonic() - started < HOLD_SECONDS / 2:
                await asyncio.sleep(0.1)
                ticks += 1
            waiting = not request.done()
            return ticks, waiting, await request

    try:
        ticks, waiting, response = asyncio.run(scenario())
    finally:
        release.cancel()
        release.join()
        holder.close()
        app.dependency_overrides.pop(get_current_user, None)
    assert response.status_code == 200, response.text
    assert waiting, "la requête doit avoir attendu le verrou (sinon le test ne prouve rien)"
    assert ticks >= 5, f"boucle figée pendant l'attente du verrou ({ticks} passages)"
