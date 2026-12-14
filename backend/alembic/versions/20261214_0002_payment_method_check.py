"""Paiement par chèque : valeur CHECK ajoutée à l'énumération ``paymentmethod``.

Revision ID: 20261214_0002
Revises: 20261213_0002
Create Date: 2026-12-14

L'écran d'encaissement proposait « Chèque » depuis l'origine, mais la base refusait la valeur (erreur 500).
Ajout seul : aucune ligne modifiée, aucune table réécrite, l'ancienne image ignore la valeur.
"""
from alembic import op

revision = "20261214_0002"
down_revision = "20261213_0002"
branch_labels = None
depends_on = None
backward_compatible = True


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
        op.execute("ALTER TYPE paymentmethod ADD VALUE IF NOT EXISTS 'CHECK'")


def downgrade() -> None:
    # PostgreSQL ne sait pas retirer une valeur d'énumération sans réécrire ``payments``. La valeur reste,
    # inoffensive ; des chèques déjà encaissés ne doivent surtout pas être supprimés ou renommés.
    pass
