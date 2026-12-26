"""Badges d'identification : cycle de vie et historique (P15-L3).

Revision ID: 20261225_0001
Revises: 20261221_0001
Create Date: 2026-12-25

Table additive ``id_badges`` isolée par établissement (RLS ENABLE + FORCE, même prédicat que les
autres tables). Chaque carte déjà attribuée (``students.card_uid`` non nul) est reprise comme une
carte ACTIVE, AVANT l'activation de la RLS (la reprise couvre tous les établissements). Les colonnes
existantes ne sont pas modifiées : l'ancienne image de l'API ignore la table (retour arrière du code
compatible).
"""
import sqlalchemy as sa
from alembic import op

revision = "20261225_0001"
down_revision = "20261221_0001"
branch_labels = None
depends_on = None
backward_compatible = True

TABLE = "id_badges"


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.Column("holder_type", sa.String(16), nullable=False, server_default="STUDENT"),
            sa.Column("student_id", sa.Uuid(), sa.ForeignKey("students.id", ondelete="CASCADE"), nullable=True),
            sa.Column("card_uid", sa.String(64), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
            sa.Column("academic_year_id", sa.Uuid(), sa.ForeignKey("academic_years.id", ondelete="SET NULL"),
                      nullable=True),
            sa.Column("issued_at", sa.DateTime(), nullable=True),
            sa.Column("expires_on", sa.Date(), nullable=True),
            sa.Column("ended_at", sa.DateTime(), nullable=True),
            sa.Column("end_reason", sa.String(200), nullable=True),
            sa.Column("issued_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("ended_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("card_uid", name="uq_id_badges_card_uid"),
            sa.CheckConstraint("status IN ('ACTIVE','LOST','REVOKED','REPLACED','EXPIRED')",
                               name="ck_id_badges_status"),
            sa.CheckConstraint("holder_type IN ('STUDENT')", name="ck_id_badges_holder_type"),
        )
    existing = {index["name"] for index in sa.inspect(bind).get_indexes(TABLE)}
    if "ix_id_badges_tenant_id" not in existing:
        op.create_index("ix_id_badges_tenant_id", TABLE, ["tenant_id"])
    if "ix_id_badges_student_id" not in existing:
        op.create_index("ix_id_badges_student_id", TABLE, ["student_id"])
    if "uq_id_badges_one_active_per_student" not in existing:
        op.create_index("uq_id_badges_one_active_per_student", TABLE, ["tenant_id", "student_id"], unique=True,
                        postgresql_where=sa.text("status = 'ACTIVE'"), sqlite_where=sa.text("status = 'ACTIVE'"))

    if bind.dialect.name != "postgresql":
        return
    # Reprise des cartes existantes (idempotente : un code déjà repris n'est pas réinséré).
    op.execute(f"""
        INSERT INTO {TABLE} (id, tenant_id, holder_type, student_id, card_uid, status, issued_at,
                             created_at, updated_at)
        SELECT gen_random_uuid(), s.tenant_id, 'STUDENT', s.id, s.card_uid, 'ACTIVE', NULL, now(), now()
        FROM students s
        WHERE s.card_uid IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM {TABLE} b WHERE b.card_uid = s.card_uid)
    """)
    predicate = "tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {TABLE}_tenant_isolation ON {TABLE}")
    op.execute(
        f"CREATE POLICY {TABLE}_tenant_isolation ON {TABLE} "
        f"USING ({predicate}) WITH CHECK ({predicate})"
    )


def downgrade() -> None:
    # Supprime l'historique des cartes (les codes actifs restent dans students.card_uid) :
    # jamais en production sans sauvegarde.
    bind = op.get_bind()
    if sa.inspect(bind).has_table(TABLE):
        op.drop_table(TABLE)
