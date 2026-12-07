"""Quota d'élèves sous créations simultanées (REC, 2026-12-07).

Sur la REC, 50 utilisateurs créant des élèves en parallèle ont porté un
établissement à 1 024 élèves pour une limite de 1 000 : le middleware compte
dans sa propre session avant l'insertion, et toutes les requêtes simultanées
passaient son contrôle. La création revérifie désormais le quota sous verrou
transactionnel PostgreSQL, dans la transaction de l'insertion.

PostgreSQL réel, rôle NOSUPERUSER NOBYPASSRLS, vrai JWT.
"""
import threading
import uuid
from datetime import date

import pytest
from conftest import get_test_client

client = get_test_client()

from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core import database as db_module  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_password_hash  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="verrou et RLS : PostgreSQL")

CONCURRENT = 12


def _school(label: str, quotas: dict, existing: int) -> dict:
    tid, uid = str(uuid.uuid4()), str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(id=tid, name=f"École quota {label}", slug=f"quota-{label}-{tid[:8]}", type="primary",
                      country="GN", is_active=True, settings={"quotas": quotas}))
        db.commit()
        db.add(User(id=uid, tenant_id=tid, email=f"sec.{tid[:8]}@ecole.invalid", username=f"sec.{tid[:8]}",
                    first_name="Secrétariat", last_name=label, password_hash=get_password_hash("Synthetic@2026"),
                    is_active=True, is_verified=True))
        db.flush()
        db.add(UserRole(tenant_id=tid, user_id=uid, role="SECRETARY"))
        for i in range(existing):
            db.add(Student(id=str(uuid.uuid4()), tenant_id=tid, registration_number=f"Q-{uuid.uuid4().hex[:8]}",
                           first_name=f"Élève{i}", last_name=label, date_of_birth=date(2012, 1, 1),
                           gender=Gender.MALE, status=StudentStatus.ACTIVE))
        db.commit()
    token = create_access_token({"sub": uid, "tenant_id": tid, "roles": ["SECRETARY"]})
    return {"tid": tid, "headers": {"Authorization": f"Bearer {token}", "X-Tenant-ID": tid}}


def _count(tid: str) -> int:
    with SessionLocal() as db:
        return db.execute(select(func.count()).select_from(Student).where(Student.tenant_id == tid)).scalar()


@pytest.fixture
def runtime_role(monkeypatch):
    """Sessions de requête sous un rôle runtime restreint, comme en production."""
    role, password = "test_quota_runtime_role", "test-only-quota-password"  # base jetable uniquement
    with engine.begin() as conn:
        conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
        conn.execute(text(f'GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO "{role}"'))
    restricted = create_engine(make_url(engine.url).set(username=role, password=password),
                               pool_size=CONCURRENT, max_overflow=4, pool_timeout=20, pool_pre_ping=True)
    monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=restricted, autoflush=False))
    from app.api.v1.endpoints.academic import students
    if hasattr(students, "limiter"):
        monkeypatch.setattr(students.limiter, "enabled", False)
    from app.main import limiter as app_limiter
    monkeypatch.setattr(app_limiter, "enabled", False)
    try:
        yield
    finally:
        restricted.dispose()
        with engine.begin() as conn:
            conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
            conn.execute(text(f'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM "{role}"'))
            conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


def _create_concurrently(school: dict, n: int) -> list:
    barrier, responses = threading.Barrier(n), [None] * n

    def run(i):
        barrier.wait(timeout=30)
        responses[i] = client.post("/api/v1/students/", headers=school["headers"], json={
            "first_name": "Concurrent", "last_name": f"Élève{i}",
            "registration_number": f"QC-{uuid.uuid4().hex[:8]}",
            "date_of_birth": "2012-02-02", "gender": "MALE"})

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert not any(t.is_alive() for t in threads)
    return responses


def test_concurrent_creations_never_exceed_the_quota(runtime_role):
    school = _school("limite", {"max_students": 5}, existing=3)
    responses = _create_concurrently(school, CONCURRENT)
    codes = sorted(r.status_code for r in responses)
    assert codes.count(201) == 2, codes
    assert codes.count(429) == CONCURRENT - 2, codes
    assert _count(school["tid"]) == 5
    refused = next(r for r in responses if r.status_code == 429).json()
    assert refused["error"] == "QUOTA_EXCEEDED"


def test_quota_of_another_school_is_not_shared(runtime_role):
    full = _school("pleine", {"max_students": 2}, existing=2)
    other = _school("libre", {"max_students": 2}, existing=0)
    assert client.post("/api/v1/students/", headers=full["headers"], json={
        "first_name": "A", "last_name": "B", "registration_number": f"QX-{uuid.uuid4().hex[:8]}",
        "date_of_birth": "2012-02-02", "gender": "MALE"}).status_code == 429
    responses = _create_concurrently(other, 4)
    assert sorted(r.status_code for r in responses).count(201) == 2
    assert _count(other["tid"]) == 2
    assert _count(full["tid"]) == 2


def test_unlimited_offer_is_not_capped(runtime_role):
    school = _school("illimitee", {"max_students": None}, existing=3)
    responses = _create_concurrently(school, 6)
    assert [r.status_code for r in responses] == [201] * 6
    assert _count(school["tid"]) == 9
