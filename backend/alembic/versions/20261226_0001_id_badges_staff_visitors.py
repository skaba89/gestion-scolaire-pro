"""Badges du personnel et des visiteurs (P15-L5).

Revision ID: 20261226_0001
Revises: 20261225_0001
Create Date: 2026-12-26

Étend ``id_badges`` : titulaire employé (``employee_id``) ou visiteur (nom, organisme, personne visitée,
valable le jour même) et catégorie du personnel. Colonnes ajoutées nullables : l'ancienne image de l'API
continue de lire et d'écrire les cartes d'élèves. La RLS de la table ne change pas.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261226_0001"
down_revision = "20261225_0001"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE = "id_badges"
HOLDER_CHECK = (
    "(holder_type = 'STUDENT' AND student_id IS NOT NULL AND employee_id IS NULL) OR "
    "(holder_type = 'STAFF' AND employee_id IS NOT NULL AND student_id IS NULL) OR "
    "(holder_type = 'VISITOR' AND visitor_name IS NOT NULL AND expires_on IS NOT NULL "
    "AND student_id IS NULL AND employee_id IS NULL)"
)


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}
    if "employee_id" not in columns:
        op.add_column(TABLE, sa.Column("employee_id", sa.Uuid(), nullable=True))
        if bind.dialect.name == "postgresql":
            op.create_foreign_key("fk_id_badges_employee_id", TABLE, "employees", ["employee_id"], ["id"],
                                  ondelete="CASCADE")
    for name, size in (("category", 16), ("visitor_name", 150), ("visitor_company", 150), ("visitor_host", 150)):
        if name not in columns:
            op.add_column(TABLE, sa.Column(name, sa.String(size), nullable=True))

    indexes = {i["name"] for i in sa.inspect(bind).get_indexes(TABLE)}
    if "ix_id_badges_employee_id" not in indexes:
        op.create_index("ix_id_badges_employee_id", TABLE, ["employee_id"])
    if "uq_id_badges_one_active_per_employee" not in indexes:
        op.create_index("uq_id_badges_one_active_per_employee", TABLE, ["tenant_id", "employee_id"], unique=True,
                        postgresql_where=sa.text("status = 'ACTIVE'"), sqlite_where=sa.text("status = 'ACTIVE'"))
    if bind.dialect.name != "postgresql":
        return
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS ck_id_badges_holder_type")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT ck_id_badges_holder_type "
               "CHECK (holder_type IN ('STUDENT','STAFF','VISITOR'))")
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS ck_id_badges_holder")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT ck_id_badges_holder CHECK ({HOLDER_CHECK})")


def downgrade() -> None:
    # Supprime les badges du personnel et des visiteurs : jamais en production sans sauvegarde.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS ck_id_badges_holder")
        op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS ck_id_badges_holder_type")
        # Sans FORCE le temps du nettoyage : le propriétaire doit voir les lignes de tous les établissements.
        op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"DELETE FROM {TABLE} WHERE holder_type <> 'STUDENT'")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT ck_id_badges_holder_type CHECK (holder_type IN ('STUDENT'))")
    op.drop_index("uq_id_badges_one_active_per_employee", table_name=TABLE)
    op.drop_index("ix_id_badges_employee_id", table_name=TABLE)
    if bind.dialect.name == "postgresql":
        op.drop_constraint("fk_id_badges_employee_id", TABLE, type_="foreignkey")
    for name in ("visitor_host", "visitor_company", "visitor_name", "category", "employee_id"):
        op.drop_column(TABLE, name)
