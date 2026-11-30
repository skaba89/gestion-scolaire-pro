"""Archivage des pages publiques (CMS-1d, décision D4).

Revision ID: 20261130_0002
Revises: 20261130_0001
Create Date: 2026-11-30

Colonne additive et facultative ``public_pages.archived_at`` : aucune ligne modifiée. Une page archivée
est aussi dépubliée, donc l'ancienne image de l'API ne la montre pas au public.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261130_0002"
down_revision = "20261130_0001"
branch_labels = None
depends_on = None
backward_compatible = True


def _has_column() -> bool:
    return any(c["name"] == "archived_at" for c in sa.inspect(op.get_bind()).get_columns("public_pages"))


def upgrade() -> None:
    if not _has_column():
        op.add_column("public_pages", sa.Column("archived_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    # Les pages archivées redeviennent de simples pages non publiées ; aucun contenu n'est supprimé.
    if _has_column():
        op.drop_column("public_pages", "archived_at")
