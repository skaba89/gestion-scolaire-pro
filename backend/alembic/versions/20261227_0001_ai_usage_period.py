"""Quota IA mensuel : mois auquel se rapporte le compteur de demandes.

Revision ID: 20261227_0001
Revises: 20261226_0001
Create Date: 2026-12-27

Une colonne nullable ajoutée à ``tenant_quota_usage`` (déjà sous RLS) : aucune réécriture de table,
aucune donnée modifiée. L'ancienne image l'ignore (rétrocompatible).
"""
import sqlalchemy as sa
from alembic import op

revision = "20261227_0001"
down_revision = "20261226_0001"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE, COLUMN = "tenant_quota_usage", "ai_period"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE in sa.inspect(bind).get_table_names() and not _has_column(bind):
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(7), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE in sa.inspect(bind).get_table_names() and _has_column(bind):
        op.drop_column(TABLE, COLUMN)
