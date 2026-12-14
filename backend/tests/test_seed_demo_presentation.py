"""Données de démonstration : refus sur une vraie base, cohérence du jeu chargé. Tout est annulé en fin de test."""
from datetime import date

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.core.database import SessionLocal, engine
from scripts import seed_demo_presentation as demo

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL uniquement")
TODAY = date(2026, 12, 26)
MINE = "tenant_id IN (SELECT id FROM tenants WHERE slug LIKE 'demo-%')"


@pytest.fixture(scope="module")
def loaded():
    with SessionLocal() as db:
        previous, settings.ENFORCE_MFA = settings.ENFORCE_MFA, True
        try:
            result = demo.load(db, TODAY)
            db.flush()
            yield db, result
        finally:
            settings.ENFORCE_MFA = previous
            db.rollback()


def test_a_database_with_a_real_school_is_refused(monkeypatch, tmp_path):
    out = tmp_path / "comptes.json"
    monkeypatch.setenv("DEMO_CREDENTIALS_FILE", str(out))
    monkeypatch.delenv("DEMO_SEED_ALLOW", raising=False)
    assert demo.main(["--reset"]) == 2  # sans autorisation explicite
    monkeypatch.setenv("DEMO_SEED_ALLOW", "1")
    with SessionLocal() as db:
        db.execute(text("INSERT INTO tenants (id, name, slug, type, country, is_active, created_at, updated_at) "
                        "VALUES (gen_random_uuid(), 'École réelle', 'ecole-reelle', 'primary', 'GN', true, now(), now())"))
        assert "n'est pas de démonstration" in demo.refusal(db)
        db.rollback()
    assert not out.exists()


def test_a_role_that_cannot_see_every_school_is_refused(monkeypatch):
    monkeypatch.setenv("DEMO_SEED_ALLOW", "1")
    with SessionLocal() as db:
        db.execute(text("CREATE ROLE demo_seed_limited NOSUPERUSER NOBYPASSRLS"))
        db.execute(text("SET LOCAL ROLE demo_seed_limited"))
        assert "RLS" in demo.refusal(db)
        db.rollback()


# Avant le premier test qui utilise ``loaded`` : sa transaction reste ouverte et garde les mêmes adresses uniques.
@pytest.mark.parametrize("today", [date(2026, 9, 1), date(2027, 1, 4), date(2027, 8, 15)])
def test_it_loads_at_any_time_of_the_year(today, monkeypatch):
    monkeypatch.setattr(demo, "SCHOOLS", [("demo-autre-date", "École (démo)", "primary", "Kindia", ["primary"])])
    with SessionLocal() as db:
        assert len(demo.load(db, today)["etablissements"]) == 1
        db.rollback()


def test_every_type_of_school_and_role_is_present(loaded):
    _, result = loaded
    assert [s["type"] for s in result["etablissements"]] == ["mixed", "primary", "middle", "high", "university", "training"]
    roles = {"admin", "direction", "secretariat", "comptable", "enseignant", "parent", "eleve"}
    assert all(set(s["comptes"]) == roles for s in result["etablissements"])
    for school in result["etablissements"]:
        assert "cle_double_authentification" in school["comptes"]["admin"]
        assert "cle_double_authentification" not in school["comptes"]["parent"]


def test_balances_match_the_payments_and_receipts_continue(loaded):
    db, _ = loaded
    wrong = db.execute(text(f"""
        SELECT count(*) FROM invoices i LEFT JOIN (SELECT invoice_id, SUM(amount) AS paid FROM payments GROUP BY 1) p
            ON p.invoice_id = i.id
        WHERE i.{MINE} AND (i.paid_amount <> COALESCE(p.paid, 0) OR i.paid_amount > i.total_amount
            OR i.status::text <> CASE WHEN i.paid_amount = i.total_amount THEN 'PAID' WHEN i.paid_amount > 0 THEN 'PARTIAL' ELSE 'PENDING' END)
    """)).scalar()
    assert wrong == 0
    late = db.execute(text(f"SELECT count(*) FROM invoices WHERE {MINE} AND due_date < :d AND paid_amount < total_amount"), {"d": TODAY}).scalar()
    assert late > 0  # il faut des impayés à montrer
    assert db.execute(text(f"SELECT count(*) FROM payments WHERE {MINE} AND payment_date > :d"), {"d": TODAY}).scalar() == 0
    assert db.execute(text(f"""
        SELECT count(*) FROM payment_reference_counters c WHERE c.{MINE} AND c.last_value <>
            (SELECT count(*) FROM payments p WHERE p.tenant_id = c.tenant_id AND EXTRACT(YEAR FROM p.payment_date) = c.year)
    """)).scalar() == 0


def test_nobody_teaches_two_classes_at_once(loaded):
    db, _ = loaded
    assert db.execute(text(f"SELECT count(*) FROM schedule WHERE {MINE}")).scalar() > 0
    assert db.execute(text(f"""SELECT count(*) FROM (SELECT 1 FROM schedule WHERE {MINE}
        GROUP BY teacher_id, day_of_week, start_time HAVING count(*) > 1) x""")).scalar() == 0


def test_the_demo_parent_has_two_children_in_different_classes_with_a_balance_due(loaded):
    db, _ = loaded
    rows = db.execute(text("""
        SELECT DISTINCT s.class_name, i.total_amount - i.paid_amount AS due FROM users u
        JOIN parent_students ps ON ps.parent_id = u.id JOIN students s ON s.id = ps.student_id
        JOIN invoices i ON i.student_id = s.id AND i.status = 'PARTIAL'
        WHERE u.email = 'parent.demo-groupe-scolaire@demo.example'""")).all()
    assert len({r.class_name for r in rows}) == 2 and all(r.due > 0 for r in rows)


def test_no_message_can_reach_a_real_person(loaded):
    db, _ = loaded
    for table, email, phone in (("users", "email", "phone"), ("students", "parent_email", "parent_phone"),
                                ("admission_applications", "parent_email", "parent_phone")):
        assert db.execute(text(f"SELECT count(*) FROM {table} WHERE {MINE} AND ({email} NOT LIKE '%@demo.example' "
                               f"OR {phone} NOT LIKE '+224 000 %')")).scalar() == 0
    # Sans mot de passe, seuls les comptes remis à la personne qui présente peuvent se connecter.
    assert db.execute(text(f"SELECT count(*) FROM users WHERE {MINE} AND password_hash IS NOT NULL")).scalar() == 6 * 7
