"""Versions d'une page publique (CMS-1a). ``public_pages`` reste la version en ligne : cette table
n'est lue par aucune route publique, un brouillon ne peut donc pas y être exposé."""
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text

from app.models.base import Base, GUID, TenantMixin, TimestampMixin, UUIDMixin

VERSION_DRAFT = "DRAFT"
VERSION_IN_REVIEW = "IN_REVIEW"
VERSION_APPROVED = "APPROVED"
VERSION_ARCHIVED = "ARCHIVED"
VERSION_PUBLISHED = "PUBLISHED"
# Travail en cours : une seule version de ce type par page (garantie par le verrou de la page).
ACTIVE_STATUSES = (VERSION_DRAFT, VERSION_IN_REVIEW, VERSION_APPROVED)


class PublicPageVersion(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "public_page_versions"
    __table_args__ = (
        UniqueConstraint("page_id", "number", name="uq_public_page_versions_page_number"),
        Index("uq_public_page_versions_one_draft", "page_id", unique=True,
              postgresql_where=text("status = 'DRAFT'"), sqlite_where=text("status = 'DRAFT'")),
    )

    page_id = Column(GUID(), ForeignKey("public_pages.id", ondelete="CASCADE"), nullable=False)
    number = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False)  # DRAFT, IN_REVIEW, APPROVED, PUBLISHED, ARCHIVED
    snapshot = Column(JSON, nullable=False)
    base_number = Column(Integer, nullable=True)
    author_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewer_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    note = Column(Text, nullable=True)
    published_at = Column(DateTime, nullable=True)
