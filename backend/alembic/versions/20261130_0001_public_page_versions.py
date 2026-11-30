"""Versions des pages publiques (CMS-1a).

Revision ID: 20261130_0001
Revises: 20261125_0001
Create Date: 2026-11-30

Table additive ``public_page_versions``, isolée par établissement (RLS ENABLE + FORCE, même prédicat
que les autres tables). ``public_pages`` n'est pas modifiée : l'ancienne image de l'API ignore cette
table, migration compatible avec un retour arrière du code.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261130_0001"
down_revision = "20261125_0001"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE = "public_page_versions"


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("page_id", sa.Uuid(), sa.ForeignKey("public_pages.id", ondelete="CASCADE"), nullable=False),
            sa.Column("number", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("base_number", sa.Integer(), nullable=True),
            sa.Column("author_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("page_id", "number", name="uq_public_page_versions_page_number"),
        )
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if "ix_public_page_versions_tenant_id" not in existing:
        op.create_index("ix_public_page_versions_tenant_id", TABLE, ["tenant_id"])
    if "uq_public_page_versions_one_draft" not in existing:
        op.create_index("uq_public_page_versions_one_draft", TABLE, ["page_id"], unique=True,
                        postgresql_where=sa.text("status = 'DRAFT'"), sqlite_where=sa.text("status = 'DRAFT'"))

    if bind.dialect.name != "postgresql":
        return
    predicate = "tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {TABLE}_tenant_isolation ON {TABLE}")
    op.execute(
        f"CREATE POLICY {TABLE}_tenant_isolation ON {TABLE} "
        f"USING ({predicate}) WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    # Supprime l'historique des versions (les pages en ligne sont conservées) : jamais en production
    # sans sauvegarde.
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLE):
        op.drop_table(TABLE)
