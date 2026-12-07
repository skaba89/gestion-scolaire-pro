"""Réservation durable d'une initiation Mobile Money (P0 Mobile Money).

Une ligne est écrite et validée AVANT tout appel à l'opérateur. L'index
unique partiel ``ux_payment_initiations_active_invoice`` garantit au plus une
initiation active (RESERVED, INITIATED ou UNCERTAIN) par facture : vingt
demandes simultanées ne produisent qu'une seule requête vers l'opérateur.
Voir ``app/services/mobile_money_initiation.py``.
"""
from sqlalchemy import Column, ForeignKey, Index, Numeric, String, Text, text

from app.models.base import Base, GUID, TenantMixin, TimestampMixin, UUIDMixin

ACTIVE_STATUSES = ("RESERVED", "INITIATED", "UNCERTAIN")
ALL_STATUSES = ACTIVE_STATUSES + ("FAILED", "EXPIRED")
_ACTIVE_PREDICATE = "status IN ('RESERVED', 'INITIATED', 'UNCERTAIN')"


class PaymentInitiation(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "payment_initiations"
    __table_args__ = (
        Index(
            "ux_payment_initiations_active_invoice", "tenant_id", "invoice_id", unique=True,
            postgresql_where=text(_ACTIVE_PREDICATE), sqlite_where=text(_ACTIVE_PREDICATE),
        ),
        Index(
            "ux_payment_initiations_idempotency_key", "tenant_id", "idempotency_key", unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    invoice_id = Column(GUID(), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    payment_id = Column(GUID(), ForeignKey("payments.id", ondelete="SET NULL"), nullable=True)
    provider = Column(String(20), nullable=False)
    transaction_id = Column(String(100), nullable=False, unique=True)
    amount = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(String(20), nullable=False)
    idempotency_key = Column(String(255), nullable=True)
    request_hash = Column(String(64), nullable=False)
    payment_url = Column(Text, nullable=True)
    gateway_ref = Column(String(255), nullable=True)
    error = Column(String(500), nullable=True)
    created_by = Column(GUID(), nullable=True)
