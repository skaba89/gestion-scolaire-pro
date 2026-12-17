"""Cross-tenant isolation for GET /tenants/{tenant_id}/ (Tech Lead audit, Phase 1)."""
import uuid

import pytest

from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402

HEADERS = {"Authorization": "Bearer mock-token"}


def _make_tenant(name: str) -> str:
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(
            id=tenant_id,
            name=name,
            slug=f"isolation-{tenant_id[:8]}",
            type="SCHOOL",
            country="GN",
            is_active=True,
            settings={},
        ))
        db.commit()
    return tenant_id


def _as(user: dict):
    app.dependency_overrides[get_current_user] = lambda: user
    return client


def test_tenant_admin_cannot_read_another_tenant():
    tenant_a = _make_tenant("École A")
    tenant_b = _make_tenant("École B")
    admin_a = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_a}

    try:
        resp = _as(admin_a).get(f"/api/v1/tenants/{tenant_b}/", headers=HEADERS)
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_tenant_admin_can_read_own_tenant():
    tenant_a = _make_tenant("École A2")
    admin_a = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_a}

    try:
        resp = _as(admin_a).get(f"/api/v1/tenants/{tenant_a}/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == tenant_a
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_super_admin_can_read_any_tenant():
    tenant_a = _make_tenant("École A3")
    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}

    try:
        resp = _as(super_admin).get(f"/api/v1/tenants/{tenant_a}/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == tenant_a
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_create_tenant_requires_tenants_write_permission():
    """A role without tenants:write (e.g. STUDENT) must not be able to create tenants.

    Regression test for a broken dependency
    (`_perm: None = Depends(lambda: require_permission("tenants:write"))`)
    that silently skipped the permission check entirely.
    """
    student = {"id": str(uuid.uuid4()), "roles": ["STUDENT"], "tenant_id": str(uuid.uuid4())}
    payload = {"name": "École Non Autorisée", "slug": f"unauthorized-{uuid.uuid4().hex[:8]}", "type": "primary"}

    try:
        resp = _as(student).post("/api/v1/tenants/", json=payload, headers=HEADERS)
        assert resp.status_code == 403, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        assert db.query(Tenant).filter(Tenant.slug == payload["slug"]).first() is None


def test_create_tenant_rejects_invalid_type():
    """Institutional-readiness audit (2026-09): TenantCreate.type accepted
    any string — POST /tenants/ never validated it, unlike /auth/register-
    school/ which restricts to the same 5-value set both admin wizards
    (CreateTenant.tsx, CreateTenantWithAdmin.tsx) actually send."""
    admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    payload = {
        "name": "École Type Invalide", "slug": f"bad-type-{uuid.uuid4().hex[:8]}",
        "type": "not_a_real_type",
    }
    try:
        resp = _as(admin).post("/api/v1/tenants/", json=payload, headers=HEADERS)
        assert resp.status_code == 422, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        assert db.query(Tenant).filter(Tenant.slug == payload["slug"]).first() is None


def test_create_tenant_does_not_enroll_super_admin_as_tenant_admin():
    """Regression test: POST /tenants/ used to unconditionally set the
    calling user's tenant_id and grant them TENANT_ADMIN of the tenant they
    just created (see create_tenant() docstring: "Updates current user's
    tenant_id and assigns TENANT_ADMIN role"). That's correct for the
    self-service flow (a brand-new user creating their own school), but when
    the caller is SUPER_ADMIN — a platform-level account that must keep
    tenant_id=NULL (see CLAUDE.md) — it corrupted the account: tenant_id got
    overwritten and it accumulated one spurious TENANT_ADMIN role per tenant
    ever created via this endpoint. This actually happened to the real
    bootstrap admin@schoolflow.local account during E2E testing and had to
    be repaired manually in the dev database.
    """
    from app.models.user import User

    super_admin_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(User(
            id=super_admin_id,
            tenant_id=None,
            email=f"super-{uuid.uuid4().hex[:8]}@example.com",
            username=f"super-{uuid.uuid4().hex[:8]}",
            first_name="Super",
            last_name="Admin",
            password_hash="x",
            is_active=True,
            is_verified=True,
        ))
        db.commit()

    super_admin = {"id": super_admin_id, "roles": ["SUPER_ADMIN"], "tenant_id": None}
    slug = f"no-enroll-{uuid.uuid4().hex[:8]}"
    try:
        resp = _as(super_admin).post(
            "/api/v1/tenants/",
            json={"name": "Ecole Sans Enrolement Admin", "slug": slug, "type": "primary"},
            headers=HEADERS,
        )
        assert resp.status_code == 201, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        from app.models.user import User
        from app.models.user_role import UserRole

        user_row = db.query(User).filter(User.id == super_admin_id).first()
        assert user_row.tenant_id is None, "SUPER_ADMIN's tenant_id must stay NULL after creating a tenant"

        roles = db.query(UserRole).filter(UserRole.user_id == super_admin_id).all()
        assert roles == [], "SUPER_ADMIN must not be granted TENANT_ADMIN of a tenant it created on behalf of others"


def test_director_can_write_levels_and_subjects():
    """Regression test: DIRECTOR's frontend UI shows levels:manage/subjects:manage
    (src/lib/permissions.ts) but the backend previously granted no matching
    levels:write/subjects:write, so DIRECTOR's edit buttons always 403'd.
    See docs/PERMISSIONS_MATRIX.md.
    """
    tenant_id = _make_tenant("École Director")
    director = {"id": str(uuid.uuid4()), "roles": ["DIRECTOR"], "tenant_id": tenant_id}

    try:
        resp = _as(director).post(
            "/api/v1/tenants/onboarding/levels/",
            json=["6ème", "5ème"],
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text

        resp = _as(director).post(
            "/api/v1/tenants/onboarding/subjects/",
            json=[{"name": "Mathématiques"}],
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_department_head_can_write_subjects():
    """Regression test (institutional-readiness audit, 2026-09): DEPARTMENT_HEAD's
    frontend UI shows subjects:manage (src/lib/permissions.ts) and ROLE_PERMISSIONS
    explicitly grants it subjects:write — but every write endpoint in
    backend/app/api/v1/endpoints/academic/subjects.py checked settings:write, not
    subjects:write, and DEPARTMENT_HEAD only has settings:read. Its "edit subject"
    button always 403'd despite the permission grant existing. See
    docs/PERMISSIONS_MATRIX.md.

    Distinct from test_director_can_write_levels_and_subjects above, which
    covers the one-time onboarding wizard (POST /tenants/onboarding/...) — a
    different router with its own, already-correct subjects:write/levels:write
    checks. This test covers the ongoing subject-management CRUD used after
    onboarding.
    """
    tenant_id = _make_tenant("École Department Head")
    head = {"id": str(uuid.uuid4()), "roles": ["DEPARTMENT_HEAD"], "tenant_id": tenant_id}

    try:
        resp = _as(head).post(
            "/api/v1/subjects/",
            json={"name": "Physique-Chimie"},
            headers=HEADERS,
        )
        assert resp.status_code == 201, resp.text
        subject_id = resp.json()["id"]

        resp = _as(head).put(
            f"/api/v1/subjects/{subject_id}/",
            json={"name": "Physique-Chimie (renommé)"},
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text

        resp = _as(head).delete(f"/api/v1/subjects/{subject_id}/", headers=HEADERS)
        assert resp.status_code == 204, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_teacher_still_cannot_write_subjects():
    """TEACHER has subjects:read but no subjects:write on either side — the
    fix above must not accidentally widen access beyond DEPARTMENT_HEAD."""
    tenant_id = _make_tenant("École Teacher Subjects")
    teacher = {"id": str(uuid.uuid4()), "roles": ["TEACHER"], "tenant_id": tenant_id}

    try:
        resp = _as(teacher).post(
            "/api/v1/subjects/",
            json={"name": "Ne devrait pas passer"},
            headers=HEADERS,
        )
        assert resp.status_code == 403, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_public_slug_endpoint_never_returns_settings():
    """GET /tenants/slug/{slug}/ is unauthenticated -- must never leak
    tenant.settings (security config, MEN Guinee data, signature URLs, ...).
    """
    tenant_id = _make_tenant("Ecole Publique")
    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        tenant.settings = {
            "security": {"two_factor_required": True},
            "director_name": "Secret Director",
            "signature_url": "https://example.com/secret-signature.png",
        }
        slug = tenant.slug
        db.commit()

    resp = client.get(f"/api/v1/tenants/slug/{slug}/")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "settings" not in body
    assert "director_name" not in body
    assert "signature_url" not in body
    assert body["slug"] == slug


def test_tenant_infos_endpoint_resolves_current_tenant():
    tenant_id = _make_tenant("Ecole Infos")
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}

    try:
        resp = _as(admin).get("/api/v1/tenants/INFOS/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == tenant_id
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_men_guinea_rapport_resolves_current_tenant():
    tenant_id = _make_tenant("Ecole MEN")
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}

    try:
        resp = _as(admin).get("/api/v1/tenants/men-guinea/rapport/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_men_guinea_settings_endpoint_not_shadowed_by_tenant_id_route():
    """Régression : GET/PATCH /tenants/men-guinea/ (un seul segment) était
    enregistré APRES GET/PATCH /tenants/{tenant_id}/ dans le fichier, or
    FastAPI matche les routes dans l'ordre d'enregistrement. "men-guinea"
    matchait donc le pattern {tenant_id} en premier, échouait la validation
    UUID, et renvoyait 422 au lieu d'atteindre le vrai handler -- trouvé en
    rejouant le dashboard ministère en navigateur (jamais couvert par un
    test, car /rapport/ a deux segments et ne collisionne pas)."""
    tenant_id = _make_tenant("Ecole MEN Settings")
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}

    try:
        resp = _as(admin).get("/api/v1/tenants/men-guinea/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert "_compliance_score" in resp.json()

        resp = _as(admin).patch(
            "/api/v1/tenants/men-guinea/",
            json={"region_academique": "Conakry"},
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["region_academique"] == "Conakry"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_tenant_admin_can_declare_region_prefecture_commune():
    """Régression : la colonne `region` existait depuis la Phase 2 mais
    n'était settable nulle part dans l'API -- une école ne pouvait jamais
    déclarer sa propre région, ce qui rendait le narrowing REGIONAL_DIRECTOR
    invérifiable en conditions réelles. Trouvé en câblant PREFECTURE_ADMIN/
    COMMUNE_ADMIN (Phase 5) sur le même modèle."""
    tenant_id = _make_tenant("Ecole Geo")
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}

    try:
        resp = _as(admin).patch(
            f"/api/v1/tenants/{tenant_id}/",
            json={"region": "Kankan", "prefecture": "Kankan", "commune": "Kankan-Centre"},
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["region"] == "Kankan"
        assert body["prefecture"] == "Kankan"
        assert body["commune"] == "Kankan-Centre"

        resp = _as(admin).get(f"/api/v1/tenants/{tenant_id}/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["region"] == "Kankan"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_full_onboarding_cycle_still_works_for_tenant_admin():
    """End-to-end regression: levels -> subjects -> complete, all via
    resolve_current_tenant_id, must still succeed for a normal TENANT_ADMIN.
    """
    tenant_id = _make_tenant("Ecole Onboarding")
    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}

    try:
        resp = _as(admin).post(
            "/api/v1/tenants/onboarding/levels/", json=["Lycee"], headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text

        resp = _as(admin).post(
            "/api/v1/tenants/onboarding/subjects/",
            json=[{"name": "Francais"}],
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text

        resp = _as(admin).patch(
            "/api/v1/tenants/onboarding/complete/",
            json={"director_name": "M. Test", "signature_url": "https://example.com/sig.png"},
            headers=HEADERS,
        )
        assert resp.status_code == 200, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        assert tenant.settings.get("onboarding_completed") is True


def test_get_settings_tenant_admin_receives_own_settings():
    tenant_id = _make_tenant("Ecole Settings A")
    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        tenant.settings = {"currency": "GNF"}
        db.commit()

    admin = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id}
    try:
        resp = _as(admin).get("/api/v1/tenants/settings/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json()["currency"] == "GNF"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_get_settings_tenant_admin_cannot_target_another_tenant_via_header():
    tenant_a = _make_tenant("Ecole Settings B")
    tenant_b = _make_tenant("Ecole Settings C")
    with SessionLocal() as db:
        db.query(Tenant).filter(Tenant.id == tenant_a).update({"settings": {"marker": "A"}})
        db.query(Tenant).filter(Tenant.id == tenant_b).update({"settings": {"marker": "B"}})
        db.commit()

    admin_a = {"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_a}
    try:
        resp = _as(admin_a).get(
            "/api/v1/tenants/settings/",
            headers={**HEADERS, "X-Tenant-ID": tenant_b},
        )
        assert resp.status_code == 200, resp.text
        # Header is ignored for non-SUPER_ADMIN: still gets their own tenant's settings
        assert resp.json()["marker"] == "A"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_get_settings_super_admin_without_header_gets_empty_dict():
    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    try:
        resp = _as(super_admin).get("/api/v1/tenants/settings/", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert resp.json() == {}
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_get_settings_super_admin_with_header_gets_targeted_tenant():
    tenant_id = _make_tenant("Ecole Settings D")
    with SessionLocal() as db:
        db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": {"marker": "targeted"}})
        db.commit()

    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    try:
        resp = _as(super_admin).get(
            "/api/v1/tenants/settings/",
            headers={**HEADERS, "X-Tenant-ID": tenant_id},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["marker"] == "targeted"
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# --- API contract: GET /tenants/ and GET /tenants/public/ (Tech Lead audit, Phase 4) ---
# Both endpoints keep response_model=List[...]; the total count is only ever
# exposed via the X-Total-Count header, never by wrapping the body in a dict
# (that used to violate response_model and crash with a 500).

def test_list_tenants_page_size_ge_100_returns_plain_list():
    _make_tenant("Ecole Liste A")
    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    try:
        resp = _as(super_admin).get("/api/v1/tenants/?page_size=100", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert isinstance(resp.json(), list)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_list_tenants_page_size_lt_100_returns_plain_list():
    _make_tenant("Ecole Liste B")
    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    try:
        resp = _as(super_admin).get("/api/v1/tenants/?page_size=10", headers=HEADERS)
        assert resp.status_code == 200, resp.text
        assert isinstance(resp.json(), list)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_list_tenants_exposes_x_total_count_in_both_cases():
    _make_tenant("Ecole Liste C")
    super_admin = {"id": str(uuid.uuid4()), "roles": ["SUPER_ADMIN"], "tenant_id": None}
    try:
        resp_full = _as(super_admin).get("/api/v1/tenants/?page_size=100", headers=HEADERS)
        assert resp_full.status_code == 200, resp_full.text
        assert "X-Total-Count" in resp_full.headers
        assert int(resp_full.headers["X-Total-Count"]) >= 1

        resp_paginated = _as(super_admin).get("/api/v1/tenants/?page_size=10", headers=HEADERS)
        assert resp_paginated.status_code == 200, resp_paginated.text
        assert "X-Total-Count" in resp_paginated.headers
        assert int(resp_paginated.headers["X-Total-Count"]) >= 1
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_list_public_tenants_page_size_ge_100_returns_plain_list():
    _make_tenant("Ecole Publique Liste A")
    resp = client.get("/api/v1/tenants/public/?page_size=100")
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)


def test_list_public_tenants_page_size_lt_100_returns_plain_list():
    _make_tenant("Ecole Publique Liste B")
    resp = client.get("/api/v1/tenants/public/?page_size=10")
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)


def test_list_public_tenants_exposes_created_at_for_recent_sort():
    """L'annuaire public trie « Plus récents » sur created_at : la carte
    publique doit le porter (il manquait, le tri restait alphabétique)."""
    name = f"Ecole Publique Recente {uuid.uuid4().hex[:8]}"
    _make_tenant(name)
    resp = client.get("/api/v1/tenants/public/", params={"q": name})
    assert resp.status_code == 200, resp.text
    cards = [c for c in resp.json() if c["name"] == name]
    assert len(cards) == 1
    assert cards[0]["created_at"]


def test_list_public_tenants_exposes_x_total_count_in_both_cases():
    _make_tenant("Ecole Publique Liste C")
    resp_full = client.get("/api/v1/tenants/public/?page_size=100")
    assert resp_full.status_code == 200, resp_full.text
    assert "X-Total-Count" in resp_full.headers
    assert int(resp_full.headers["X-Total-Count"]) >= 1

    resp_paginated = client.get("/api/v1/tenants/public/?page_size=10")
    assert resp_paginated.status_code == 200, resp_paginated.text
    assert "X-Total-Count" in resp_paginated.headers
    assert int(resp_paginated.headers["X-Total-Count"]) >= 1


def test_create_tenant_initializes_currency_timezone_locale():
    """Every new tenant (not just the full wizard) must get Guinea-consistent
    defaults in settings, matching create-with-admin's own template."""
    # create_tenant() creates a User row for the creator with this email —
    # a literal reused across runs against a persistent Postgres DB (this
    # suite isn't reset between invocations) would collide with itself.
    super_admin = {
        "id": str(uuid.uuid4()),
        "roles": ["SUPER_ADMIN"],
        "tenant_id": None,
        "email": f"super-admin-contract-test-{uuid.uuid4().hex[:8]}@example.com",
    }
    slug = f"contract-{uuid.uuid4().hex[:8]}"
    try:
        resp = _as(super_admin).post(
            "/api/v1/tenants/",
            json={"name": "Ecole Contrat Settings", "slug": slug, "type": "primary"},
            headers=HEADERS,
        )
        assert resp.status_code == 201, resp.text
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    with SessionLocal() as db:
        tenant = db.query(Tenant).filter(Tenant.slug == slug).first()
        assert tenant.settings["currency"] == "GNF"
        assert tenant.settings["timezone"] == "Africa/Conakry"
        assert tenant.settings["locale"] == "fr-GN"
        assert tenant.settings["onboarding_step"] == 1
        assert tenant.settings["onboarding_completed"] is False


# --- Phase 3: CORS must expose X-Total-Count (Tech Lead audit) -------------
# Without it in expose_headers, the browser's CORS policy strips the header
# from what JS can read — response.headers.get("x-total-count") returns null
# in the browser even though curl sees it fine (curl isn't CORS-gated).

def test_cors_exposes_x_total_count_header():
    origin = "http://localhost:3000"  # DEBUG-mode default allowed origin
    resp = client.get(
        "/api/v1/tenants/public/?page_size=10",
        headers={"Origin": origin},
    )
    assert resp.status_code == 200, resp.text
    assert "X-Total-Count" in resp.headers
    expose_headers = resp.headers.get("access-control-expose-headers", "")
    assert "X-Total-Count" in expose_headers


# --- Phase 6: TenantMiddleware exemptions narrowed to exact paths ----------
# These used to be broad prefix matches ("/tenants/settings", "/storage/",
# etc.) that only skipped RLS/tenant_id extraction in the middleware — the
# routes themselves already required Depends(get_current_user). This test
# locks in that a request with NO token still gets 401 (defense in depth:
# a future route added under one of these prefixes can't silently inherit
# an exemption meant for a different, already-authenticated endpoint).

@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/tenants/settings/"),
        ("GET", "/api/v1/tenants/security-settings/"),
        ("POST", "/api/v1/tenants/onboarding/levels/"),
        ("POST", "/api/v1/storage/upload/"),
    ],
)
def test_sensitive_routes_require_auth(method, path):
    resp = client.request(method, path)
    assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}, expected 401"


def test_public_slug_route_still_public_without_auth():
    """/tenants/slug/{slug}/ must remain reachable with no token (public
    tenant landing page lookup) — narrowing the exemptions above must not
    have collateral-damaged this genuinely public route."""
    tenant_id = _make_tenant("Ecole Middleware Public")
    with SessionLocal() as db:
        slug = db.query(Tenant).filter(Tenant.id == tenant_id).first().slug

    resp = client.get(f"/api/v1/tenants/slug/{slug}/")
    assert resp.status_code == 200, resp.text
