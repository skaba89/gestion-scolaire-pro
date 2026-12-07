"""Réservation durable des initiations Mobile Money (P0 Mobile Money).

Revision ID: 20261207_0001
Revises: 20261130_0002
Create Date: 2026-12-07

Table additive ``payment_initiations`` : aucune ligne existante n'est lue ni
modifiée. L'ancienne image de l'API l'ignore (elle continue d'initier sans
réservation), d'où ``backward_compatible``. RLS ENABLE + FORCE comme toute
table à ``tenant_id``.

Plan approuvé : docs/readiness/2026-12-26/P0-MOBILE-MONEY-IDEMPOTENCY-APPROVAL-PLAN.md
"""
import sqlalchemy as sa
from alembic import op

revision = "20261207_0001"
down_revision = "20261130_0002"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE = "payment_initiations"
_ACTIVE = "status IN ('RESERVED', 'INITIATED', 'UNCERTAIN')"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if not sa.inspect(bind).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
            sa.Column("payment_id", sa.Uuid(), sa.ForeignKey("payments.id", ondelete="SET NULL"), nullable=True),
            sa.Column("provider", sa.String(20), nullable=False),
            sa.Column("transaction_id", sa.String(100), nullable=False),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("idempotency_key", sa.String(255), nullable=True),
            sa.Column("request_hash", sa.String(64), nullable=False),
            sa.Column("payment_url", sa.Text(), nullable=True),
            sa.Column("gateway_ref", sa.String(255), nullable=True),
            sa.Column("error", sa.String(500), nullable=True),
            sa.Column("created_by", sa.Uuid(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("transaction_id", name="uq_payment_initiations_transaction_id"),
            sa.CheckConstraint(
                "status IN ('RESERVED', 'INITIATED', 'UNCERTAIN', 'FAILED', 'EXPIRED')",
                name="ck_payment_initiations_status",
            ),
            sa.CheckConstraint("amount > 0", name="ck_payment_initiations_amount_positive"),
        )
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    for column in ("tenant_id", "invoice_id"):
        name = f"ix_{TABLE}_{column}"
        if name not in existing:
            op.create_index(name, TABLE, [column])
    if "ux_payment_initiations_active_invoice" not in existing:
        op.create_index(
            "ux_payment_initiations_active_invoice", TABLE, ["tenant_id", "invoice_id"], unique=True,
            postgresql_where=sa.text(_ACTIVE), sqlite_where=sa.text(_ACTIVE),
        )
    if "ux_payment_initiations_idempotency_key" not in existing:
        op.create_index(
            "ux_payment_initiations_idempotency_key", TABLE, ["tenant_id", "idempotency_key"], unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
            sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        )
    if bind.dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_tenant_isolation ON {TABLE}")
        predicate = "tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
        op.execute(
            f"CREATE POLICY {TABLE}_tenant_isolation ON {TABLE} USING ({predicate}) WITH CHECK ({predicate})"
        )


def downgrade() -> None:
    # Les réservations sont des preuves financières (références émises vers
    # l'opérateur). Leur suppression exige une opération approuvée à part ;
    # l'ancienne image de l'API ignore simplement la table.
    pass
