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
    with engine.connect() as db:
        # Table de test presque vide : sans ce réglage, PostgreSQL préfère à raison un parcours séquentiel.
        db.execute(text("SET LOCAL enable_seqscan = off"))
        db.execute(text("SET LOCAL enable_bitmapscan = off"))
        plan = "\n".join(db.execute(text(
            "EXPLAIN SELECT * FROM grades WHERE tenant_id = '00000000-0000-0000-0000-000000000001' "
            "ORDER BY created_at DESC LIMIT 50")).scalars())
    assert "ix_grades_tenant_created_at" in plan and "Sort" not in plan, plan
