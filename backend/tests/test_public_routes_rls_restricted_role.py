"""PostgreSQL integration tests: routes exempted from TenantMiddleware work
under the restricted runtime role (NOSUPERUSER NOBYPASSRLS).

Production incident (read-only audit, 2026-10-07): since the API switched to
the `schoolflow_api` runtime role (2026-10-05), every route that
TenantMiddleware exempts from the JWT-based tenant context (public pages,
public enrollment portal, kiosk scan, payment webhooks, onboarding, tenant
creation, super-admin stats) ran its queries with NO tenant context. Strict
RLS policies then hide every tenant row: e.g. GET /tenants/slug/{slug}/levels/
returned [] in production for a tenant that has 5 levels. Security failed
closed (nothing leaked), but the features were broken — and no test caught
it, because SQLite has no RLS and the CI PostgreSQL role is a superuser.

These tests run the REAL app (TestClient) with `app.core.database.SessionLocal`
swapped to a disposable, genuinely restricted role — same pattern as
test_auth_rls_restricted_role.py. Seeding goes through the admin (superuser)
engine. Each test also checks the tenant boundary: a route acting for tenant A
must never see or touch tenant B.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from conftest import get_test_client, redis_is_available

client = get_test_client()

import app.core.database as db_module  # noqa: E402
from app.core.database import engine  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.main import app  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

requires_postgres = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Row-Level Security is PostgreSQL-specific.",
)
_needs_redis = pytest.mark.skipif(not redis_is_available(), reason="Requires a real Redis instance")

DELIVER_PATH = "app.services.account_provisioning.deliver_password_setup_link"
RESTRICTED_ROLE = "test_public_routes_rls_role"
RESTRICTED_PASSWORD = "test-only-restricted-role-password"  # noqa: S105 — disposable, local test DB only
KIOSK_TOKEN = "kiosk-token-for-rls-tests-only"  # noqa: S105 — disposable test fixture


def _uid() -> str:
    return str(uuid.uuid4())


def _seed_tenant(conn, label: str) -> dict:
    """One tenant with 2 levels, a current academic year, a student, a kiosk
    device and a pending Mobile Money payment — inserted as the admin role."""
    t = {"id": _uid(), "slug": f"rls-{label}-{_uid()[:8]}"}
    conn.execute(text(
        # Essai en cours, comme tout établissement créé par l'API (sans date,
        # l'abonnement serait échu : lecture seule, get_current_user).
        "INSERT INTO tenants (id, name, slug, type, country, is_active, settings, trial_ends_at, created_at, updated_at) "
        "VALUES (:id, :name, :slug, 'primary', 'GN', true, '{}', now() + interval '30 days', now(), now())"
    ), {"id": t["id"], "name": f"École {label}", "slug": t["slug"]})
    for i, name in enumerate(("CP1", "CP2"), start=1):
        conn.execute(text(
            "INSERT INTO levels (id, tenant_id, name, order_index, created_at, updated_at) "
            "VALUES (:id, :tid, :name, :ix, now(), now())"
        ), {"id": _uid(), "tid": t["id"], "name": f"{name}-{label}", "ix": i})
    t["year_name"] = f"2026-2027-{label}"
    conn.execute(text(
        "INSERT INTO academic_years (id, tenant_id, name, code, start_date, end_date, is_current, created_at, updated_at) "
        "VALUES (:id, :tid, :name, :code, '2026-09-01', '2027-07-31', true, now(), now())"
    ), {"id": _uid(), "tid": t["id"], "name": t["year_name"], "code": f"Y-{label}"})
    t["student_id"], t["registration_number"] = _uid(), f"REG-{label}-{_uid()[:8]}"
    t["card_uid"] = f"SF-{label}-{_uid()[:12]}"
    conn.execute(text(
        "INSERT INTO students (id, tenant_id, registration_number, card_uid, first_name, last_name, date_of_birth, gender, "
        "created_at, updated_at) VALUES (:id, :tid, :reg, :card, :fn, 'Test', '2015-01-01', 'MALE', now(), now())"
    ), {"id": t["student_id"], "tid": t["id"], "reg": t["registration_number"], "card": t["card_uid"], "fn": f"Eleve{label}"})
    t["kiosk_token"] = f"{KIOSK_TOKEN}-{label}-{_uid()[:8]}"
    conn.execute(text(
        "INSERT INTO kiosk_devices (id, tenant_id, label, token_hash, is_active, created_at, updated_at) "
        "VALUES (:id, :tid, 'Entrée', :h, true, now(), now())"
    ), {"id": _uid(), "tid": t["id"], "h": hashlib.sha256(t["kiosk_token"].encode()).hexdigest()})
    t["payment_ref"] = f"PAY-RLS-{label}-{_uid()[:8]}"
    conn.execute(text(
        "INSERT INTO payments (id, tenant_id, student_id, amount, payment_date, payment_method, status, reference, "
        "created_at, updated_at) VALUES (:id, :tid, :sid, 1000, :d, 'MOBILE_MONEY', 'PENDING', :ref, now(), now())"
    ), {"id": _uid(), "tid": t["id"], "sid": t["student_id"], "d": date.today(), "ref": t["payment_ref"]})
    return t


def _seed_user(conn, tenant_id, role: str) -> str:
    user_id = _uid()
    email = f"{role.lower()}-{user_id[:8]}@rls-tests.local"
    conn.execute(text(
        "INSERT INTO users (id, email, username, tenant_id, password_hash, is_active, created_at, updated_at, "
        "mfa_enabled, must_change_password) VALUES (:id, :email, :email, :tid, 'x', true, now(), now(), false, false)"
    ), {"id": user_id, "email": email, "tid": tenant_id})
    conn.execute(text(
        "INSERT INTO user_roles (id, user_id, role, tenant_id, created_at, updated_at) "
        "VALUES (:id, :uid, :role, :tid, now(), now())"
    ), {"id": _uid(), "uid": user_id, "role": role, "tid": tenant_id})
    return user_id


def _auth(user_id: str, tenant_id, roles: list[str]) -> dict:
    token = create_access_token({"sub": user_id, "tenant_id": tenant_id, "roles": roles})
    return {"Authorization": f"Bearer {token}"}


def _admin_scalar(sql: str, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


@requires_postgres
class TestPublicRoutesUnderRestrictedRole:

    @pytest.fixture(scope="class", autouse=True)
    def _disable_auth_rate_limiter(self):
        """register-school shares the auth module's per-IP limiter with every
        other auth test of the full-suite run — same pattern as
        test_auth_rls_restricted_role.py."""
        from app.api.v1.endpoints.core.auth import limiter as auth_limiter
        previous = auth_limiter.enabled
        auth_limiter.enabled = False
        yield
        auth_limiter.enabled = previous

    @pytest.fixture(scope="class")
    def seeded(self):
        with engine.begin() as conn:
            a = _seed_tenant(conn, "A")
            b = _seed_tenant(conn, "B")
            a["admin_id"] = _seed_user(conn, a["id"], "TENANT_ADMIN")
            super_admin_id = _seed_user(conn, None, "SUPER_ADMIN")
        return {"A": a, "B": b, "super_admin_id": super_admin_id}

    @pytest.fixture(scope="class")
    def restricted_role(self):
        with engine.connect() as setup_conn:
            try:
                setup_conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{RESTRICTED_ROLE}"'))
                setup_conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM "{RESTRICTED_ROLE}"'))
                setup_conn.commit()
            except Exception:
                setup_conn.rollback()
            setup_conn.execute(text(f'DROP ROLE IF EXISTS "{RESTRICTED_ROLE}"'))
            setup_conn.execute(text(
                f'CREATE ROLE "{RESTRICTED_ROLE}" LOGIN PASSWORD \'{RESTRICTED_PASSWORD}\' '
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"
            ))
            setup_conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{RESTRICTED_ROLE}"'))
            setup_conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO "{RESTRICTED_ROLE}"'))
            setup_conn.commit()
        yield RESTRICTED_ROLE
        with engine.connect() as cleanup_conn:
            cleanup_conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{RESTRICTED_ROLE}"'))
            cleanup_conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM "{RESTRICTED_ROLE}"'))
            cleanup_conn.execute(text(f'DROP ROLE IF EXISTS "{RESTRICTED_ROLE}"'))
            cleanup_conn.commit()

    @pytest.fixture(autouse=True)
    def restricted_session_local(self, restricted_role, monkeypatch):
        url = make_url(engine.url.render_as_string(hide_password=False))
        restricted_url = url.set(username=RESTRICTED_ROLE, password=RESTRICTED_PASSWORD)
        restricted_engine = create_engine(restricted_url.render_as_string(hide_password=False), poolclass=StaticPool)
        with restricted_engine.connect() as conn:
            is_super, bypasses_rls = conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).one()
            assert not is_super and not bypasses_rls, "test setup bug: restricted role bypasses RLS"
        monkeypatch.setattr(
            db_module, "SessionLocal", sessionmaker(bind=restricted_engine, autocommit=False, autoflush=False)
        )
        from app.core.security import get_current_user as _gcu
        app.dependency_overrides.pop(_gcu, None)
        yield
        restricted_engine.dispose()

    # -- public tenant pages --------------------------------------------------

    def test_public_levels_by_slug(self, seeded):
        a = seeded["A"]
        resp = client.get(f"/api/v1/tenants/slug/{a['slug']}/levels/")
        assert resp.status_code == 200, resp.text
        names = [lvl["name"] for lvl in resp.json()]
        assert names == ["CP1-A", "CP2-A"], "tenant A's levels (and only A's) must be listed"

    def test_public_current_academic_year(self, seeded):
        a = seeded["A"]
        resp = client.get(f"/api/v1/tenants/slug/{a['slug']}/academic-years/current/")
        assert resp.status_code == 200, resp.text
        assert resp.json()["name"] == a["year_name"]

    def test_public_profile_stats_and_programs(self, seeded):
        a = seeded["A"]
        resp = client.get(f"/api/v1/tenants/slug/{a['slug']}/")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["stats"]["student_count"] == 1, "only tenant A's single student must be counted"
        assert body["slug"] == a["slug"]

    def test_admissions_public_tenant_info(self, seeded):
        a = seeded["A"]
        resp = client.get(f"/api/v1/admissions/public/tenant-info/{a['slug']}/")
        assert resp.status_code == 200, resp.text
        body = str(resp.json())
        assert "CP1-A" in body and a["year_name"] in body
        assert "CP1-B" not in body

    def test_admissions_public_apply_then_status(self, seeded):
        a = seeded["A"]
        email = f"parent-{_uid()[:8]}@rls-tests.local"
        resp = client.post("/api/v1/admissions/public/apply/", json={
            "tenant_id": a["id"], "student_first_name": "Awa", "student_last_name": "Camara",
            "parent_first_name": "Mariama", "parent_last_name": "Camara",
            "parent_email": email, "parent_phone": "+224600000000",
        })
        assert resp.status_code == 201, resp.text
        assert _admin_scalar(
            "SELECT count(*) FROM admission_applications WHERE tenant_id = :tid AND parent_email = :e",
            tid=a["id"], e=email,
        ) == 1
        status_resp = client.get("/api/v1/admissions/public/status/", params={"tenant_id": a["id"], "email": email})
        assert status_resp.status_code == 200, status_resp.text
        assert "Awa" in status_resp.text

    # -- kiosk ----------------------------------------------------------------

    def test_kiosk_scan_finds_own_tenant_student(self, seeded):
        a = seeded["A"]
        resp = client.post(
            "/api/v1/kiosk/scan/", headers={"X-Kiosk-Token": a["kiosk_token"]},
            json={"qr_payload": a["card_uid"], "direction": "IN"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["student_first_name"] == "EleveA"
        assert _admin_scalar(
            "SELECT count(*) FROM student_check_ins WHERE tenant_id = :tid AND student_id = :sid",
            tid=a["id"], sid=a["student_id"],
        ) >= 1

    def test_kiosk_scan_never_reaches_another_tenant(self, seeded):
        a, b = seeded["A"], seeded["B"]
        resp = client.post(
            "/api/v1/kiosk/scan/", headers={"X-Kiosk-Token": a["kiosk_token"]},
            json={"qr_payload": b["card_uid"], "direction": "IN"},
        )
        assert resp.status_code == 404, "tenant A's kiosk must not find tenant B's student"

    # -- payment webhooks -----------------------------------------------------

    @pytest.mark.parametrize("gateway,url,field", [
        ("cinetpay", "/api/v1/parents/payments/webhook/cinetpay/", "cpm_trans_id"),
        ("paytech", "/api/v1/parents/payments/webhook/paytech/", "ref_command"),
    ])
    def test_payment_webhook_resolves_payment_tenant(self, seeded, gateway, url, field):
        a = seeded["A"]
        resp = client.post(url, json={field: a["payment_ref"]})
        assert resp.status_code == 200, resp.text
        logged_tenant, reason = None, None
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT tenant_id::text, reason FROM payment_webhook_events "
                "WHERE gateway = :g AND transaction_id = :ref ORDER BY created_at DESC LIMIT 1"
            ), {"g": gateway, "ref": a["payment_ref"]}).first()
            if row:
                logged_tenant, reason = row
        assert reason != "no matching payment reference", "the webhook must find the payment under RLS"
        assert logged_tenant == a["id"]

    # -- authenticated but middleware-exempt routes ---------------------------

    @_needs_redis
    def test_onboarding_levels_adds_only_to_own_tenant(self, seeded):
        # 2026-11-12 : la route ajoute les niveaux absents sans rien supprimer
        # (elle remplaçait tout, au risque d'emporter les données liées).
        a, b = seeded["A"], seeded["B"]
        before_a = _admin_scalar("SELECT count(*) FROM levels WHERE tenant_id = :t", t=a["id"])
        resp = client.post(
            "/api/v1/tenants/onboarding/levels/", json=["Niv1", "Niv2", "Niv3"],
            headers=_auth(a["admin_id"], a["id"], ["TENANT_ADMIN"]),
        )
        assert resp.status_code == 200, resp.text
        assert _admin_scalar("SELECT count(*) FROM levels WHERE tenant_id = :t", t=a["id"]) == before_a + 3
        assert _admin_scalar("SELECT count(*) FROM levels WHERE tenant_id = :t", t=b["id"]) == 2

    @pytest.mark.parametrize(
        "url,body,action",
        [
            ("/api/v1/tenants/settings/", {"rls_probe": "on"}, "UPDATE_SETTINGS"),
            ("/api/v1/tenants/security-settings/", {"session_timeout_minutes": 45}, "UPDATE_SECURITY_SETTINGS"),
        ],
    )
    def test_settings_update_is_audited_under_own_tenant(self, seeded, url, body, action):
        # Middleware-exempt routes ran with NO RLS context: the settings were
        # saved (tenants has no RLS) but the audit_logs row was refused by RLS
        # and log_audit() dropped it — tenant settings changed with no trace.
        a, b = seeded["A"], seeded["B"]
        count_sql = "SELECT count(*) FROM audit_logs WHERE tenant_id = :t AND action = :a"
        before_a = _admin_scalar(count_sql, t=a["id"], a=action)
        before_b = _admin_scalar(count_sql, t=b["id"], a=action)

        resp = client.patch(url, json=body, headers=_auth(a["admin_id"], a["id"], ["TENANT_ADMIN"]))
        assert resp.status_code == 200, resp.text

        assert _admin_scalar(count_sql, t=a["id"], a=action) == before_a + 1, "audit row lost under RLS"
        assert _admin_scalar(count_sql, t=b["id"], a=action) == before_b
        assert _admin_scalar("SELECT settings::text FROM tenants WHERE id = :t", t=b["id"]) == "{}"

    def test_settings_update_cannot_target_another_tenant(self, seeded):
        a, b = seeded["A"], seeded["B"]
        headers = {**_auth(a["admin_id"], a["id"], ["TENANT_ADMIN"]), "X-Tenant-ID": b["id"]}
        client.patch("/api/v1/tenants/settings/", json={"cross_tenant": "x"}, headers=headers)
        assert _admin_scalar("SELECT settings->>'cross_tenant' FROM tenants WHERE id = :t", t=b["id"]) is None

    @_needs_redis
    def test_super_admin_stats_count_every_tenant(self, seeded):
        resp = client.get(
            "/api/v1/tenants/super-admin/stats/",
            headers=_auth(seeded["super_admin_id"], None, ["SUPER_ADMIN"]),
        )
        assert resp.status_code == 200, resp.text
        by_id = {t["id"]: t for t in resp.json()}
        assert by_id[seeded["A"]["id"]]["student_count"] == 1
        assert by_id[seeded["B"]["id"]]["student_count"] == 1
        assert by_id[seeded["A"]["id"]]["admin_count"] == 1

    @_needs_redis
    def test_super_admin_creates_tenant_with_admin(self, seeded):
        from app.services.account_provisioning import PasswordSetupDelivery

        slug = f"rls-new-{_uid()[:8]}"
        admin_email = f"new-admin-{_uid()[:8]}@rls-tests.local"
        with patch(DELIVER_PATH, new=AsyncMock(return_value=PasswordSetupDelivery("token", 86400))):
            resp = client.post(
                "/api/v1/tenants/create-with-admin/",
                headers=_auth(seeded["super_admin_id"], None, ["SUPER_ADMIN"]),
                json={"name": "École Nouvelle", "slug": slug, "type": "primary", "levels": ["CP1"],
                      "admin_email": admin_email, "admin_first_name": "Fatou", "admin_last_name": "Bah"},
            )
        assert resp.status_code == 201, resp.text
        new_id = resp.json()["id"]
        assert _admin_scalar("SELECT count(*) FROM users WHERE email = :e AND tenant_id = :t", e=admin_email, t=new_id) == 1
        assert _admin_scalar(
            "SELECT count(*) FROM user_roles WHERE tenant_id = :t AND role = 'TENANT_ADMIN'", t=new_id
        ) == 1

    @_needs_redis
    def test_create_with_admin_rejects_email_used_in_another_tenant(self, seeded):
        a = seeded["A"]
        existing_email = _admin_scalar("SELECT email FROM users WHERE id = :u", u=a["admin_id"])
        resp = client.post(
            "/api/v1/tenants/create-with-admin/",
            headers=_auth(seeded["super_admin_id"], None, ["SUPER_ADMIN"]),
            json={"name": "Doublon", "slug": f"rls-dup-{_uid()[:8]}", "type": "primary",
                  "admin_email": existing_email, "admin_first_name": "X", "admin_last_name": "Y"},
        )
        assert resp.status_code == 400, f"duplicate email across tenants must be a clean 400, got {resp.status_code}: {resp.text}"

    # -- site public : durcissement (2026-11-25) -------------------------------

    def test_custom_domain_claim_no_longer_routes(self, seeded):
        """CUSTOM-DOMAIN-CLAIM-01 (option B) : le champ libre ``landing.custom_domain`` — qu'une école
        peut remplir avec le domaine d'une autre — ne résout plus aucun établissement."""
        b = seeded["B"]
        claimed = f"ecole-{_uid()[:8]}.gn"
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE tenants SET settings = jsonb_build_object('landing', jsonb_build_object('custom_domain', CAST(:d AS text))) "
                "WHERE id = :t"), {"d": claimed, "t": b["id"]})
        try:
            resp = client.get(f"/api/v1/tenants/by-domain/{claimed}/")
            assert resp.status_code == 404, resp.text
            assert b["slug"] not in resp.text
        finally:
            with engine.begin() as conn:
                conn.execute(text("UPDATE tenants SET settings = '{}' WHERE id = :t"), {"t": b["id"]})

    def test_hidden_public_stats_are_not_published(self, seeded):
        """PUBLIC-STATS-01 : un établissement qui masque ses chiffres ne les publie pas dans l'API."""
        a = seeded["A"]
        assert client.get(f"/api/v1/tenants/public/{a['slug']}/").json()["stats"]["student_count"] == 1
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE tenants SET settings = '{\"landing\": {\"show_stats\": false}}' WHERE id = :t"), {"t": a["id"]})
        try:
            for url in (f"/api/v1/tenants/public/{a['slug']}/", f"/api/v1/tenants/slug/{a['slug']}/"):
                resp = client.get(url)
                assert resp.status_code == 200, resp.text
                assert resp.json()["stats"] == {"student_count": 0, "teacher_count": 0}, url
        finally:
            with engine.begin() as conn:
                conn.execute(text("UPDATE tenants SET settings = '{}' WHERE id = :t"), {"t": a["id"]})

    def test_directory_page_size_is_capped(self, seeded):
        assert client.get("/api/v1/tenants/public/?page_size=5000").status_code == 422
        resp = client.get("/api/v1/tenants/public/")
        assert resp.status_code == 200
        assert {seeded["A"]["slug"], seeded["B"]["slug"]} <= {card["slug"] for card in resp.json()}

    # -- annuaires (2026-11-25) ------------------------------------------------

    @pytest.fixture
    def offer(self, seeded):
        """A : cycle « Primaire » (CP1-A rattaché), filière, faculté → département, campus avec téléphone ;
        B : même nom de cycle et un campus — rien de B ne doit apparaître chez A. Localisation pour l'annuaire."""
        from sqlalchemy.orm import sessionmaker as _sm
        from app.models import Campus, Department, EducationCycle, Faculty, Program
        a, b = seeded["A"], seeded["B"]
        ids = {k: _uid() for k in ("cyc_a", "cyc_b", "prog_a", "fac_a", "dep_a", "dep_a_loose", "camp_a", "camp_b")}
        with _sm(bind=engine)() as db:
            db.add_all([
                EducationCycle(id=ids["cyc_a"], tenant_id=a["id"], code="PRIM", name="Primaire A",
                               institution_type="primary", period_type="trimester"),
                EducationCycle(id=ids["cyc_b"], tenant_id=b["id"], code="PRIM", name="Primaire B",
                               institution_type="primary", period_type="trimester"),
                Program(id=ids["prog_a"], tenant_id=a["id"], name="Filière Sciences A", code="SCI"),
                Faculty(id=ids["fac_a"], tenant_id=a["id"], name="Faculté des sciences A",
                        dean_id=a["admin_id"]),
                Campus(id=ids["camp_a"], tenant_id=a["id"], name="Campus Kaloum A", address="Kaloum",
                       phone="+224620000001", is_main=True),
                Campus(id=ids["camp_b"], tenant_id=b["id"], name="Campus B", address="Ratoma", phone="+224620000002"),
            ])
            db.flush()
            db.add_all([
                Department(id=ids["dep_a"], tenant_id=a["id"], name="Mathématiques A", faculty_id=ids["fac_a"],
                           head_id=a["admin_id"]),
                Department(id=ids["dep_a_loose"], tenant_id=a["id"], name="Langues A"),
            ])
            db.execute(text("UPDATE levels SET cycle_id = :c WHERE tenant_id = :t AND name = 'CP1-A'"),
                       {"c": ids["cyc_a"], "t": a["id"]})
            db.execute(text("UPDATE tenants SET region = 'Conakry', prefecture = 'Kaloum', city = 'Conakry' WHERE id = :t"),
                       {"t": a["id"]})
            db.execute(text("UPDATE tenants SET region = 'Kindia', prefecture = 'Coyah', city = 'Coyah' WHERE id = :t"),
                       {"t": b["id"]})
            db.commit()
        yield ids
        with engine.begin() as conn:
            conn.execute(text("UPDATE levels SET cycle_id = NULL WHERE tenant_id IN (:a, :b)"), {"a": a["id"], "b": b["id"]})
            for table in ("departments", "faculties", "programs", "campuses", "education_cycles"):
                conn.execute(text(f"DELETE FROM {table} WHERE tenant_id IN (:a, :b)"), {"a": a["id"], "b": b["id"]})
            conn.execute(text("UPDATE tenants SET region = NULL, prefecture = NULL, city = NULL, settings = '{}' "
                              "WHERE id IN (:a, :b)"), {"a": a["id"], "b": b["id"]})

    def test_public_offer_lists_cycles_programs_faculties_of_this_tenant_only(self, seeded, offer):
        a = seeded["A"]
        body = client.get(f"/api/v1/tenants/public/{a['slug']}/").json()
        assert [c["name"] for c in body["cycles"]] == ["Primaire A"]
        assert [lvl["name"] for lvl in body["cycles"][0]["levels"]] == ["CP1-A"]
        assert [p["name"] for p in body["programs_detail"]] == ["Filière Sciences A"]
        assert [f["name"] for f in body["faculties"]] == ["Faculté des sciences A"]
        assert [d["name"] for d in body["faculties"][0]["departments"]] == ["Mathématiques A"]
        # Aucun responsable publié (doyen, chef de département), rien de l'établissement B.
        resp_text = str(body)
        assert seeded["A"]["admin_id"] not in resp_text and "dean" not in resp_text and "head_id" not in resp_text
        assert "Primaire B" not in resp_text and "Campus B" not in resp_text
        # Q-AN1 : campus non publiés par défaut.
        assert body["campuses"] == []
        assert "+224620000001" not in resp_text

    def test_campuses_are_published_only_when_the_tenant_opts_in(self, seeded, offer):
        a = seeded["A"]
        with engine.begin() as conn:
            conn.execute(text("UPDATE tenants SET settings = '{\"landing\": {\"show_campuses\": true}}' WHERE id = :t"),
                         {"t": a["id"]})
        body = client.get(f"/api/v1/tenants/slug/{a['slug']}/").json()
        assert [(c["name"], c["phone"], c["is_main"]) for c in body["campuses"]] == [("Campus Kaloum A", "+224620000001", True)]

    def test_directory_filters_and_facets(self, seeded, offer):
        a, b = seeded["A"], seeded["B"]
        def slugs(**params):
            resp = client.get("/api/v1/tenants/public/", params=params)
            assert resp.status_code == 200, resp.text
            return {card["slug"] for card in resp.json()}
        assert a["slug"] in slugs(region="conakry") and b["slug"] not in slugs(region="Conakry")
        assert slugs(prefecture="Coyah", city="coyah") & {a["slug"], b["slug"]} == {b["slug"]}
        assert slugs(q="école a") & {a["slug"], b["slug"]} == {a["slug"]}
        assert slugs(q="%") & {a["slug"], b["slug"]} == set()  # pas de joker SQL
        card = next(c for c in client.get("/api/v1/tenants/public/", params={"region": "Conakry"}).json()
                    if c["slug"] == a["slug"])
        assert (card["region"], card["prefecture"], card["city"]) == ("Conakry", "Kaloum", "Conakry")
        facets = client.get("/api/v1/tenants/public/facets/").json()
        regions = {f["value"]: f["count"] for f in facets["regions"]}
        assert regions.get("Conakry", 0) >= 1 and regions.get("Kindia", 0) >= 1
        with engine.begin() as conn:
            conn.execute(text("UPDATE tenants SET is_active = false WHERE id = :t"), {"t": b["id"]})
        try:
            after = {f["value"]: f["count"] for f in client.get("/api/v1/tenants/public/facets/").json()["regions"]}
            assert after.get("Kindia", 0) == regions["Kindia"] - 1  # établissement inactif : hors annuaire
        finally:
            with engine.begin() as conn:
                conn.execute(text("UPDATE tenants SET is_active = true WHERE id = :t"), {"t": b["id"]})

    # -- pages libres et formulaire de contact (PAGES-RLS-01, 2026-11-30) --------

    @pytest.fixture
    def pages(self, seeded):
        """A : une page publiée et un brouillon ; B : une page publiée de même adresse."""
        a, b = seeded["A"], seeded["B"]
        ids = {k: _uid() for k in ("published_a", "draft_a", "published_b")}
        with engine.begin() as conn:
            for key, tenant, slug, title, published in (
                ("published_a", a, "presentation", "Présentation A", True),
                ("draft_a", a, "brouillon", "Brouillon A", False),
                ("published_b", b, "presentation", "Présentation B", True),
            ):
                conn.execute(text(
                    "INSERT INTO public_pages (id, tenant_id, title, slug, page_type, content, is_published, "
                    "sort_order, show_in_nav, created_at, updated_at) "
                    "VALUES (:id, :tid, :title, :slug, 'CUSTOM', '[]', :pub, 0, true, now(), now())"
                ), {"id": ids[key], "tid": tenant["id"], "title": title, "slug": slug, "pub": published})
        yield ids
        with engine.begin() as conn:
            for table in ("public_form_submissions", "public_pages"):
                conn.execute(text(f"DELETE FROM {table} WHERE tenant_id IN (:a, :b)"), {"a": a["id"], "b": b["id"]})

    @pytest.mark.parametrize("route", ["pages", "nav"])
    def test_public_pages_lists_show_only_published_pages_of_this_tenant(self, seeded, pages, route):
        resp = client.get(f"/api/v1/tenants/public/{seeded['A']['slug']}/{route}/")
        assert resp.status_code == 200, resp.text
        assert [p["slug"] for p in resp.json()] == ["presentation"]
        assert "Présentation B" not in resp.text and "Brouillon" not in resp.text

    def test_public_page_by_slug(self, seeded, pages):
        for label in ("A", "B"):
            resp = client.get(f"/api/v1/tenants/public/{seeded[label]['slug']}/pages/presentation/")
            assert resp.status_code == 200, resp.text
            assert resp.json()["title"] == f"Présentation {label}"

    def test_public_draft_page_stays_hidden(self, seeded, pages):
        assert client.get(f"/api/v1/tenants/public/{seeded['A']['slug']}/pages/brouillon/").status_code == 404

    def test_public_contact_form_is_stored_for_this_tenant(self, seeded, pages):
        a, b = seeded["A"], seeded["B"]
        body = {"name": "Awa Camara", "email": "awa.camara@example.com",
                "message": "Bonjour, je souhaite des informations sur les inscriptions."}
        url = f"/api/v1/tenants/public/{a['slug']}/submit-form/"
        with patch("app.core.jobs.enqueue_job", new=AsyncMock(return_value=None)):
            resp = client.post(url, json={**body, "page_id": pages["published_a"]})
            assert resp.status_code == 201, resp.text
            # La page d'un autre établissement n'est jamais rattachable.
            assert client.post(url, json={**body, "page_id": pages["published_b"]}).status_code == 404
            # Page « contact » : message sans page associée.
            resp = client.post(url, json=body)
            assert resp.status_code == 201, resp.text
        count = "SELECT count(*) FROM public_form_submissions WHERE tenant_id = :t"
        assert _admin_scalar(count, t=a["id"]) == 2
        assert _admin_scalar(count, t=b["id"]) == 0

    # -- public self-registration ---------------------------------------------

    def test_register_school_creates_tenant_and_admin(self):
        email = f"founder-{_uid()[:8]}@academy-guinee-tests.gn"  # EmailStr rejects reserved TLDs (.local)
        slug = f"rls-self-{_uid()[:8]}"
        resp = client.post("/api/v1/auth/register-school/", json={
            "school_name": "École Libre-Service", "school_type": "primary", "country": "GN",
            "first_name": "Ibrahima", "last_name": "Sow", "email": email,
            "password": "Sup3r@Secure-Pw-2026!", "slug": slug,
        })
        assert resp.status_code == 201, resp.text
        tenant_id = _admin_scalar("SELECT id::text FROM tenants WHERE slug = :s", s=slug)
        assert tenant_id, "the tenant must be created"
        assert _admin_scalar("SELECT count(*) FROM users WHERE email = :e AND tenant_id = :t", e=email, t=tenant_id) == 1
        assert _admin_scalar(
            "SELECT count(*) FROM user_roles WHERE tenant_id = :t AND role = 'TENANT_ADMIN'", t=tenant_id
        ) == 1

    # -- purge nocturne (P15-L7) ----------------------------------------------

    def test_scan_retention_reaches_every_school(self, seeded):
        from app.services.scan_retention import purge_old_scans
        with engine.begin() as conn:
            for label in ("A", "B"):
                conn.execute(text(
                    "INSERT INTO student_check_ins (id, tenant_id, student_id, checked_at, direction, source, created_at, updated_at) "
                    "SELECT gen_random_uuid(), tenant_id, id, now() - interval '400 days', 'IN', 'KIOSK', now(), now() "
                    "FROM students WHERE tenant_id = :t LIMIT 1"), {"t": seeded[label]["id"]})
        count = "SELECT count(*) FROM student_check_ins WHERE tenant_id = :t AND checked_at < now() - interval '365 days'"
        assert _admin_scalar(count, t=seeded["A"]["id"]) == _admin_scalar(count, t=seeded["B"]["id"]) == 1
        purge_old_scans(365)
        assert _admin_scalar(count, t=seeded["A"]["id"]) == _admin_scalar(count, t=seeded["B"]["id"]) == 0
