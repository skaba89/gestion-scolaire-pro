"""Relances automatiques d'impayés (voir app/services/automatic_reminders.py)."""
from sqlalchemy import JSON, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy import UniqueConstraint, func

from app.models.base import GUID, Base, UUIDMixin


class PaymentReminderSettings(Base):
    """Une ligne par établissement. Table à part, et non ``tenants.settings`` : plusieurs écrans réécrivent
    cet objet en entier depuis une copie ancienne et pourraient réactiver des envois arrêtés."""
    __tablename__ = "payment_reminder_settings"
    __table_args__ = (
        CheckConstraint("sms_monthly_cap >= 0", name="ck_payment_reminder_settings_cap"),
        CheckConstraint("NOT enabled OR activated_on IS NOT NULL", name="ck_payment_reminder_settings_activation"),
    )

    tenant_id = Column(GUID(), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False)
    stages = Column(JSON, nullable=False)
    sms_fallback = Column(Boolean, nullable=False, default=False)
    sms_monthly_cap = Column(Integer, nullable=False, default=0)
    # Aucune étape antérieure à cette date n'est envoyée : activer ne relance pas les anciens impayés.
    activated_on = Column(Date, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PaymentReminderLog(Base, UUIDMixin):
    """Une ligne par parent, facture, échéance et étape ; ``batch_id`` relie celles d'un même message."""
    __tablename__ = "payment_reminder_log"
    __table_args__ = (
        UniqueConstraint("tenant_id", "parent_id", "invoice_id", "due_date", "stage", name="uq_payment_reminder_log_stage"),
        CheckConstraint("status IN ('QUEUED', 'SENDING', 'SENT', 'FAILED', 'UNCERTAIN', 'SKIPPED')",
                        name="ck_payment_reminder_log_status"),
        Index("ix_payment_reminder_log_tenant_created", "tenant_id", "created_at"),
    )

    tenant_id = Column(GUID(), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    batch_id = Column(GUID(), nullable=False, index=True)
    parent_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id = Column(GUID(), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    due_date = Column(Date, nullable=False)
    stage = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="QUEUED")
    channel = Column(String(20), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    processed_at = Column(DateTime(timezone=True), nullable=True)
