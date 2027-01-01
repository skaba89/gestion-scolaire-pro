"""Export comptable : lots d'encaissements transmis au logiciel de comptabilité.

Revision ID: 20270101_0001
Revises: 20261227_0001
Create Date: 2027-01-01

Deux tables additives isolées par établissement (RLS ENABLE + FORCE). Aucune table existante n'est
modifiée, aucune donnée n'est reprise : l'ancienne image ignore ces tables (rétrocompatible).
"""
import sqlalchemy as sa
from alembic import op

revision = "20270101_0001"
down_revision = "20261227_0001"
branch_labels = None
depends_on = None
backward_compatible = True

BATCHES, LINES = "accounting_batches", "accounting_batch_lines"


def _index(bind, table: str, name: str, columns: list[str]) -> None:
    if name not in {index["name"] for index in sa.inspect(bind).get_indexes(table)}:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if not sa.inspect(bind).has_table(BATCHES):
        op.create_table(
            BATCHES,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("number", sa.String(30), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("groups", sa.JSON(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
            sa.Column("decided_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("decided_at", sa.DateTime(), nullable=True),
            sa.Column("first_downloaded_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("tenant_id", "number", name="uq_accounting_batches_number"),
            sa.CheckConstraint("status IN ('PREPARED','APPROVED','CANCELLED')", name="ck_accounting_batches_status"),
            sa.CheckConstraint("status <> 'APPROVED' OR decided_by_user_id <> created_by_user_id",
                               name="ck_accounting_batches_two_people"),
        )
    _index(bind, BATCHES, "ix_accounting_batches_tenant_id", ["tenant_id"])
    if not sa.inspect(bind).has_table(LINES):
        op.create_table(
            LINES,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("batch_id", sa.Uuid(), sa.ForeignKey(f"{BATCHES}.id", ondelete="CASCADE"), nullable=False),
            # Pas de clé étrangère : la trace de ce qui a été transmis survit au paiement.
            sa.Column("payment_id", sa.Uuid(), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("day", sa.Date(), nullable=False),
            sa.Column("method", sa.String(20), nullable=False),
            sa.Column("amount", sa.Numeric(18, 0), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("tenant_id", "payment_id", "kind", name="uq_accounting_batch_lines_once"),
            sa.CheckConstraint("kind IN ('RECORDED','REVERSED')", name="ck_accounting_batch_lines_kind"),
            sa.CheckConstraint("amount > 0", name="ck_accounting_batch_lines_amount"),
        )
    _index(bind, LINES, "ix_accounting_batch_lines_batch_id", ["batch_id"])

    if bind.dialect.name != "postgresql":
        return
    predicate = "tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
    for table in (BATCHES, LINES):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} USING ({predicate}) WITH CHECK ({predicate})"
        )


def downgrade() -> None:
    # Efface la preuve de ce qui a été transmis : jamais après un export réel sans sauvegarde.
    bind = op.get_bind()
    for table in (LINES, BATCHES):
        if sa.inspect(bind).has_table(table):
            op.drop_table(table)
