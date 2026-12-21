"""MFA TOTP : dernier pas de temps accepté à la connexion (anti-rejeu, RFC 6238 §5.2).

Revision ID: 20261221_0001
Revises: 20261214_0004
Create Date: 2026-12-21

Une colonne nullable ajoutée à ``mfa_totp_secrets`` : aucune réécriture de table, aucune donnée
modifiée. L'ancienne image l'ignore (rétrocompatible). Constat QA FINAL99 V2 V2-013 : un code
accepté pouvait ouvrir d'autres sessions pendant sa fenêtre de validité.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261221_0001"
down_revision = "20261214_0004"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE, COLUMN = "mfa_totp_secrets", "last_used_step"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE in sa.inspect(bind).get_table_names() and not _has_column(bind):
        op.add_column(TABLE, sa.Column(COLUMN, sa.BigInteger(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if TABLE in sa.inspect(bind).get_table_names() and _has_column(bind):
        op.drop_column(TABLE, COLUMN)
