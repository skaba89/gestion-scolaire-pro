"""Index (tenant_id, created_at DESC) sur les notes.

Revision ID: 20261213_0001
Revises: 20261207_0001
Create Date: 2026-12-13

GET /grades/ affiche les notes les plus récentes de l'établissement : sans cet index, PostgreSQL
lisait puis triait toutes ses notes pour en renvoyer 50 (mesures : PR associée). Additif, aucune
ligne modifiée ; l'ancienne image de l'API l'ignore.

La création bloque les écritures sur ``grades`` le temps du parcours de la table ; ``lock_timeout``
évite d'attendre derrière une transaction longue : la migration échoue alors sans effet, à relancer.
"""
import sqlalchemy as sa
from alembic import op

revision = "20261213_0001"
down_revision = "20261207_0001"
branch_labels = None
depends_on = None
backward_compatible = True

INDEX = "ix_grades_tenant_created_at"


def _exists(bind) -> bool:
    return INDEX in {index["name"] for index in sa.inspect(bind).get_indexes("grades")}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    if not _exists(bind):
        op.create_index(INDEX, "grades", ["tenant_id", sa.text("created_at DESC")])


def downgrade() -> None:
    if _exists(op.get_bind()):
        op.drop_index(INDEX, table_name="grades")
