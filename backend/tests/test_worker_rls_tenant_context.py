"""PostgreSQL integration tests for worker RLS tenant-context propagation
(app/core/database.py::worker_db_session/platform_db_session/
switch_tenant_context/reset_tenant_context, and their use in
app/workers/tasks.py) - the ARQ-workers security pass described in
docs/POSTGRES_APP_ROLE.md.

Why this file exists: HTTP requests get their RLS tenant context from
TenantMiddleware + get_db() on every request. ARQ workers have no HTTP
cycle, so several jobs used to open `SessionLocal()` directly with no
tenant context at all - invisible under a superuser/BYPASSRLS database
role, but a real production bug once the connection is genuinely
NOSUPERUSER NOBYPASSRLS (the `schoolflow_app` role from PR #259).

These tests run against a REAL PostgreSQL 16 instance using a disposable,
genuinely restricted role created inline (same pattern as
test_rls_current_tenant_uuid_cast_migration.py and
test_rls_platform_bypass_migration.py) - a superuser bypasses RLS
unconditionally, so testing against the admin/superuser engine would
prove nothing.

To exercise the ACTUAL worker_db_session()/platform_db_session()
functions (not a reimplementation of them) against that restricted role,
this file monkeypatches the module-level `SessionLocal` name inside
app.core.database for the duration of each test to a sessionmaker bound
to a restricted-role engine. worker_db_session()/platform_db_session()
call `SessionLocal()` by looking up that name in their own module's
globals at call time, so this swap exercises the real code path end to
end - including one call that runs an actual app/workers/tasks.py job
function (purge_expired_idempotency_keys), not just the bare helper.
"""
from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event, Lock
from unittest.mock import Mock

import pytest

from conftest import get_test_client

client = get_test_client()

import app.core.database as db_module  # noqa: E402
from app.core.database import (  # noqa: E402
    TenantContextError,
    engine,
    platform_db_session,
    reset_tenant_context,
    switch_tenant_context,
    worker_db_session,
)
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402
from sqlalchemy.pool import NullPool, StaticPool  # noqa: E402

from app.models.notification_event import NotificationEvent  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services import whatsapp_service  # noqa: E402
from app.services.notifications import WhatsAppSender  # noqa: E402
from app.workers.tasks import retry_failed_notifications  # noqa: E402

requires_postgres = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Row-Level Security is PostgreSQL-specific.",
)

RESTRICTED_ROLE = "test_worker_rls_restricted_role"
RESTRICTED_PASSWORD = "test-only-restricted-role-password"  # noqa: S105 — disposable, local test DB only


def _make_tenant(admin_conn, name: str = "Worker RLS test tenant") -> str:
    tenant_id = str(uuid.uuid4())
    admin_conn.execute(
        text(
            "INSERT INTO tenants (id, name, slug, type, country, is_active, settings, created_at, updated_at) "
            "VALUES (:id, :name, :slug, 'primary', 'GN', true, '{}', now(), now())"
        ),
        {"id": tenant_id, "name": name, "slug": f"worker-rls-{tenant_id[:8]}"},
    )
    return tenant_id


def _make_job(admin_conn, tenant_id: str | None, job_type: str = "test_job") -> str:
    job_id = str(uuid.uuid4())
    admin_conn.execute(
        text("INSERT INTO jobs (id, tenant_id, job_type, status) VALUES (:id, :tid, :jt, 'RUNNING')"),
        {"id": job_id, "tid": tenant_id, "jt": job_type},
    )
    return job_id


@requires_postgres
class TestWorkerRlsTenantContext:
    """All tests below share one disposable restricted role and one
    restricted-only SessionLocal, swapped into app.core.database for the
    duration of each test so worker_db_session()/platform_db_session()
    genuinely run as a NOSUPERUSER NOBYPASSRLS connection."""

    @pytest.fixture(scope="class")
    def restricted_role(self):
        with engine.connect() as setup_conn:
            try:
                setup_conn.execute(
                    text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{RESTRICTED_ROLE}"')
                )
                setup_conn.commit()
            except Exception:
                setup_conn.rollback()
            setup_conn.execute(text(f'DROP ROLE IF EXISTS "{RESTRICTED_ROLE}"'))
            setup_conn.execute(
                text(
                    f'CREATE ROLE "{RESTRICTED_ROLE}" LOGIN PASSWORD \'{RESTRICTED_PASSWORD}\' '
                    "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE"
                )
            )
            setup_conn.execute(
                text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{RESTRICTED_ROLE}"')
            )
            setup_conn.commit()

        yield RESTRICTED_ROLE

        with engine.connect() as cleanup_conn:
            cleanup_conn.execute(
                text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{RESTRICTED_ROLE}"')
            )
            cleanup_conn.execute(text(f'DROP ROLE IF EXISTS "{RESTRICTED_ROLE}"'))
            cleanup_conn.commit()

    @pytest.fixture
    def restricted_session_local(self, restricted_role, monkeypatch):
        """Swap app.core.database.SessionLocal for a sessionmaker bound to
        the restricted role, using a single-connection StaticPool so a
        test can deliberately force two worker_db_session()/
        platform_db_session() calls to reuse the exact same physical
        connection (the pool-contamination scenario)."""
        url = make_url(engine.url.render_as_string(hide_password=False))
        restricted_url = url.set(username=RESTRICTED_ROLE, password=RESTRICTED_PASSWORD)
        restricted_engine = create_engine(
            restricted_url.render_as_string(hide_password=False), poolclass=StaticPool
        )

        with restricted_engine.connect() as conn:
            is_super, bypasses_rls = conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).one()
            assert not is_super, "test setup bug: restricted role is a superuser"
            assert not bypasses_rls, "test setup bug: restricted role has BYPASSRLS"

        restricted_sessionmaker = sessionmaker(bind=restricted_engine, autocommit=False, autoflush=False)
        monkeypatch.setattr(db_module, "SessionLocal", restricted_sessionmaker)

        yield restricted_sessionmaker

        restricted_engine.dispose()

    # -- role validation (also covers exit-criteria item from task #33) ----

    def test_restricted_role_is_not_superuser_and_does_not_bypass_rls(self, restricted_role):
        url = make_url(engine.url.render_as_string(hide_password=False)).set(
            username=RESTRICTED_ROLE, password=RESTRICTED_PASSWORD
        )
        restricted_engine = create_engine(url.render_as_string(hide_password=False))
        try:
            with restricted_engine.connect() as conn:
                rolname, rolsuper, rolbypassrls = conn.execute(
                    text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                ).one()
                assert rolname == RESTRICTED_ROLE
                assert rolsuper is False
                assert rolbypassrls is False
        finally:
            restricted_engine.dispose()

    def test_restricted_role_cannot_run_ddl(self, restricted_role):
        url = make_url(engine.url.render_as_string(hide_password=False)).set(
            username=RESTRICTED_ROLE, password=RESTRICTED_PASSWORD
        )
        restricted_engine = create_engine(url.render_as_string(hide_password=False))
        try:
            with restricted_engine.connect() as conn:
                for stmt in (
                    "CREATE TABLE _ddl_probe (id int)",
                    "ALTER TABLE jobs ADD COLUMN _ddl_probe int",
                    "DROP TABLE jobs",
                ):
                    conn.rollback()
                    with pytest.raises(Exception):
                        conn.execute(text(stmt))
                        conn.commit()
                    conn.rollback()
        finally:
            restricted_engine.dispose()

    # -- tenant A / tenant B isolation --------------------------------------

    def test_tenant_a_reads_its_own_job(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A")
            job_a = _make_job(admin_conn, tenant_a)

        with worker_db_session(tenant_a) as db:
            row = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
        assert row is not None

    def test_tenant_a_cannot_read_tenant_bs_job(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (read)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (read)")
            job_b = _make_job(admin_conn, tenant_b)

        with worker_db_session(tenant_a) as db:
            row = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
        assert row is None, "tenant A must never see tenant B's job row"

    def test_tenant_a_cannot_modify_tenant_bs_job(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (modify)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (modify)")
            job_b = _make_job(admin_conn, tenant_b)

        with worker_db_session(tenant_a) as db:
            result = db.execute(
                text("UPDATE jobs SET status = 'FAILED' WHERE id = :id"), {"id": job_b}
            )
            assert result.rowcount == 0, "tenant A must not be able to modify tenant B's job row"

        with engine.connect() as admin_conn:
            status = admin_conn.execute(
                text("SELECT status FROM jobs WHERE id = :id"), {"id": job_b}
            ).scalar()
        assert status == "RUNNING", "tenant B's row must be untouched"

    def test_tenant_a_cannot_delete_tenant_bs_job(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (delete)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (delete)")
            job_b = _make_job(admin_conn, tenant_b)

        with worker_db_session(tenant_a) as db:
            result = db.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_b})
            assert result.rowcount == 0, "tenant A must not be able to delete tenant B's job row"

        with engine.connect() as admin_conn:
            row = admin_conn.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
        assert row is not None, "tenant B's row must still exist"

    # -- fail-closed ---------------------------------------------------------

    def test_missing_tenant_id_fails_closed(self, restricted_session_local):
        with pytest.raises(TenantContextError):
            with worker_db_session(None):
                pytest.fail("worker_db_session(None) must never yield a session")

    def test_empty_tenant_id_fails_closed(self, restricted_session_local):
        with pytest.raises(TenantContextError):
            with worker_db_session(""):
                pytest.fail("worker_db_session('') must never yield a session")

    def test_invalid_tenant_id_fails_closed(self, restricted_session_local):
        with pytest.raises(TenantContextError):
            with worker_db_session("not-a-uuid"):
                pytest.fail("worker_db_session() must reject a non-UUID tenant_id")

    def test_nonexistent_tenant_id_fails_closed_with_no_leak(self, restricted_session_local):
        with engine.begin() as admin_conn:
            _make_job(admin_conn, None, job_type="platform_job_for_leak_check")

        fake_tenant = str(uuid.uuid4())
        with pytest.raises(TenantContextError):
            with worker_db_session(fake_tenant):
                pytest.fail("worker_db_session() must reject a tenant_id with no matching row")

    # -- connection pool non-contamination -----------------------------------

    def test_pool_reuse_does_not_leak_tenant_a_context_into_tenant_b(self, restricted_session_local):
        """Force two worker_db_session() calls to use the exact same
        physical connection (StaticPool == one connection total) and prove
        the second call's tenant B never sees anything set up for tenant A."""
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (pool)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (pool)")
            job_a = _make_job(admin_conn, tenant_a)
            job_b = _make_job(admin_conn, tenant_b)

        with worker_db_session(tenant_a) as db:
            row = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
            assert row is not None

        # Same StaticPool connection, different tenant - job A must now be
        # invisible and job B must be exactly what this session can see.
        with worker_db_session(tenant_b) as db:
            leaked = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
            assert leaked is None, "tenant A's context leaked into a reused connection for tenant B"
            own = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
            assert own is not None

    def test_pool_reuse_platform_then_worker_does_not_leak(self, restricted_session_local):
        """platform_db_session() (no context) followed by worker_db_session()
        (tenant A) on the same reused connection must end with tenant A's
        context active, not a stale "no tenant" bypass."""
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (platform->worker)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (platform->worker)")
            job_b = _make_job(admin_conn, tenant_b)

        with platform_db_session() as db:
            db.execute(text("SELECT 1"))

        with worker_db_session(tenant_a) as db:
            leaked = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
            assert leaked is None, "platform_db_session()'s bypass leaked into a subsequent worker_db_session()"

    # -- rollback / session lifecycle ----------------------------------------

    def test_exception_inside_worker_db_session_rolls_back(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (rollback)")
            job_a = _make_job(admin_conn, tenant_a)

        class _Boom(Exception):
            pass

        with pytest.raises(_Boom):
            with worker_db_session(tenant_a) as db:
                db.execute(text("UPDATE jobs SET status = 'FAILED' WHERE id = :id"), {"id": job_a})
                raise _Boom("simulated job failure mid-transaction")

        with engine.connect() as admin_conn:
            status = admin_conn.execute(
                text("SELECT status FROM jobs WHERE id = :id"), {"id": job_a}
            ).scalar()
        assert status == "RUNNING", "worker_db_session() must roll back on exception, not commit a partial write"

    def test_session_is_closed_after_exception(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (close)")

        captured = {}

        class _Boom(Exception):
            pass

        with pytest.raises(_Boom):
            with worker_db_session(tenant_a) as db:
                captured["db"] = db
                raise _Boom("simulated failure")

        # close() releases the connection back to the pool and ends the
        # transaction - it does not make the Session object itself raise on
        # reuse (SQLAlchemy would just open a fresh one), so the meaningful
        # assertion is that no transaction/connection is still held open.
        assert not captured["db"].in_transaction()

    def test_arq_retry_preserves_correct_tenant_across_attempts(self, restricted_session_local):
        """Simulates ARQ re-invoking a failed job: the same tenant_id must
        still resolve to the same tenant's context on the retry, and must
        not have been corrupted by the first (failed) attempt's cleanup."""
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (retry)")
            job_a = _make_job(admin_conn, tenant_a)

        class _Boom(Exception):
            pass

        with pytest.raises(_Boom):
            with worker_db_session(tenant_a) as db:
                db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a})
                raise _Boom("attempt 1 fails")

        # Retry: identical tenant_id, must still see its own tenant's data.
        with worker_db_session(tenant_a) as db:
            row = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
        assert row is not None, "retry with the same tenant_id must still resolve that tenant's context"

    # -- switch_tenant_context / reset_tenant_context (multi-tenant sweep jobs) --

    def test_switch_tenant_context_moves_between_tenants_on_one_session(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (switch)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (switch)")
            job_a = _make_job(admin_conn, tenant_a)
            job_b = _make_job(admin_conn, tenant_b)

        with platform_db_session() as db:
            switch_tenant_context(db, tenant_a)
            row_a = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
            leaked_b = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
            assert row_a is not None
            assert leaked_b is None
            reset_tenant_context(db)

            switch_tenant_context(db, tenant_b)
            row_b = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_b}).fetchone()
            leaked_a = db.execute(text("SELECT id FROM jobs WHERE id = :id"), {"id": job_a}).fetchone()
            assert row_b is not None
            assert leaked_a is None
            reset_tenant_context(db)

    # -- notification / WhatsApp-shaped tenant-scoped table ------------------

    def test_tenant_isolation_on_notification_events(self, restricted_session_local):
        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (notif)")
            tenant_b = _make_tenant(admin_conn, "Tenant B (notif)")
            event_b = str(uuid.uuid4())
            admin_conn.execute(
                text(
                    "INSERT INTO notification_events "
                    "(id, tenant_id, channel, event_type, status, payload_json, created_at, retry_count) "
                    "VALUES (:id, :tid, 'whatsapp', 'test_event', 'PENDING', '{}', now(), 0)"
                ),
                {"id": event_b, "tid": tenant_b},
            )

        with worker_db_session(tenant_a) as db:
            leaked = db.execute(
                text("SELECT id FROM notification_events WHERE id = :id"), {"id": event_b}
            ).fetchone()
        assert leaked is None, "tenant A must not see tenant B's notification_events row"

    # -- genuine end-to-end: enqueue-shaped call into a real tasks.py job -----

    def test_end_to_end_purge_expired_idempotency_keys_under_restricted_role(
        self, restricted_session_local
    ):
        """Not an isolated helper test: this calls the ACTUAL
        app.workers.tasks.purge_expired_idempotency_keys() job function -
        the same one ARQ's cron schedule invokes - with SessionLocal
        pointed at the restricted role, proving the real job runs cleanly
        against a NOSUPERUSER NOBYPASSRLS connection end to end."""
        import asyncio

        from app.workers import tasks

        with engine.begin() as admin_conn:
            tenant_a = _make_tenant(admin_conn, "Tenant A (idempotency)")
            user_id = str(uuid.uuid4())
            admin_conn.execute(
                text(
                    "INSERT INTO users "
                    "(id, email, username, tenant_id, created_at, updated_at, mfa_enabled, must_change_password) "
                    "VALUES (:id, :email, :username, :tid, now(), now(), false, false)"
                ),
                {"id": user_id, "email": f"{user_id[:8]}@example.test", "username": f"u{user_id[:8]}", "tid": tenant_a},
            )
            expired_id = str(uuid.uuid4())
            live_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            admin_conn.execute(
                text(
                    "INSERT INTO idempotency_keys "
                    "(id, key, tenant_id, user_id, method, endpoint, request_hash, response_json, "
                    "status_code, created_at, expires_at) "
                    "VALUES (:id, :key, :tid, :uid, 'POST', '/x', 'h', '{}', 200, :created, :expires)"
                ),
                {
                    "id": expired_id, "key": f"expired-{expired_id[:8]}", "tid": tenant_a,
                    "uid": user_id, "created": now - timedelta(hours=48),
                    "expires": now - timedelta(hours=24),
                },
            )
            admin_conn.execute(
                text(
                    "INSERT INTO idempotency_keys "
                    "(id, key, tenant_id, user_id, method, endpoint, request_hash, response_json, "
                    "status_code, created_at, expires_at) "
                    "VALUES (:id, :key, :tid, :uid, 'POST', '/x', 'h', '{}', 200, :created, :expires)"
                ),
                {
                    "id": live_id, "key": f"live-{live_id[:8]}", "tid": tenant_a,
                    "uid": user_id, "created": now, "expires": now + timedelta(hours=24),
                },
            )

        result = asyncio.run(tasks.purge_expired_idempotency_keys({}))
        assert result["deleted"] >= 1

        with engine.connect() as admin_conn:
            expired_row = admin_conn.execute(
                text("SELECT id FROM idempotency_keys WHERE id = :id"), {"id": expired_id}
            ).fetchone()
            live_row = admin_conn.execute(
                text("SELECT id FROM idempotency_keys WHERE id = :id"), {"id": live_id}
            ).fetchone()
        assert expired_row is None, "expired key must have been purged by the real job function"
        assert live_row is not None, "non-expired key must survive the purge"

    @pytest.fixture
    def whatsapp_retry_sessions(self, restricted_session_local, monkeypatch):
        # The existing RLS fixture uses StaticPool to exercise connection reuse.
        # Concurrent workers need one physical PostgreSQL connection each.
        worker_engine = create_engine(
            restricted_session_local.kw["bind"].url, poolclass=NullPool,
        )
        sessions = sessionmaker(bind=worker_engine, autoflush=False)
        monkeypatch.setattr(db_module, "SessionLocal", sessions)
        try:
            yield sessions
        finally:
            worker_engine.dispose()

    @pytest.fixture
    def whatsapp_retry_events(self, whatsapp_retry_sessions):
        tenant_ids = []
        events = []
        try:
            phones = ("+12025550101", "+12025550102")
            with engine.begin() as conn:
                for _ in phones:
                    tenant_id = _make_tenant(conn, "C02 WhatsApp synthetic tenant")
                    tenant_ids.append(tenant_id)
                    conn.execute(
                        text("UPDATE tenants SET settings = :settings WHERE id = :id"),
                        {
                            "settings": '{"whatsappAccessToken":"test-only","whatsappPhoneId":"1"}',
                            "id": tenant_id,
                        },
                    )
            for tenant_id, phone in zip(tenant_ids, phones):
                with worker_db_session(tenant_id) as db:
                    suffix = uuid.uuid4().hex[:12]
                    user = User(
                        tenant_id=tenant_id, email=f"{suffix}@example.test",
                        username=f"wa-{suffix}", password_hash="x",
                        first_name="Synthetic", last_name="Parent", phone=phone,
                        is_active=True,
                    )
                    db.add(user)
                    db.flush()
                    event = NotificationEvent(
                        tenant_id=tenant_id, parent_id=user.id,
                        channel="whatsapp", status="FAILED", retry_count=1,
                        event_type="payment_reminder",
                        template_name=WhatsAppSender.TEMPLATES["payment_reminder"],
                        payload_json={"body_vars": ["synthetic"]},
                    )
                    db.add(event)
                    db.flush()
                    events.append((tenant_id, event.id, phone))
            yield events
        finally:
            with engine.begin() as conn:
                for tenant_id in tenant_ids:
                    conn.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": tenant_id})

    @staticmethod
    def _assert_one_whatsapp_send(tenant_id, event_id, calls, results, phone):
        assert all("error" not in result for result in results), results
        assert all(destination == phone for destination in calls), calls
        with worker_db_session(tenant_id) as db:
            source = db.get(NotificationEvent, event_id)
            attempts = db.query(NotificationEvent).filter_by(
                tenant_id=tenant_id, status="SENT",
            ).all()
            source_status = source.status
            attempt_values = [
                (row.provider_message_id, dict(row.payload_json), row.retry_count)
                for row in attempts
            ]
        assert source_status == "CANCELED"
        assert attempt_values == [(
            f"wamid.c02-{tenant_id}-1",
            {
                "body_vars": ["synthetic"],
                "retry_of_event_id": str(event_id),
                "retry_attempt": 2,
            },
            2,
        )]
        assert sum(result["retried"] for result in results) == 1
        assert len(calls) == 1

    def test_whatsapp_retry_sends_only_once_sequentially(self, whatsapp_retry_events, monkeypatch):
        (tenant_id, event_id, phone), _ = whatsapp_retry_events
        calls = []

        def send(_sender, *, to_phone, **_kwargs):
            calls.append(to_phone)
            return True, f"wamid.c02-{tenant_id}-{len(calls)}", None

        monkeypatch.setattr(WhatsAppSender, "send_smart_full", send)
        first = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))
        assert first.get("retried") == 1 and calls == [phone]
        second = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))

        self._assert_one_whatsapp_send(tenant_id, event_id, calls, [first, second], phone)

    def test_whatsapp_retry_sends_only_once_concurrently(self, whatsapp_retry_events, monkeypatch):
        (tenant_id, event_id, phone), _ = whatsapp_retry_events
        first_at_provider = Event()
        second_finished = Event()
        call_lock = Lock()
        calls = []

        def send(_sender, *, to_phone, **_kwargs):
            with call_lock:
                calls.append(to_phone)
                number = len(calls)
            if number == 1:
                first_at_provider.set()
                assert second_finished.wait(15), "second retry did not finish during the first provider call"
            return True, f"wamid.c02-{tenant_id}-{number}", None

        def run_second():
            try:
                return asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))
            finally:
                second_finished.set()

        monkeypatch.setattr(WhatsAppSender, "send_smart_full", send)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(lambda: asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id)))
            assert first_at_provider.wait(15), "first retry never reached the provider"
            second = pool.submit(run_second)
            results = [first.result(timeout=20), second.result(timeout=20)]

        self._assert_one_whatsapp_send(tenant_id, event_id, calls, results, phone)

    def test_whatsapp_retry_isolates_tenants(self, whatsapp_retry_events, monkeypatch):
        (tenant_a, _, phone_a), (tenant_b, failed_b, _) = whatsapp_retry_events
        sender = Mock(return_value=(True, "wamid.c02-tenant-a", None))
        monkeypatch.setattr(WhatsAppSender, "send_smart_full", sender)

        with worker_db_session(tenant_a) as db:
            assert db.get(NotificationEvent, failed_b) is None
        result = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_a))

        assert "error" not in result and result["retried"] == 1
        assert sender.call_count == 1
        assert sender.call_args.kwargs["to_phone"] == phone_a
        with worker_db_session(tenant_b) as db:
            event = db.get(NotificationEvent, failed_b)
            assert (event.status, event.retry_count) == ("FAILED", 1)
            assert db.query(NotificationEvent).filter_by(tenant_id=tenant_b).count() == 1

    def test_whatsapp_retry_timeout_is_not_blindly_resent(self, whatsapp_retry_events, monkeypatch):
        (tenant_id, event_id, phone), _ = whatsapp_retry_events
        calls = []

        def timeout(_sender, *, to_phone, **_kwargs):
            calls.append(to_phone)
            raise TimeoutError("provider response lost")

        monkeypatch.setattr(WhatsAppSender, "send_smart_full", timeout)
        first = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))
        second = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))

        assert calls == [phone]
        assert first["uncertain"] == 1
        assert second["retried"] == second["failed"] == second["uncertain"] == 0
        with worker_db_session(tenant_id) as db:
            source = db.get(NotificationEvent, event_id)
            uncertain = db.query(NotificationEvent).filter_by(
                tenant_id=tenant_id, status="QUEUED",
            ).one()
            source_status = source.status
            uncertain_values = (
                uncertain.retry_count,
                dict(uncertain.payload_json),
                uncertain.error_reason,
            )
        assert source_status == "CANCELED"
        assert uncertain_values[0] == 2
        assert uncertain_values[1]["retry_of_event_id"] == str(event_id)
        assert "incertain" in uncertain_values[2]

    def test_whatsapp_retry_rolls_back_and_closes_session(self, whatsapp_retry_events, monkeypatch):
        (tenant_id, event_id, _), _ = whatsapp_retry_events
        lifecycle = []
        dispatch_session = None

        class TrackedSession(Session):
            def rollback(self):
                super().rollback()
                if self is dispatch_session:
                    lifecycle.append("rollback")

            def close(self):
                super().close()
                if self is dispatch_session:
                    lifecycle.append("close")

        bind = db_module.SessionLocal.kw["bind"]
        monkeypatch.setattr(
            db_module, "SessionLocal", sessionmaker(bind=bind, class_=TrackedSession, autoflush=False),
        )
        sender = Mock(side_effect=AssertionError("unexpected provider call"))
        monkeypatch.setattr(WhatsAppSender, "send_smart_full", sender)

        def fail_before_service_commit(db, **_kwargs):
            nonlocal dispatch_session
            dispatch_session = db
            event = db.get(NotificationEvent, event_id)
            event.error_reason = "uncommitted change"
            db.flush()
            raise RuntimeError("C02 forced rollback")

        monkeypatch.setattr(whatsapp_service, "send_whatsapp_template", fail_before_service_commit)
        result = asyncio.run(retry_failed_notifications({}, tenant_id=tenant_id))

        assert result.get("error") == "C02 forced rollback"
        assert lifecycle == ["rollback", "close"]
        sender.assert_not_called()
        with worker_db_session(tenant_id) as db:
            event = db.get(NotificationEvent, event_id)
            assert (event.status, event.retry_count, event.error_reason) == ("FAILED", 1, None)
