"""Montants exacts : migration 20261214_0004 et calculs au centime. Données fictives."""
import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text

from test_payment_integrity import REGISTER_URL, REVERSE_URL, _invoice, _ref, _setup, client

from app.core.database import SessionLocal, engine
from app.core.security import get_current_user
from app.main import app
from app.utils.money import Money, to_cents

postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Types et conversions PostgreSQL")


@pytest.fixture(autouse=True)
def _clean():
    from app.api.v1.endpoints.finance.payments import limiter

    previous, limiter.enabled = limiter.enabled, False
    yield
    limiter.enabled = previous
    app.dependency_overrides.pop(get_current_user, None)


def _migration():
    path = Path(__file__).parents[1] / "alembic/versions/20261214_0004_exact_money_amounts.py"
    spec = importlib.util.spec_from_file_location("exact_money", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@postgres_only
def test_every_amount_of_the_schema_is_exact():
    """Aussi pour les tables à venir : un montant flottant ajouté plus tard fait échouer ce test."""
    with SessionLocal() as db:
        floats = db.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND data_type IN ('double precision', 'real') AND column_name ~ '(amount|price|salary|subtotal)'")).scalars().all()
        migrated = db.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND data_type = 'numeric' AND numeric_precision = 14 AND numeric_scale = 2")).scalars().all()
    assert floats == []
    assert {f"{t}.{c}" for t, columns in _migration().MONEY_COLUMNS.items() for c in columns} <= set(migrated)


@pytest.fixture
def shadow(monkeypatch):
    """Table temporaire qui masque ``payments`` sur cette seule connexion ; migration limitée à elle."""
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL uniquement")
    module = _migration()
    monkeypatch.setattr(module, "MONEY_COLUMNS", {"payments": ("amount",)})
    with engine.connect() as conn:
        conn.execute(text("CREATE TEMP TABLE payments (id int, amount double precision DEFAULT 0) ON COMMIT DROP"))
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(conn)))
        # L'inspecteur voit la table publique du même nom, déjà convertie : type lu sur la table temporaire.
        monkeypatch.setattr(module, "_columns", lambda bind, wanted: {"payments": ["amount"]})
        yield conn, module
        conn.rollback()


def test_conversion_keeps_every_amount_and_is_reversible(shadow):
    conn, module = shadow
    values = ["0", "0.1", "0.29", "1234567.89", "10000000", "999999999999.99", "-5.05"]
    for i, value in enumerate(values):
        conn.execute(text("INSERT INTO payments VALUES (:i, CAST(:v AS double precision))"), {"i": i, "v": value})
    conn.execute(text("INSERT INTO payments VALUES (90, NULL), (91, 0.1::float8 + 0.2::float8)"))  # 0,30000000000000004
    module.upgrade()
    rows = dict(conn.execute(text("SELECT id, amount FROM payments")).all())
    assert [rows[i] for i in range(len(values))] == [Decimal(v) for v in values]
    assert rows[90] is None and rows[91] == Decimal("0.30")
    module.downgrade()
    assert conn.execute(text("SELECT amount FROM payments WHERE id = 3")).scalar() == 1234567.89


@pytest.mark.parametrize("value", ["33333.333333", "0.005", "NaN", "Infinity", "-Infinity", "1e12"])
def test_an_inexact_amount_stops_the_migration_without_showing_it(shadow, value):
    conn, module = shadow
    conn.execute(text("INSERT INTO payments VALUES (1, CAST(:v AS double precision))"), {"v": value})
    with pytest.raises(Exception, match="payments.amount") as error:
        module.upgrade()
    assert "33333.33" not in str(error.value)


def test_a_row_hidden_by_row_security_is_checked_too(shadow):
    """Le rôle de migration ne contourne pas la RLS : un SELECT de contrôle ne verrait pas la ligne."""
    conn, module = shadow
    role = f"mig_{uuid.uuid4().hex[:8]}"
    conn.execute(text("INSERT INTO payments VALUES (1, 33333.333333)"))
    conn.execute(text("ALTER TABLE payments ENABLE ROW LEVEL SECURITY"))
    conn.execute(text("ALTER TABLE payments FORCE ROW LEVEL SECURITY"))
    conn.execute(text(f"CREATE ROLE {role} NOSUPERUSER NOBYPASSRLS"))
    conn.execute(text(f"ALTER TABLE payments OWNER TO {role}"))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    assert conn.execute(text("SELECT count(*) FROM payments")).scalar() == 0
    with pytest.raises(Exception, match="payments.amount"):
        module.upgrade()


@postgres_only
def test_cents_add_up_to_the_exact_balance():
    """0,10 + 0,20 = 0,30 : en flottants, le second versement était refusé comme trop élevé."""
    _, invoice_id, headers = _setup(total=0.30)
    answers = [client.post(REGISTER_URL, json={"invoice_id": invoice_id, "amount": amount, "method": "cash",
                                               "reference": _ref()}, headers=headers) for amount in (0.10, 0.20)]
    assert [r.status_code for r in answers] == [201, 201], answers[-1].text
    assert answers[-1].json()["status"] == "PAID"
    assert client.post(REVERSE_URL.format(payment_id=answers[0].json()["id"]), json={"reason": "test"},
                       headers=headers).status_code == 200
    assert _invoice(invoice_id).paid_amount == 0.20


@postgres_only
def test_a_hundred_small_payments_settle_the_invoice_to_the_cent():
    _, invoice_id, headers = _setup(total=10.0)
    for _ in range(100):
        r = client.post(REGISTER_URL, json={"invoice_id": invoice_id, "amount": 0.10, "method": "cash",
                                            "reference": _ref()}, headers=headers)
        assert r.status_code == 201, r.text
    assert r.json()["status"] == "PAID" and _invoice(invoice_id).paid_amount == 10.0
    assert client.post(REGISTER_URL, json={"invoice_id": invoice_id, "amount": 0.01, "method": "cash"},
                       headers=headers).status_code == 400


@postgres_only
def test_the_api_still_answers_numbers_not_text():
    _, invoice_id, headers = _setup(total=100000.0)
    items = client.get("/api/v1/payments/invoices/", headers=headers).json()["items"]
    (invoice,) = [i for i in items if i["id"] == invoice_id]
    assert invoice["total_amount"] == 100000 and isinstance(invoice["total_amount"], (int, float))


@postgres_only
def test_an_order_is_totalled_to_the_cent_with_the_stored_price():
    """Le prix lu en base est un Decimal : l'addition avec un flottant ferait une erreur 500."""
    tenant_id, _, headers = _setup()
    user = {"id": None, "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    item = client.post("/api/v1/inventory/items/", json={"name": "Cahier", "unit_price": 0.1, "stock_quantity": 10}, headers=headers)
    assert item.status_code in (200, 201), item.text
    with SessionLocal() as db:
        item_id = db.execute(text("SELECT id FROM inventory_items WHERE tenant_id = :t"), {"t": tenant_id}).scalar()
        student = db.execute(text("SELECT id FROM students WHERE tenant_id = :t"), {"t": tenant_id}).scalar()
    order = client.post("/api/v1/inventory/orders/", headers=headers, json={
        "student_id": str(student), "total_amount": 1, "payment_method": "CASH", "status": "PAID",
        "items": [{"item_id": str(item_id), "quantity": 3}, {"item_name": "Stylo", "quantity": 1, "unit_price": 0.2}]})
    assert order.status_code in (200, 201), order.text
    assert order.json()["total_amount"] == 0.5
    listed = client.get("/api/v1/inventory/orders/", headers=headers).json()
    assert [o["total_amount"] for o in listed] == [0.5]


class _Body(BaseModel):
    amount: Money = Field(..., gt=0, le=10)


@pytest.mark.parametrize("given, kept", [(0.1, 0.1), (1.005, 1.01), (2, 2.0), ("3.5", 3.5), (9.999, 10.0)])
def test_requests_are_rounded_to_the_cent(given, kept):
    assert _Body(amount=given).amount == kept


@pytest.mark.parametrize("given", [0.001, 0, -1, 10.01, float("nan"), float("inf"), "abc"])
def test_amounts_are_checked_after_rounding(given):
    with pytest.raises(ValidationError):
        _Body(amount=given)


def test_to_cents_accepts_what_the_database_returns():
    assert to_cents(None) == to_cents(0) == Decimal("0.00") and to_cents(Decimal("5")) == to_cents(5.0)
