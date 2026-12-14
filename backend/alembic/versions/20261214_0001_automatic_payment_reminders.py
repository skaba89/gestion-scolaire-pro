"""Relances automatiques : réglage par établissement et journal sans doublon.

Revision ID: 20261214_0001
Revises: 20261213_0002
Create Date: 2026-12-14

Deux tables additives, vides : aucune relance ne part tant qu'un établissement n'a pas de ligne
``enabled`` dans ``payment_reminder_settings``. L'ancienne image les ignore. RLS ENABLE + FORCE.
Plan approuvé : PR #764, lot 3.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261214_0001"
down_revision = "20261213_0002"
branch_labels = None
depends_on = None
backward_compatible = True

SETTINGS, LOG = "payment_reminder_settings", "payment_reminder_log"


def upgrade() -> None:
    bind = op.get_bind()
    postgres = bind.dialect.name == "postgresql"
    if postgres:
        op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(bind).get_table_names())
    if SETTINGS not in tables:
        op.create_table(
            SETTINGS,
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("stages", sa.JSON(), nullable=False),
            sa.Column("sms_fallback", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("sms_monthly_cap", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("activated_on", sa.Date(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("sms_monthly_cap >= 0", name="ck_payment_reminder_settings_cap"),
            sa.CheckConstraint("NOT enabled OR activated_on IS NOT NULL", name="ck_payment_reminder_settings_activation"),
        )
    if LOG not in tables:
        op.create_table(
            LOG,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("batch_id", sa.Uuid(), nullable=False),
            sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
            sa.Column("due_date", sa.Date(), nullable=False),
            sa.Column("stage", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="QUEUED"),
            sa.Column("channel", sa.String(20), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("tenant_id", "parent_id", "invoice_id", "due_date", "stage",
                                name="uq_payment_reminder_log_stage"),
            sa.CheckConstraint("status IN ('QUEUED', 'SENDING', 'SENT', 'FAILED', 'UNCERTAIN', 'SKIPPED')",
                               name="ck_payment_reminder_log_status"),
        )
        for column in ("batch_id", "parent_id", "invoice_id"):
            op.create_index(f"ix_{LOG}_{column}", LOG, [column])
        op.create_index(f"ix_{LOG}_tenant_created", LOG, ["tenant_id", "created_at"])
    if postgres:
        # Sous-requête : contexte lu une seule fois par requête (même forme que 20261213_0002).
        predicate = "tenant_id = (SELECT NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)"
        for table in (SETTINGS, LOG):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
            op.execute(f"CREATE POLICY {table}_tenant_isolation ON {table} USING ({predicate}) WITH CHECK ({predicate})")


def downgrade() -> None:
    # Journal technique et réglage : aucune donnée financière. Les factures et paiements ne sont pas touchés.
    op.drop_table(LOG)
    op.drop_table(SETTINGS)
