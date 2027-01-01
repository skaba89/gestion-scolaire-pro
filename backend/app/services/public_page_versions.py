"""Historique des pages publiques (CMS-1a)."""
import hashlib
import json
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models.public_page import PublicPage
from app.models.public_page_version import (
    ACTIVE_STATUSES,
    VERSION_ARCHIVED,
    VERSION_DRAFT,
    VERSION_PUBLISHED,
    PublicPageVersion,
)
from app.models.tenant import Tenant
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


# Réglages des pages publiques : modifiables seulement par leur route dédiée.
SETTINGS_KEY = "publicPages"


def keep_protected_settings(current, new) -> dict:
    """Nouveaux réglages d'un établissement, sans toucher à ceux que protège leur route dédiée."""
    from app.services.academic_rules import SETTINGS_KEY as ACADEMIC_KEY
    from app.services.accounting_export import SETTINGS_KEY as ACCOUNTING_KEY
    from app.services.lmd_validation import SETTINGS_KEY as LMD_KEY
    from app.services.plan_catalog import CAPACITY_KEY, ENDED_AT_KEY, QUOTAS_KEY

    protected = {SETTINGS_KEY, ACADEMIC_KEY, LMD_KEY, QUOTAS_KEY, ENDED_AT_KEY, CAPACITY_KEY,
                 ACCOUNTING_KEY}
    current = current if isinstance(current, dict) else {}
    merged = {key: value for key, value in (new if isinstance(new, dict) else {}).items() if key not in protected}
    return {**merged, **{key: value for key, value in current.items() if key in protected}}


def member_id(db: Session, tenant_id, actor_id):
    """Compte de l'établissement, ou None (compte plateforme) plutôt qu'une modification refusée."""
    return db.query(User.id).filter(User.id == actor_id, User.tenant_id == tenant_id).scalar() if actor_id else None


def workflow_enabled(db: Session, tenant_id) -> bool:
    """Relecture activée par l'établissement (désactivée par défaut)."""
    settings = db.query(Tenant.settings).filter(Tenant.id == tenant_id).scalar()
    section = settings.get(SETTINGS_KEY) if isinstance(settings, dict) else None
    return isinstance(section, dict) and section.get("editorialWorkflow") is True


def needs_review(page: PublicPage, changes: dict) -> bool:
    """Vrai si une modification directe changerait le contenu ou mettrait la page en ligne."""
    before = snapshot_of(page)
    return (any(field in before and before[field] != value for field, value in changes.items())
            or (changes.get("is_published") is True and not page.is_published))


def add_version(db: Session, page: PublicPage, *, snapshot: dict, status: str, actor_id, base_number=None) -> PublicPageVersion:
    """Ajoute une version à une page verrouillée (``lock_page``), sans valider la transaction."""
    last = db.query(func.max(PublicPageVersion.number)).filter(PublicPageVersion.page_id == page.id).scalar() or 0
    author_id = member_id(db, page.tenant_id, actor_id)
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


def current_draft(db: Session, page_id, tenant_id) -> PublicPageVersion | None:
    return (
        db.query(PublicPageVersion)
        .filter(PublicPageVersion.page_id == page_id, PublicPageVersion.tenant_id == tenant_id,
                PublicPageVersion.status.in_(ACTIVE_STATUSES))
        .populate_existing().first()
    )


def revision_of(snapshot: dict) -> str:
    """Empreinte d'un contenu : sert de verrou optimiste entre deux enregistrements."""
    encoded = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:32]


def is_stale(db: Session, draft: PublicPageVersion) -> bool:
    """Vrai si la page en ligne a changé depuis la création du brouillon : chaque changement ajoute
    une version, de numéro supérieur (page verrouillée)."""
    return db.query(PublicPageVersion.id).filter(
        PublicPageVersion.page_id == draft.page_id, PublicPageVersion.number > draft.number,
    ).first() is not None


def save_draft(db: Session, page: PublicPage, draft: PublicPageVersion | None, changes: dict, actor_id) -> PublicPageVersion:
    """Crée le brouillon depuis la page en ligne, ou met à jour celui qui existe (page verrouillée)."""
    if draft is None:
        return add_version(db, page, snapshot={**snapshot_of(page), **changes}, status=VERSION_DRAFT, actor_id=actor_id)
    draft.snapshot = {**draft.snapshot, **changes}
    flag_modified(draft, "snapshot")
    # Toute modification annule la relecture ; la dernière personne à modifier ne peut pas valider.
    draft.status = VERSION_DRAFT
    draft.reviewer_id = None
    draft.author_id = member_id(db, page.tenant_id, actor_id)
    db.flush()
    return draft


def publish_draft(db: Session, page: PublicPage, draft: PublicPageVersion, actor_id) -> None:
    """Met le brouillon en ligne ; l'état remplacé rejoint l'historique (page verrouillée)."""
    snapshot = {field: draft.snapshot[field] for field in SNAPSHOT_FIELDS if field in draft.snapshot}
    if not isinstance(snapshot.get("content", []), list):
        snapshot["content"] = []  # ancien format « {} » : aucune section
    keep_previous_version(db, page, snapshot, actor_id)
    for field, value in snapshot.items():
        setattr(page, field, value)
    flag_modified(page, "content")
    page.is_published = True
    page.updated_at = datetime.now()
    draft.status = VERSION_PUBLISHED
    draft.published_at = datetime.now()
    db.flush()


def restore_to_draft(db: Session, page: PublicPage, version: PublicPageVersion, actor_id) -> PublicPageVersion:
    """Copie une version dans un nouveau brouillon ; le brouillon précédent reste dans l'historique."""
    db.query(PublicPageVersion).filter(
        PublicPageVersion.page_id == page.id, PublicPageVersion.status.in_(ACTIVE_STATUSES),
    ).update({"status": VERSION_ARCHIVED}, synchronize_session="fetch")
    db.flush()
    return add_version(db, page, snapshot=dict(version.snapshot), status=VERSION_DRAFT, actor_id=actor_id,
                       base_number=version.number)
