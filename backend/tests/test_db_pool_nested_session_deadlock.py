"""DB-POOL-DEADLOCK-01 — interblocage du pool sous charge (REC, 2026-12-07).

Avant le correctif, chaque requête tenait sa connexion du pool principal
(get_db) pendant que get_current_user() en demandait une seconde au MÊME pool,
et cette attente s'exécutait dans la boucle d'événements (dépendance async) ;
le middleware de quota faisait de même sur les POST de création. Avec plus de
requêtes simultanées que de connexions : attente circulaire jusqu'à
pool_timeout puis 500 (REC : 25 utilisateurs, 30 connexions idle in
transaction ; 50 utilisateurs en charge mixte : 100 % d'erreurs).

Correctif : pool d'authentification dédié (AuthSessionLocal), SQL
d'authentification et de quota exécuté dans le pool de threads.

PostgreSQL réel, rôle NOSUPERUSER NOBYPASSRLS, VRAI jeton JWT (aucune
substitution de get_current_user) : la seconde session est bien ouverte.
"""
import threading
import time
import uuid
from datetime import date

import pytest
from conftest import get_test_client

client = get_test_client()

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core import database as db_module  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_password_hash  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="pool et RLS : PostgreSQL")

POOL_SIZE, MAX_OVERFLOW, POOL_TIMEOUT = 2, 0, 5
AUTH_POOL_SIZE = 1
CONCURRENT = 18  # neuf fois la capacité du pool principal


def _school(label: str) -> dict:
    tid, uid = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name=f"École pool {label}", slug=f"pool-{label}-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings={}))
        db.commit()
        db.add(User(id=uid, tenant_id=tid, email=f"sec.{tid[:8]}@ecole.invalid", username=f"sec.{tid[:8]}",
                    first_name="Secrétariat", last_name=label, password_hash=get_password_hash("Synthetic@2026"),
                    is_active=True, is_verified=True))
        db.flush()
        db.add(UserRole(tenant_id=tid, user_id=uid, role="SECRETARY"))
        for i in range(3):
            db.add(Student(id=str(uuid.uuid4()), tenant_id=tid, registration_number=f"POOL-{uuid.uuid4().hex[:8]}",
                           first_name=f"Élève{i}", last_name=label, date_of_birth=date(2012, 1, 1),
                           gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.commit()
    token = create_access_token({"sub": uid, "tenant_id": tid, "roles": ["SECRETARY"]})
    return {"tid": tid, "headers": {"Authorization": f"Bearer {token}", "X-Tenant-ID": tid}}


@pytest.fixture
def small_pool_runtime_role(monkeypatch):
    """Pool minuscule sous un rôle runtime restreint, comme en production."""
    role, password = "test_pool_deadlock_role", "test-only-pool-password"  # base jetable uniquement
    with engine.begin() as conn:
        conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
        conn.execute(text(f'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO "{role}"'))
    small = create_engine(make_url(engine.url).set(username=role, password=password), pool_size=POOL_SIZE,
                          max_overflow=MAX_OVERFLOW, pool_timeout=POOL_TIMEOUT, pool_pre_ping=True)
    auth = create_engine(make_url(engine.url).set(username=role, password=password), pool_size=AUTH_POOL_SIZE,
                         max_overflow=0, pool_timeout=POOL_TIMEOUT, pool_pre_ping=True)
    monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=small, autoflush=False))
    monkeypatch.setattr(db_module, "AuthSessionLocal", sessionmaker(bind=auth, autoflush=False))
    from app.api.v1.endpoints.academic import students
    if hasattr(students, "limiter"):
        monkeypatch.setattr(students.limiter, "enabled", False)
    from app.main import limiter as app_limiter
    monkeypatch.setattr(app_limiter, "enabled", False)
    try:
        yield small
    finally:
        small.dispose()
        auth.dispose()
        with engine.begin() as conn:
            conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
            conn.execute(text(f'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM "{role}"'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


def _concurrently(fn, n):
    barrier, results = threading.Barrier(n), [None] * n

    def run(i):
        barrier.wait(timeout=30)
        start = time.monotonic()
        r = fn(i)
        results[i] = (r, time.monotonic() - start)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not any(t.is_alive() for t in threads)
    return results


def test_authentication_uses_its_own_pool():
    assert db_module.AuthSessionLocal.kw["bind"] is db_module.auth_engine
    assert db_module.auth_engine is not db_module.engine
    assert db_module.auth_engine.pool.size() == db_module.settings.DATABASE_AUTH_POOL_SIZE


def test_concurrent_authenticated_requests_beyond_pool_size_do_not_deadlock(small_pool_runtime_role):
    a, b = _school("A"), _school("B")

    def call(i):
        school = a if i % 2 == 0 else b
        kind = i % 3
        if kind == 0:  # point d'entrée synchrone
            return school, kind, client.get("/api/v1/students/?limit=50", headers=school["headers"])
        if kind == 1:  # point d'entrée async + get_db
            return school, kind, client.get("/api/v1/tenants/settings/", headers=school["headers"])
        # POST de création : passe par QuotaMiddleware
        return school, kind, client.post("/api/v1/students/", headers=school["headers"], json={
            "first_name": "Concurrent", "last_name": f"Élève{i}", "registration_number": f"CC-{uuid.uuid4().hex[:8]}",
            "date_of_birth": "2012-02-02", "gender": "MALE"})

    results = _concurrently(call, CONCURRENT)
    codes = [r.status_code for (_, _, r), _ in results]
    assert all(c in (200, 201) for c in codes), codes
    # Aucune requête n'a attendu le délai du pool (signature de l'interblocage).
    assert max(elapsed for _, elapsed in results) < POOL_TIMEOUT, [round(e, 2) for _, e in results]
    # Isolation RLS intacte : chaque liste est limitée à son établissement.
    for (school, kind, response), _ in results:
        if kind == 0:
            body = response.json()
            items = body["items"] if isinstance(body, dict) else body
            assert items and {s["tenant_id"] for s in items} == {school["tid"]}
