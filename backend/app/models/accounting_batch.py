"""Export comptable : lots transmis au logiciel de comptabilité et mouvements qu'ils contiennent.

Un lot est calculé par différence : paiements en base moins mouvements déjà exportés
(voir ``services/accounting_export.py``). Le code des paiements n'écrit jamais ici.
"""
from sqlalchemy import JSON, CheckConstraint, Column, Date, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint

from app.models.base import GUID, Base, TenantMixin, TimestampMixin, UUIDMixin


class AccountingBatch(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "accounting_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_accounting_batches_number"),
        CheckConstraint("status IN ('PREPARED','APPROVED','CANCELLED')", name="ck_accounting_batches_status"),
        CheckConstraint("status <> 'APPROVED' OR decided_by_user_id <> created_by_user_id",
                        name="ck_accounting_batches_two_people"),
    )

    number = Column(String(30), nullable=False)
    day = Column(Date, nullable=False)
    status = Column(String(16), nullable=False, default="PREPARED")
    groups = Column(JSON, nullable=False)
    content = Column(Text, nullable=False)
    sha256 = Column(String(64), nullable=False)
    # Pas de FK vers users.id : traçabilité seulement (même règle que AuditLog.user_id).
    created_by_user_id = Column(GUID(), nullable=False)
    decided_by_user_id = Column(GUID(), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    first_downloaded_at = Column(DateTime, nullable=True)


class AccountingBatchLine(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "accounting_batch_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "payment_id", "kind", name="uq_accounting_batch_lines_once"),
        CheckConstraint("kind IN ('RECORDED','REVERSED')", name="ck_accounting_batch_lines_kind"),
        CheckConstraint("amount > 0", name="ck_accounting_batch_lines_amount"),
    )

    batch_id = Column(GUID(), ForeignKey("accounting_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    # Pas de clé étrangère : la trace de ce qui a été transmis survit au paiement.
    payment_id = Column(GUID(), nullable=False)
    kind = Column(String(16), nullable=False)
    day = Column(Date, nullable=False)
    method = Column(String(20), nullable=False)
    amount = Column(Numeric(18, 0), nullable=False)
