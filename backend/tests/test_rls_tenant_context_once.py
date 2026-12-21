"""RLS-PERF-01 : contexte lu une fois par requête, isolation strictement inchangée.

Chaque cas d'isolation est rejoué avec l'ancienne forme puis la nouvelle, sous un rôle
NOBYPASSRLS, et doit donner le même résultat.
"""
import importlib.util
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import get_test_client

get_test_client()

from app.core.database import engine  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="RLS PostgreSQL")

ROLE = "test_rls_once_role"
VERSION = Path(__file__).parents[1] / "alembic/versions/20261213_0002_rls_tenant_context_once_per_query.py"
A, B = str(uuid.uuid4()), str(uuid.uuid4())

# Colonnes propres à chaque table ; id, tenant_id, created_at et updated_at sont communs.
COLUMNS = {
    "attendance": ("student_id, date, status", "'{s}', '2026-01-05', 'PRESENT'"),
    "grades": ("student_id, score, max_score", "'{s}', 12, 20"),
    "invoices": ("student_id, invoice_number, issue_date, due_date, subtotal, total_amount",
                 "'{s}', '{n}', '2026-01-05', '2026-02-05', 100, 100"),
    "payments": ("student_id, amount, payment_date, payment_method", "'{s}', 100, '2026-01-05', 'CASH'"),
    "students": ("registration_number, first_name, last_name", "'{n}', 'Élève', 'Fictif'"),
}


def _migration(conn):
    spec = importlib.util.spec_from_file_location("rls_once", VERSION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = SimpleNamespace(get_bind=lambda: conn)
    return module


def _policies(conn):
    return conn.execute(text(
        "SELECT tablename, policyname, permissive, roles::text, cmd, qual, with_check FROM pg_policies "
        "WHERE schemaname = 'public' ORDER BY 1, 2")).all()


def _insert(conn, table, tenant, student, row_id=None):
    columns, values = COLUMNS[table]
    row_id = row_id or str(uuid.uuid4())
    values = values.format(s=student, n=row_id)
    conn.execute(text(f"INSERT INTO {table} (id, tenant_id, created_at, updated_at, {columns}) "  # noqa: S608
                      f"VALUES ('{row_id}', '{tenant}', now(), now(), {values})"))


def _as(conn, tenant):
    """Rôle runtime ; ``tenant`` None : paramètre jamais posé dans cette transaction, '' : aucun établissement."""
    if tenant is not None:
        conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant})
    conn.execute(text(f'SET LOCAL ROLE "{ROLE}"'))


@pytest.fixture()
def db():
    """Tout se passe dans une transaction annulée : politiques, rôle et données.

    Connexion neuve, hors du pool : un contexte laissé par un autre test fausserait « jamais posé ».

    Les cinq tables sont verrouillées AVANT le GRANT. Le GRANT réécrit leur ligne de
    ``pg_class`` ; une analyse concurrente (autovacuum) qui tient déjà la table attendrait
    cette ligne pendant que ``ALTER POLICY`` attend la table : interblocage (CI du
    2026-12-20). Verrou pris d'abord, l'analyse en cours est annulée par PostgreSQL ou
    n'entre plus, et aucun cycle n'est possible.
    """
    conn = create_engine(engine.url, poolclass=NullPool).connect()
    conn.execute(text(f'LOCK TABLE {", ".join(COLUMNS)} IN ACCESS EXCLUSIVE MODE'))
    conn.execute(text(f'CREATE ROLE "{ROLE}" NOLOGIN NOSUPERUSER NOBYPASSRLS'))
    conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON {", ".join(COLUMNS)} TO "{ROLE}"'))
    students = {}
    for tenant in (A, B):
        conn.execute(text(
            "INSERT INTO tenants (id, name, slug, type, country, is_active, settings, created_at, updated_at) "
            "VALUES (:id, 'École fictive', :slug, 'primary', 'GN', true, '{}', now(), now())"),
            {"id": tenant, "slug": f"rls-once-{tenant[:8]}"})
        students[tenant] = str(uuid.uuid4())
        _insert(conn, "students", tenant, None, students[tenant])
        for table in COLUMNS:
            if table != "students":
                _insert(conn, table, tenant, students[tenant])
    try:
        yield conn, students
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture(params=["avant", "apres"])
def isolated(request, db):
    conn, students = db
    migration = _migration(conn)
    (migration.downgrade if request.param == "avant" else migration.upgrade)()
    return conn, students


def _scalar_in_savepoint(conn, tenant, sql):
    with conn.begin_nested() as savepoint:
        _as(conn, tenant)
        value = conn.execute(text(sql)).scalar()
        savepoint.rollback()
    return value


@pytest.mark.parametrize("table", COLUMNS)
def test_reads_stay_isolated(isolated, table):
    conn, _ = isolated
    own = f"SELECT string_agg(DISTINCT tenant_id::text, ',') FROM {table}"  # noqa: S608
    assert _scalar_in_savepoint(conn, A, own) == A
    assert _scalar_in_savepoint(conn, B, own) == B
    nothing = f"SELECT count(*) FROM {table} WHERE tenant_id IS NOT NULL"  # noqa: S608
    for tenant in (None, "", str(uuid.uuid4())):
        assert _scalar_in_savepoint(conn, tenant, nothing) == 0
    # Filtre explicite sur l'autre établissement : toujours rien.
    assert _scalar_in_savepoint(conn, A, f"SELECT count(*) FROM {table} WHERE tenant_id = '{B}'") == 0  # noqa: S608


@pytest.mark.parametrize("table", COLUMNS)
def test_writes_stay_isolated(isolated, table):
    conn, students = isolated
    for verb in (f"UPDATE {table} SET updated_at = now()", f"DELETE FROM {table}"):  # noqa: S608
        for tenant in (A, "", None):
            with conn.begin_nested() as savepoint:
                _as(conn, tenant)
                if verb.startswith("DELETE") and table == "students":
                    for child in COLUMNS:
                        if child != "students":
                            conn.execute(text(f"DELETE FROM {child}"))  # noqa: S608
                touched = conn.execute(text(f"{verb} WHERE tenant_id = '{B}'")).rowcount
                own = conn.execute(text(f"{verb} WHERE tenant_id IS NOT NULL")).rowcount
                savepoint.rollback()
            assert touched == 0
            assert own == (1 if tenant == A else 0)

    attempts = [
        (A, lambda: _insert(conn, table, B, students[B])),
        ("", lambda: _insert(conn, table, A, students[A])),
        (A, lambda: conn.execute(text(f"UPDATE {table} SET tenant_id = '{B}'"))),  # noqa: S608
    ]
    for tenant, attempt in attempts:
        with conn.begin_nested() as savepoint:
            _as(conn, tenant)
            with pytest.raises(DBAPIError, match="row-level security"):
                attempt()
            savepoint.rollback()
    with conn.begin_nested() as savepoint:
        _as(conn, A)
        _insert(conn, table, A, students[A])  # contrôle : l'écriture légitime passe
        savepoint.rollback()


def test_context_switch_between_queries_is_seen(isolated):
    """Même transaction, même requête : la valeur n'est pas retenue d'une requête à l'autre."""
    conn, _ = isolated
    query = text("SELECT string_agg(DISTINCT tenant_id::text, ',') FROM grades")
    _as(conn, A)
    for tenant in (A, B, A, "", B) * 3:
        conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": tenant})
        assert conn.execute(query).scalar() == (tenant or None)


def test_migration_is_exactly_reversible_and_limited_to_five_tables(db):
    conn, _ = db
    migration = _migration(conn)
    migration.downgrade()
    before = _policies(conn)
    migration.upgrade()
    after = _policies(conn)
    migration.upgrade()  # idempotente
    assert _policies(conn) == after

    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
    assert [new.tablename for _, new in changed] == sorted(COLUMNS)
    for old, new in changed:
        assert (new.policyname, new.permissive, new.roles, new.cmd, new.with_check) == (
            old.policyname, old.permissive, old.roles, old.cmd, old.with_check)
    migration.downgrade()
    assert _policies(conn) == before


def test_unknown_policy_is_never_rewritten(db):
    conn, _ = db
    migration = _migration(conn)
    migration.downgrade()
    conn.execute(text("CREATE POLICY extra ON students USING (false)"))
    before = _policies(conn)
    with pytest.raises(RuntimeError, match="students"):
        with conn.begin_nested():
            migration.upgrade()
    assert _policies(conn) == before


@pytest.mark.parametrize("table", COLUMNS)
def test_context_is_evaluated_once(db, table):
    conn, _ = db
    migration = _migration(conn)

    def plan():
        with conn.begin_nested() as savepoint:
            _as(conn, A)
            lines = "\n".join(conn.execute(text(f"EXPLAIN SELECT count(*) FROM {table}")).scalars())  # noqa: S608
            savepoint.rollback()
        return lines

    migration.upgrade()
    assert "InitPlan" in plan() and "SubPlan" not in plan()
    migration.downgrade()
    assert "InitPlan" not in plan()


def test_concurrent_analyze_cannot_deadlock_the_migration(db):
    """Régression CI 2026-12-20 : ANALYZE concurrent pendant ``ALTER POLICY``.

    Une autre connexion lance ``ANALYZE students`` (ce que fait l'autovacuum) une fois la
    fixture prête ; on attend qu'elle soit en attente de verrou, puis la migration réécrit
    les politiques. Sans verrouillage préalable des tables, PostgreSQL signale un
    interblocage ; avec, la migration passe et l'analyse se termine après l'annulation.
    """
    conn, _ = db
    migration = _migration(conn)
    other = create_engine(engine.url, poolclass=NullPool)
    outcome = {}
    started = threading.Event()

    def analyze():
        try:
            with other.connect() as analyzer:
                outcome["pid"] = analyzer.execute(text("SELECT pg_backend_pid()")).scalar()
                started.set()
                analyzer.execute(text("ANALYZE students"))
                analyzer.commit()
            outcome["ok"] = True
        except DBAPIError as exc:  # rapporté par l'assertion finale
            outcome["error"] = exc
        finally:
            started.set()

    worker = threading.Thread(target=analyze, daemon=True)
    worker.start()
    assert started.wait(10)
    with other.connect() as watcher:
        for _ in range(100):
            waiting = watcher.execute(
                text("SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = :p"),
                {"p": outcome.get("pid")}).scalar()
            if waiting or "error" in outcome or "ok" in outcome:
                break
            time.sleep(0.05)
    migration.downgrade()  # réécrit les cinq politiques : interblocage ici sans le correctif
    conn.rollback()
    worker.join(30)
    other.dispose()
    assert not worker.is_alive()
    assert outcome.get("ok") and "error" not in outcome, outcome.get("error")
