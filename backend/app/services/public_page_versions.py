"""Historique des pages publiques (CMS-1a)."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.public_page import PublicPage
from app.models.public_page_version import VERSION_ARCHIVED, VERSION_DRAFT, PublicPageVersion
from app.models.user import User

# Contenu éditorial d'une page ; ni l'état publié ni l'ordre, qui ne s'écrasent pas.
SNAPSHOT_FIELDS = ("title", "slug", "page_type", "content", "template", "primary_color", "secondary_color",
                   "meta_title", "meta_description", "show_in_nav", "nav_label")


def lock_page(db: Session, page_id, tenant_id) -> PublicPage | None:
    """Page relue et verrouillée : deux modifications simultanées ne partagent jamais un numéro."""
    return (
        db.query(PublicPage)
        .filter(PublicPage.id == page_id, PublicPage.tenant_id == tenant_id)
        .populate_existing().with_for_update().first()
    )


def snapshot_of(page: PublicPage) -> dict:
    return {field: getattr(page, field) for field in SNAPSHOT_FIELDS}


def add_version(db: Session, page: PublicPage, *, snapshot: dict, status: str, actor_id, base_number=None) -> PublicPageVersion:
    """Ajoute une version à une page verrouillée (``lock_page``), sans valider la transaction."""
    last = db.query(func.max(PublicPageVersion.number)).filter(PublicPageVersion.page_id == page.id).scalar() or 0
    # Compte plateforme ou hors de l'établissement : auteur vide plutôt qu'une modification refusée.
    author_id = (
        db.query(User.id).filter(User.id == actor_id, User.tenant_id == page.tenant_id).scalar() if actor_id else None
    )
    version = PublicPageVersion(tenant_id=page.tenant_id, page_id=page.id, number=last + 1, status=status,
                                snapshot=snapshot, base_number=base_number, author_id=author_id)
    db.add(version)
    db.flush()
    return version


def keep_previous_version(db: Session, page: PublicPage, changes: dict, actor_id) -> None:
    """Conserve l'état actuel avant une modification qui change réellement le contenu."""
    before = snapshot_of(page)
    if any(field in before and before[field] != value for field, value in changes.items()):
        add_version(db, page, snapshot=before, status=VERSION_ARCHIVED, actor_id=actor_id)


def restore_to_draft(db: Session, page: PublicPage, version: PublicPageVersion, actor_id) -> PublicPageVersion:
    """Copie une version dans un nouveau brouillon ; le brouillon précédent reste dans l'historique."""
    db.query(PublicPageVersion).filter(
        PublicPageVersion.page_id == page.id, PublicPageVersion.status == VERSION_DRAFT,
    ).update({"status": VERSION_ARCHIVED}, synchronize_session="fetch")
    db.flush()
    return add_version(db, page, snapshot=dict(version.snapshot), status=VERSION_DRAFT, actor_id=actor_id,
                       base_number=version.number)
