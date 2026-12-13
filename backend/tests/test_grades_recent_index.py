"""PERF-GRADES-01 : les notes récentes d'un établissement se lisent par l'index, sans tri complet."""
import pytest
from sqlalchemy import text

from app.core.database import engine

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="index et plan PostgreSQL")


def test_index_matches_the_query_order():
    with engine.connect() as db:
        definition = db.execute(text(
            "SELECT indexdef FROM pg_indexes WHERE tablename = 'grades' AND indexname = 'ix_grades_tenant_created_at'"
        )).scalar()
    assert definition and definition.endswith("(tenant_id, created_at DESC)")


def test_recent_grades_need_no_sort():
    """Copie temporaire (structure et index réels, sans données réelles) remplie à un volume réaliste.

    Sur une table vide, tous les plans se valent et le choix de PostgreSQL dépend des tests précédents.
    """
    query = text("EXPLAIN SELECT * FROM grades_sample WHERE tenant_id = CAST(:t AS uuid) "
                 "ORDER BY created_at DESC LIMIT 50")
    tenant = {"t": "00000000-0000-0000-0000-000000000001"}
    with engine.connect() as db:
        db.execute(text("CREATE TEMP TABLE grades_sample (LIKE grades INCLUDING DEFAULTS INCLUDING INDEXES) "
                        "ON COMMIT DROP"))
        db.execute(text(
            "INSERT INTO grades_sample (id, tenant_id, student_id, score, max_score, coefficient, created_at, updated_at) "
            "SELECT gen_random_uuid(), CAST('00000000-0000-0000-0000-00000000000' || (1 + n % 4) AS uuid), "
            "gen_random_uuid(), 10, 20, 1, now() - n * interval '1 minute', now() FROM generate_series(1, 20000) n"))
        db.execute(text("ANALYZE grades_sample"))
        with_index = "\n".join(db.execute(query, tenant).scalars())

        name = db.execute(text(
            "SELECT indexrelid::regclass::text FROM pg_index WHERE indrelid = 'grades_sample'::regclass "
            "AND pg_get_indexdef(indexrelid) LIKE '%(tenant_id, created_at DESC)'")).scalar_one()
        db.execute(text(f"DROP INDEX {name}"))  # nom lu dans le catalogue, jamais fourni par un utilisateur
        without_index = "\n".join(db.execute(query, tenant).scalars())
        db.rollback()

    assert "Sort" not in with_index, with_index
    assert "Sort" in without_index, without_index  # contrôle : c'est bien cet index qui évite le tri
