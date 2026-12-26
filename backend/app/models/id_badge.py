"""Badges d'identification (cartes) — cycle de vie et historique (P15-L3).

`students.card_uid` reste le code actif lu par les bornes (recherche rapide,
contrainte d'unicité existante). Cette table garde la trace de chaque carte
émise : statut, année, dates d'émission, d'expiration et de fin, motif et
auteur. Une carte n'est jamais réutilisée : un code émis une fois reste
unique, même après sa révocation.

Statuts : ACTIVE (en circulation), LOST (déclarée perdue), REVOKED (retirée),
REPLACED (remplacée par une réémission), EXPIRED (fin de validité constatée).
"""
from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, String

from app.models.base import Base, GUID, TenantMixin, TimestampMixin, UUIDMixin

BADGE_STATUSES = ("ACTIVE", "LOST", "REVOKED", "REPLACED", "EXPIRED")
BADGE_HOLDER_TYPES = ("STUDENT",)


class IdBadge(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "id_badges"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','LOST','REVOKED','REPLACED','EXPIRED')", name="ck_id_badges_status"),
        CheckConstraint("holder_type IN ('STUDENT')", name="ck_id_badges_holder_type"),
    )

    holder_type = Column(String(16), nullable=False, default="STUDENT")
    student_id = Column(GUID(), ForeignKey("students.id", ondelete="CASCADE"), nullable=True, index=True)
    card_uid = Column(String(64), nullable=False, unique=True)
    status = Column(String(16), nullable=False, default="ACTIVE")
    academic_year_id = Column(GUID(), ForeignKey("academic_years.id", ondelete="SET NULL"), nullable=True)
    issued_at = Column(DateTime, nullable=True)
    expires_on = Column(Date, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    end_reason = Column(String(200), nullable=True)
    # Pas de FK vers users.id : traçabilité seulement (même règle que AuditLog.user_id).
    issued_by_user_id = Column(GUID(), nullable=True)
    ended_by_user_id = Column(GUID(), nullable=True)
