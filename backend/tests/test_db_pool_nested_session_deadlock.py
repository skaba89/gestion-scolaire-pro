"""DB-POOL-DEADLOCK-01 — interblocage du pool sous charge (REC, 2026-12-07).

Avant le correctif, get_db() ouvrait la transaction (et empruntait une
connexion) dès la résolution des dépendances, puis get_current_user() en
empruntait une seconde. Avec plus de requêtes simultanées que de connexions
dans le pool, chaque requête tenait la première connexion « idle in
transaction » en attendant la seconde : blocage jusqu'à pool_timeout puis 500
(reproduit sur la REC : 25 utilisateurs, 30 connexions idle in transaction,
46 % d'erreurs).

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
CONCURRENT = 12  # six fois la capacité du pool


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
    monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=small, autoflush=False))
    from app.api.v1.endpoints.academic import students
    if hasattr(students, "limiter"):
        monkeypatch.setattr(students.limiter, "enabled", False)
    from app.main import limiter as app_limiter
    monkeypatch.setattr(app_limiter, "enabled", False)
    try:
        yield small
    finally:
        small.dispose()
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


def test_get_db_does_not_hold_a_connection_before_the_first_query():
    gen = db_module.get_db()
    db = next(gen)
    try:
        assert not db.in_transaction(), "get_db ne doit pas ouvrir la transaction d'avance"
        # La première requête ouvre la transaction et le contexte RLS y est posé.
        assert db.execute(text("SELECT current_setting('app.current_tenant_id', true)")).scalar() in ("", None)
        assert db.in_transaction()
    finally:
        gen.close()


def test_concurrent_authenticated_requests_beyond_pool_size_do_not_deadlock(small_pool_runtime_role):
    a, b = _school("A"), _school("B")

    def call(i):
        school = a if i % 2 == 0 else b
        return school, client.get("/api/v1/students/?limit=50", headers=school["headers"])

    results = _concurrently(call, CONCURRENT)
    codes = [r.status_code for (_, r), _ in results]
    assert codes == [200] * CONCURRENT, codes
    # Aucune requête n'a attendu le délai du pool (signature de l'interblocage).
    assert max(elapsed for _, elapsed in results) < POOL_TIMEOUT, [round(e, 2) for _, e in results]
    # Isolation RLS intacte avec le contexte posé paresseusement.
    for (school, response), _ in results:
        body = response.json()
        items = body["items"] if isinstance(body, dict) else body
        assert len(items) == 3
        assert {s["tenant_id"] for s in items} == {school["tid"]}
