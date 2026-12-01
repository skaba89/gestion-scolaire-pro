"""STAFF-CYCLES-LOCK-01 : attendre le verrou d'un compte ne bloque jamais les autres requêtes du processus."""
import asyncio
import threading
import time
import uuid
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import text

from conftest import get_test_client

get_test_client()

from app.api.v1.endpoints.core import auth as auth_endpoints  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models import EducationCycle, StaffCycleAssignment, Tenant, User, UserRole  # noqa: E402

HOLD_SECONDS = 4.0


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Verrou de ligne : PostgreSQL seulement")
def test_waiting_for_an_account_lock_does_not_freeze_the_event_loop(monkeypatch):
    revoke = AsyncMock(return_value=1)
    monkeypatch.setattr(auth_endpoints, "blacklist_all_user_tokens", revoke)
    tenant_id, admin_id, target_id, cycle_id = (str(uuid.uuid4()) for _ in range(4))
    with SessionLocal() as db:
        db.add(Tenant(id=tenant_id, name="École Verrou", slug=f"lock-{tenant_id[:8]}", type="mixed", country="GN",
                      is_active=True, settings={}))
        db.flush()
        for uid in (admin_id, target_id):
            db.add(User(id=uid, tenant_id=tenant_id, email=f"{uid}@example.gn", username=uid, password_hash="x",
                        is_active=True, first_name="A", last_name="T"))
        db.flush()
        db.add(UserRole(tenant_id=tenant_id, user_id=target_id, role="SECRETARY"))
        db.add(EducationCycle(id=cycle_id, tenant_id=tenant_id, code="COLLEGE", name="Collège", order_index=0,
                              institution_type="primary", period_type="TRIMESTER", is_active=True, revision=1))
        db.commit()
    user = {"id": admin_id, "tenant_id": tenant_id, "roles": ["TENANT_ADMIN"], "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": admin_id, "tenant_id": tenant_id, "roles": user["roles"]})

    holder = engine.connect()
    holder.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant_id})
    assert holder.execute(text("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": target_id}).first()
    # Libéré par un autre fil : même une boucle figée finit par repartir.
    release = threading.Timer(HOLD_SECONDS, holder.rollback)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as http:
            release.start()
            request = asyncio.create_task(http.put(
                f"/api/v1/education/staff-cycles/{target_id}/",
                json={"expected_cycle_ids": [], "cycle_ids": [cycle_id]},
                headers={"Authorization": f"Bearer {token}"}))
            started = time.monotonic()
            ticks = 0
            while time.monotonic() - started < HOLD_SECONDS / 2:
                await asyncio.sleep(0.1)
                ticks += 1
            waiting = not request.done()
            return ticks, waiting, revoke.await_count, await request

    try:
        ticks, waiting, revoked_early, response = asyncio.run(scenario())
    finally:
        release.cancel()
        release.join()
        holder.rollback()
        holder.close()
        app.dependency_overrides.pop(get_current_user, None)
    with SessionLocal() as db:
        stored = [str(c) for (c,) in db.query(StaffCycleAssignment.cycle_id).filter(
            StaffCycleAssignment.tenant_id == tenant_id).all()]
        db.query(StaffCycleAssignment).filter(StaffCycleAssignment.tenant_id == tenant_id).delete()
        db.commit()
    assert response.status_code == 200, response.text
    assert response.json()["cycle_ids"] == [cycle_id] == stored
    revoke.assert_awaited_once_with(target_id)
    assert ticks >= 5, f"boucle figée pendant l'attente du verrou ({ticks} passages)"
    assert waiting, "la requête doit avoir attendu le verrou (sinon le test ne prouve rien)"
    assert revoked_early == 0, "les sessions ne sont révoquées qu'après l'enregistrement"
