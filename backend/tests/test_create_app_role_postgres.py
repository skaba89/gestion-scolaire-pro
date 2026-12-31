"""Le script du rôle applicatif ne doit pas rouvrir les tables protégées (#677).

Il est relancé après une restauration ou pour changer le mot de passe : ses GRANT généraux rendaient à
l'application le droit de réécrire et d'effacer le journal d'audit de la plateforme.
"""
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from app.core.database import engine
from sqlalchemy import text

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "azure" / "sql" / "create_app_role.sql"

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or not shutil.which("psql") or not SCRIPT.exists(),
    reason="PostgreSQL, psql et le script SQL sont requis.",
)


@pytest.fixture
def role():
    name = f"essai_{uuid.uuid4().hex[:12]}"
    yield name
    with engine.begin() as db:
        db.execute(text(f"DROP OWNED BY {name}"))
        db.execute(text(f"DROP ROLE {name}"))


def run_script(role: str) -> None:
    url = engine.url
    subprocess.run(
        ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-h", url.host, "-p", str(url.port or 5432), "-U", url.username, "-d", url.database,
         "-v", f"app_role_name={role}", "-v", f"admin_role_name={url.username}", "-v", f"db_name={url.database}",
         "-v", f"app_role_password={uuid.uuid4().hex}", "-f", str(SCRIPT)],
        check=True, capture_output=True, text=True, timeout=60, env={**os.environ, "PGPASSWORD": url.password or ""},
    )


def test_protected_tables_stay_protected_each_time_the_script_runs(role):
    for _ in range(2):  # création, puis relance
        run_script(role)
        with engine.connect() as db:
            def allowed(table: str) -> set[str]:
                return {p for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
                        if db.execute(text("SELECT has_table_privilege(:r, :t, :p)"), {"r": role, "t": f"public.{table}", "p": p}).scalar()}

            assert allowed("platform_audit_logs") == {"SELECT", "INSERT"}
            assert allowed("schema_migration_compat") == {"SELECT"}
            assert allowed("students") == {"SELECT", "INSERT", "UPDATE", "DELETE"}
