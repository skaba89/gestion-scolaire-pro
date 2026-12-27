"""Page « Capacités et services » du super administrateur : limites par école, quota IA mensuel, état des services.

PostgreSQL réel, sessions de requête sous un rôle NOSUPERUSER NOBYPASSRLS (comme en production).
"""
import threading
import uuid
from types import SimpleNamespace

import pytest
from conftest import get_test_client

client = get_test_client()

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.api.v1.endpoints.core import ai  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402
from app.services import capacity  # noqa: E402
from test_student_quota_concurrency import _count, _school, runtime_role  # noqa: E402,F401

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != "postgresql", reason="verrou, RLS et upsert : PostgreSQL"),
    pytest.mark.usefixtures("runtime_role"),
]
SUPER = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None, "_cycle_ids": None}


@pytest.fixture(autouse=True)
def _clear():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _call(user, method, path, headers=None, **kwargs):
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user["tenant_id"], "roles": user["roles"]})
    try:
        return client.request(method, f"/api/v1{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _patch(tid, user=SUPER, **body):
    return _call(user, "PATCH", f"/platform/tenants/{tid}/capacity/", json=body)


def _get(tid, user=SUPER):
    return _call(user, "GET", f"/platform/tenants/{tid}/capacity/")


def _admin(tid):
    return {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tid, "_cycle_ids": None}


def _set(tid, **values):
    with SessionLocal() as db:
        tenant = db.get(Tenant, uuid.UUID(tid))
        for key, value in values.items():
            setattr(tenant, key, value)
        db.commit()


def _settings(tid):
    with SessionLocal() as db:
        return db.get(Tenant, uuid.UUID(tid)).settings


def _new_school(label="cap", existing=0, quotas=None):
    school = _school(label, quotas or {"max_students": 500, "max_storage_mb": 10240}, existing)
    _set(school["tid"], subscription_plan="standard", subscription_status="active")
    return school


def _create_student(school):
    return client.post("/api/v1/students/", headers=school["headers"], json={
        "first_name": "Fictif", "last_name": "Élève", "registration_number": f"C-{uuid.uuid4().hex[:8]}",
        "date_of_birth": "2012-02-02", "gender": "MALE"}).status_code


def _create_user(tid, role):
    return _call(_admin(tid), "POST", "/users/", json={
        "email": f"{role.lower()}.{uuid.uuid4().hex[:8]}@example.com", "first_name": "Compte", "last_name": "Fictif",
        "roles": [role], "password": "Synthetic@2026"})


def test_only_the_platform_may_read_or_change_capacity():
    tid = _new_school()["tid"]
    assert client.get(f"/api/v1/platform/tenants/{tid}/capacity/").status_code == 401
    assert client.patch(f"/api/v1/platform/tenants/{tid}/capacity/", json={}).status_code == 401
    before = _settings(tid)
    for role in ("TENANT_ADMIN", "DIRECTOR", "TEACHER"):
        user = {**_admin(tid), "roles": [role]}
        assert _get(tid, user).status_code == 403
        assert _patch(tid, user, limits={"max_students": {"custom": True, "value": None}}).status_code == 403
    assert _settings(tid) == before
    assert _get(str(uuid.uuid4())).status_code == 404
    assert _patch(tid, limits={"max_storage_gb": {"custom": True, "value": 1}}).status_code == 422
    assert _patch(tid, limits={"max_students": {"custom": True, "value": -1}}).status_code == 422


def test_a_custom_limit_survives_a_plan_change_until_it_is_reset():
    school, other = _new_school(), _new_school("autre")
    tid = school["tid"]
    response = _patch(tid, limits={"max_students": {"custom": True, "value": 700}})
    assert response.status_code == 200, response.text
    assert response.json()["limits"]["max_students"] == {"plan": 500, "custom": True, "limit": 700, "used": 0, "reached": False}
    assert _settings(tid)["quotas"] == {"max_students": 700, "max_storage_mb": 10240}
    assert _settings(other["tid"])["quotas"]["max_students"] == 500

    assert _call(SUPER, "PATCH", f"/platform/tenants/{tid}/subscription/", json={"plan": "medium"}).status_code == 200
    assert _settings(tid)["quotas"] == {"max_students": 700, "max_storage_mb": 25 * 1024}

    reset = _patch(tid, limits={"max_students": {"custom": False}}).json()["limits"]["max_students"]
    assert (reset["custom"], reset["limit"]) == (False, 999)
    assert _settings(tid)["quotas"] == {"max_students": 999, "max_storage_mb": 25 * 1024}

    with SessionLocal() as db:
        rows = db.execute(text("SELECT details::text FROM audit_logs WHERE tenant_id = :t AND action = 'UPDATE_CAPACITY'"),
                          {"t": tid}).scalars().all()
    assert len(rows) == 2 and any("700" in row for row in rows)


def test_lowering_below_usage_deletes_nothing_and_blocks_additions():
    school = _new_school(existing=4)
    data = _patch(school["tid"], limits={"max_students": {"custom": True, "value": 2}}).json()["limits"]["max_students"]
    assert (data["used"], data["limit"], data["reached"]) == (4, 2, True)
    assert _create_student(school) == 429 and _count(school["tid"]) == 4
    _patch(school["tid"], limits={"max_students": {"custom": True, "value": 5}})
    assert [_create_student(school), _create_student(school)] == [201, 429]
    _patch(school["tid"], limits={"max_students": {"custom": True, "value": None}})
    assert _create_student(school) == 201


def test_a_custom_student_limit_also_applies_to_imports():
    from app.services.student_import import run_student_import
    school = _new_school(existing=1)
    headers = ["prenom", "nom", "date_naissance"]
    rows = [{"prenom": f"P{i}", "nom": f"N{i}", "date_naissance": "2012-01-01"} for i in range(4)]
    _patch(school["tid"], limits={"max_students": {"custom": True, "value": 3}})
    with SessionLocal() as db:
        result = run_student_import(db, school["tid"], headers, rows, skip_errors=True, default_academic_year="2026-2027")
        db.commit()
    assert (result["created"], result["skipped"]) == (2, 2), result
    assert "Limite d" in result["error_rows"][-1]["error"]
    assert _count(school["tid"]) == 3


def test_teacher_and_staff_limits_apply_when_the_role_is_given():
    tid, other = _new_school()["tid"], _new_school("autre")["tid"]   # chaque école a déjà un secrétariat
    assert _create_user(tid, "TEACHER").status_code == 201            # aucune limite tant que rien n'est fixé
    assert _patch(tid, limits={"max_teachers": {"custom": True, "value": 2},
                               "max_staff": {"custom": True, "value": 1}}).json()["limits"]["max_staff"]["reached"]
    assert _create_user(tid, "TEACHER").status_code == 201
    refused = _create_user(tid, "TEACHER")
    assert refused.status_code == 409 and "enseignants" in refused.json()["detail"]
    assert _create_user(tid, "ACCOUNTANT").status_code == 409
    parent = _create_user(tid, "PARENT")
    assert parent.status_code == 201
    with SessionLocal() as db:
        ids = {role: db.query(UserRole.user_id).filter(UserRole.tenant_id == tid, UserRole.role == role).first()[0]
               for role in ("PARENT", "TEACHER", "SECRETARY")}
    # Contourner par un changement de rôle est refusé ; modifier un compte déjà compté reste possible.
    assert _call(_admin(tid), "PUT", f"/users/{ids['PARENT']}/roles/", json={"roles": ["TEACHER"]}).status_code == 409
    assert _call(_admin(tid), "POST", f"/users/{ids['PARENT']}/roles/", json={"role": "TEACHER"}).status_code == 409
    assert _call(_admin(tid), "POST", "/users/roles/", json={"user_id": str(ids["PARENT"]), "role": "STAFF"}).status_code == 409
    assert _call(_admin(tid), "PUT", f"/users/{ids['SECRETARY']}/roles/", json={"roles": ["ACCOUNTANT"]}).status_code == 200
    assert _create_user(other, "TEACHER").status_code == 201


def test_roles_can_be_given_and_replaced():
    """Les trois routes omettaient id et updated_at (NOT NULL) : 500 à chaque attribution."""
    tid = _new_school()["tid"]
    assert _create_user(tid, "PARENT").status_code == 201
    with SessionLocal() as db:
        uid = str(db.query(UserRole.user_id).filter(UserRole.tenant_id == tid, UserRole.role == "PARENT").first()[0])

    def roles():
        with SessionLocal() as db:
            return sorted(r for (r,) in db.query(UserRole.role).filter(UserRole.tenant_id == tid, UserRole.user_id == uid))

    assert _call(_admin(tid), "POST", f"/users/{uid}/roles/", json={"role": "TEACHER"}).status_code == 200
    for _ in range(2):   # répéter n'ajoute pas de doublon
        assert _call(_admin(tid), "POST", "/users/roles/", json={"user_id": uid, "role": "STAFF"}).status_code == 201
    assert roles() == ["PARENT", "STAFF", "TEACHER"]
    assert _call(_admin(tid), "PUT", f"/users/{uid}/roles/", json={"roles": ["TEACHER", "TEACHER"]}).status_code == 200
    assert roles() == ["TEACHER"]


def test_teacher_import_stops_at_the_limit():
    from app.services.teacher_import import run_teacher_import
    tid = _new_school()["tid"]
    _patch(tid, limits={"max_teachers": {"custom": True, "value": 1}})
    rows = [{"prenom": f"P{i}", "nom": "N", "email": f"t{i}.{uuid.uuid4().hex[:6]}@example.com"} for i in range(3)]
    with SessionLocal() as db:
        result = run_teacher_import(db, tid, ["prenom", "nom", "email"], rows, skip_errors=True)
        db.commit()
    assert (result["created"], result["skipped"]) == (1, 2), result


def _consume(tid):
    try:
        capacity.consume_ai_request(tid)
        return 200
    except HTTPException as exc:
        return exc.status_code


def test_concurrent_ai_requests_never_exceed_the_monthly_quota(monkeypatch):
    tid, other = _new_school()["tid"], _new_school("autre")["tid"]
    _patch(tid, limits={"max_ai_requests": {"custom": True, "value": 3}})
    barrier, codes = threading.Barrier(8), [None] * 8

    def run(i):
        barrier.wait(timeout=30)
        codes[i] = _consume(tid)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert sorted(codes) == [200] * 3 + [429] * 5
    assert _consume(other) == 200                               # quota de l'autre école intact
    assert _get(tid).json()["limits"]["max_ai_requests"]["used"] == 3
    assert _get(other).json()["limits"]["max_ai_requests"]["used"] == 1

    monkeypatch.setattr(capacity, "current_period", lambda now=None: "2099-01")
    assert _get(tid).json()["limits"]["max_ai_requests"]["used"] == 0
    assert [_consume(tid) for _ in range(4)] == [200, 200, 200, 429]
    _patch(tid, limits={"max_ai_requests": {"custom": True, "value": 0}})
    assert _consume(tid) == 429


def test_ai_routes_respect_the_switch_and_count_only_provider_calls(monkeypatch):
    calls = []

    async def answer(**kwargs):
        calls.append(kwargs)
        return {"content": "ok", "model": "fictif", "tokens": 1}

    provider = SimpleNamespace(provider_kind="external", chat_completion=answer, audit_analysis=answer)
    monkeypatch.setattr(ai, "groq_service", provider)
    monkeypatch.setattr(ai.limiter, "enabled", False)
    tid = _new_school()["tid"]
    admin = _admin(tid)

    def chat():
        return _call(admin, "POST", "/ai/chat", json={"message": "Rédige un texte fictif sur les volcans"})

    def audit():
        return _call(admin, "POST", "/ai/audit", json={"module_description": "essai", "data": {"a": 1}})

    def used():
        return _get(tid).json()["limits"]["max_ai_requests"]["used"]

    _patch(tid, limits={"max_ai_requests": {"custom": True, "value": 2}})
    assert (chat().status_code, audit().status_code, used()) == (200, 200, 2)
    refused = chat()
    assert refused.status_code == 429 and "quota mensuel" in refused.text
    assert len(calls) == 2

    assert "disabled" in _patch(tid, ai_enabled=False).json()["services"]["ai"]["missing"]
    assert (chat().status_code, audit().status_code, len(calls), used()) == (403, 403, 2, 2)
    _patch(tid, ai_enabled=True, limits={"max_ai_requests": {"custom": False}})
    provider.provider_kind = None                                # aucun fournisseur : rien n'est décompté
    assert (chat().status_code, used()) == (200, 2)


def test_service_status_never_exposes_a_secret():
    tid = _new_school()["tid"]
    secrets = {"whatsappPhoneId": "phone-SECRET", "whatsappAccessToken": "token-SECRET", "whatsappVerifyToken": "verify-SECRET",
               "smtpHost": "host-SECRET", "smtpUser": "user-SECRET", "smtpPass": "pass-SECRET"}
    _set(tid, settings={**_settings(tid), **secrets})
    response = _get(tid)
    services = response.json()["services"]
    assert services["whatsapp"] == {"ready": False, "missing": ["whatsappAppSecret"]}
    assert services["school_email"] == {"ready": True, "missing": []}
    assert "SECRET" not in response.text
