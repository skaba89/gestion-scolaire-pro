"""Montants : des nombres flottants (``double precision``) vers NUMERIC(14,2).

Revision ID: 20261214_0004
Revises: 20261214_0003
Create Date: 2026-12-14

Un flottant ne représente pas exactement les centimes : 0,10 + 0,20 y vaut plus que 0,30, et un solde exact pouvait
être refusé. NUMERIC(14,2) va jusqu'à 999 999 999 999,99.

Aucun montant n'est modifié en silence : chaque ligne est contrôlée PENDANT la conversion. Contrôler par un SELECT
préalable serait trompeur, car la RLS forcée cacherait les lignes au rôle de migration. Un montant qui n'est pas au
centime près, infini ou trop grand arrête tout ; la transaction est annulée et la base reste comme avant.

Les tables sont réécrites et verrouillées pendant l'opération : à lancer hors des heures d'encaissement.
Contrôle à faire avant, et procédure : docs/runbooks/migration-montants-exacts.md.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261214_0004"
down_revision = "20261214_0003"
branch_labels = None
depends_on = None
# L'ancienne image additionne des flottants et des prix lus en base à la création d'une commande : erreur avec
# NUMERIC. Elle doit donc refuser ce schéma ; un retour arrière passe par ``alembic downgrade -1``.
backward_compatible = False

MONEY_COLUMNS = {
    "payments": ("amount",),
    "invoices": ("subtotal", "tax_amount", "discount_amount", "total_amount", "paid_amount"),
    "payment_schedules": ("amount",),
    "fees": ("amount",),
    "inventory_items": ("unit_price",),
    "orders": ("total_amount",),
    "order_items": ("unit_price", "total_price"),
    "payslips": ("gross_salary", "net_salary"),
    "employment_contracts": ("gross_monthly_salary",),
    "subscription_plans": ("price_monthly", "price_yearly"),
}

_EXACT = """
CREATE FUNCTION pg_temp.exact_money(value double precision, label text) RETURNS numeric LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF value IS NULL THEN RETURN NULL; END IF;
    -- Comparaison après conversion : PostgreSQL classe NaN et l'infini au-dessus de tout nombre.
    IF value >= 1e12 OR value <= -1e12 OR abs(value::numeric - round(value::numeric, 2)) > 0.0001 THEN
        RAISE EXCEPTION 'Montant non exact au centime dans % : migration annulée, voir docs/runbooks/migration-montants-exacts.md', label;
    END IF;
    RETURN round(value::numeric, 2);
END $$
"""


def _columns(bind, wanted_type) -> dict:
    """Colonnes présentes ayant encore ``wanted_type`` : relançable, et tolère une table absente."""
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names()) | set(inspector.get_temp_table_names())
    found = {}
    for table, columns in MONEY_COLUMNS.items():
        if table in tables:
            types = {c["name"]: c["type"] for c in inspector.get_columns(table)}
            names = [c for c in columns if isinstance(types.get(c), wanted_type)]
            if names:
                found[table] = names
    return found


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return  # SQLite (tests) ne distingue pas ces types
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP FUNCTION IF EXISTS pg_temp.exact_money(double precision, text)")
    op.execute(_EXACT)
    for table, columns in _columns(bind, sa.Float).items():
        # Une seule instruction par table : une seule réécriture.
        op.execute(f"ALTER TABLE {table} " + ", ".join(
            f"ALTER COLUMN {c} TYPE NUMERIC(14, 2) USING pg_temp.exact_money({c}, '{table}.{c}')" for c in columns))
    op.execute("DROP FUNCTION pg_temp.exact_money(double precision, text)")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table, columns in _columns(bind, sa.Numeric).items():
        op.execute(f"ALTER TABLE {table} " + ", ".join(
            f"ALTER COLUMN {c} TYPE double precision USING {c}::double precision" for c in columns))
