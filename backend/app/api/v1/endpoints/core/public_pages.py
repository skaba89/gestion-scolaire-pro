"""Public pages API endpoints.

Admin endpoints require authentication and appropriate roles.
Public endpoints are accessible without authentication.
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request, Query, Response
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from uuid import UUID
from datetime import datetime
import hashlib
import traceback
import logging
from slowapi import Limiter

from app.core.client_ip import get_client_ip
from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_resolution import enter_tenant_context_or_404, resolve_current_tenant_id
from app.utils.audit import log_audit
from app.schemas.public_pages import (
    PublicPageCreate,
    PublicPageUpdate,
    PublicPageResponse,
    PublicPageAdminListItem,
    PublicPageListItem,
    PublicPagePublicResponse,
    EditorialWorkflow,
    PublicPageChangesRequest,
    PublicPageDraftResponse,
    PublicPageDraftUpdate,
    PublicPagePublish,
    PublicPageReview,
    PublicPageVersionItem,
    PublicPageVersionResponse,
    PublicPageNavResponse,
    PageReorderRequest,
    PublicFormSubmissionCreate,
    PublicFormSubmissionResponse,
    PublicFormReplyCreate,
    PublicFormReplyResponse,
)
from app.models.public_page import PublicPage
from app.models.public_page_version import VERSION_APPROVED, VERSION_DRAFT, VERSION_IN_REVIEW, PublicPageVersion
from app.models.public_form_submission import PublicFormSubmission
from app.models.public_form_reply import REPLY_FAILED, REPLY_SENT, PublicFormReply
from app.models.tenant import Tenant
from app.services.public_page_versions import (
    SETTINGS_KEY,
    SNAPSHOT_FIELDS,
    current_draft,
    is_stale,
    keep_previous_version,
    lock_page,
    member_id,
    needs_review,
    publish_draft,
    restore_to_draft,
    revision_of,
    save_draft,
    workflow_enabled,
)


def _hash_ip(ip: str, tenant_slug: str) -> str:
    """Same sha256(value + scope + pepper) pattern already used for
    hash_external_sender() in whatsapp_service.py — non-reversible, and
    scoped so the same IP hashes differently per tenant (can't be used to
    correlate a visitor across unrelated schools' abuse logs)."""
    pepper = settings.SECRET_KEY or ""
    return hashlib.sha256(f"{ip}:{tenant_slug}:{pepper}".encode("utf-8")).hexdigest()[:16]


def _submit_form_rate_key(request: Request) -> str:
    """IP + tenant composite key: a global per-IP limit alone would let one
    bot exhaust its quota hammering tenant A and then move on to tenant B
    unaffected, and would also let a burst against many different tenants
    from behind one NAT/proxy (a real risk for a shared campus network)
    starve every tenant's quota at once. Scoping by tenant_slug keeps the
    limit meaningful per school."""
    tenant_slug = request.path_params.get("tenant_slug", "-")
    return f"{get_client_ip(request)}:{tenant_slug}"

limiter = Limiter(key_func=_submit_form_rate_key)

logger = logging.getLogger(__name__)


# ─── Role-based access helpers ────────────────────────────────────────

def _require_admin_or_director(current_user: dict):
    """Raise 403 if user is not TENANT_ADMIN or DIRECTOR."""
    roles = current_user.get("roles", [])
    if not any(r in ("TENANT_ADMIN", "DIRECTOR", "SUPER_ADMIN") for r in roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé aux TENANT_ADMIN ou DIRECTOR",
        )


def _may_publish(current_user: dict) -> bool:
    return any(r in ("TENANT_ADMIN", "DIRECTOR", "SUPER_ADMIN") for r in current_user.get("roles", []))


def _require_staff_min(current_user: dict):
    """Raise 403 if user is not TENANT_ADMIN, DIRECTOR, or STAFF."""
    roles = current_user.get("roles", [])
    if not any(r in ("TENANT_ADMIN", "DIRECTOR", "STAFF", "SUPER_ADMIN") for r in roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès réservé aux TENANT_ADMIN, DIRECTOR ou STAFF",
        )


def _get_tenant_id(request: Request, current_user: dict, db: Session) -> UUID:
    """Resolve tenant_id from current user (token or DB fallback)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        from app.models.user import User
        user_id = current_user.get("id")
        if user_id:
            user_db = db.query(User).filter(User.id == user_id).first()
            if user_db:
                tenant_id = str(user_db.tenant_id)
    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Aucun tenant associé à cet utilisateur",
        )
    try:
        return UUID(tenant_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ID tenant invalide",
        )


def _locked_page_or_404(db: Session, page_id, tenant_id) -> PublicPage:
    page = lock_page(db, page_id, tenant_id)
    if not page:
        raise HTTPException(status_code=404, detail="Page non trouvée")
    return page


def _editable_page(db: Session, page_id, tenant_id) -> PublicPage:
    """Page verrouillée et modifiable : une page archivée se remet d'abord en service."""
    page = _locked_page_or_404(db, page_id, tenant_id)
    if page.archived_at is not None:
        raise HTTPException(status_code=409, detail="Cette page est archivée")
    return page


def _address_taken(db: Session, tenant_id, slug, page_id=None) -> bool:
    """Adresse déjà utilisée par une autre page active de l'établissement."""
    query = db.query(PublicPage.id).filter(
        PublicPage.tenant_id == tenant_id, PublicPage.slug == slug, PublicPage.archived_at.is_(None))
    if page_id is not None:
        query = query.filter(PublicPage.id != page_id)
    return query.first() is not None


# ─── Admin router (requires auth) ─────────────────────────────────────

admin_router = APIRouter()


@admin_router.post("/", response_model=PublicPageResponse, status_code=status.HTTP_201_CREATED)
async def create_public_page(
    request: Request,
    page_in: PublicPageCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Create a new public page for the current tenant.
    Requires TENANT_ADMIN, DIRECTOR, or STAFF role.
    """
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    try:
        # Check slug uniqueness within tenant
        if _address_taken(db, tenant_id, page_in.slug):
            raise HTTPException(
                status_code=400,
                detail="Ce slug est déjà utilisé pour une page de ce tenant",
            )

        page = PublicPage(
            tenant_id=tenant_id,
            title=page_in.title,
            slug=page_in.slug,
            page_type=page_in.page_type,
            content=page_in.content or {"sections": []},
            template=page_in.template or "default",
            primary_color=page_in.primary_color,
            secondary_color=page_in.secondary_color,
            # PAGES-PUBLISH-01 (D1) : le personnel crée uniquement des brouillons.
            # Relecture activée : toute nouvelle page passe par une validation.
            is_published=(page_in.is_published and _may_publish(current_user)
                          and not workflow_enabled(db, tenant_id)),
            sort_order=page_in.sort_order,
            meta_title=page_in.meta_title,
            meta_description=page_in.meta_description,
            show_in_nav=page_in.show_in_nav,
            nav_label=page_in.nav_label,
        )
        db.add(page)
        db.flush()

        # log_audit() before the commit — it only flushes internally, so
        # calling it after db.commit() would write the audit row into a
        # transaction nothing ever commits, silently losing it.
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="CREATE_PUBLIC_PAGE",
            resource_type="PUBLIC_PAGE",
            resource_id=page.id,
            details={"title": page.title, "slug": page.slug, "page_type": page.page_type},
        )

        db.commit()
        db.refresh(page)

        return page
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error creating public page: %s", e, exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Erreur interne lors de la création de la page",
        )


@admin_router.get("/", response_model=List[PublicPageAdminListItem])
async def list_public_pages(
    request: Request,
    page_type: str | None = None,
    is_published: bool | None = None,
    archived: bool = False,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    List all pages for the current tenant (including drafts).
    Supports filtering by page_type and is_published.
    Requires TENANT_ADMIN, DIRECTOR, or STAFF role.
    """
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    query = db.query(PublicPage).filter(
        PublicPage.tenant_id == tenant_id,
        PublicPage.archived_at.isnot(None) if archived else PublicPage.archived_at.is_(None),
    )

    if page_type:
        query = query.filter(PublicPage.page_type == page_type.upper())
    if is_published is not None:
        query = query.filter(PublicPage.is_published == is_published)

    pages = query.order_by(PublicPage.sort_order, PublicPage.created_at).all()
    return pages


@admin_router.get("/editorial-workflow/", response_model=EditorialWorkflow)
def get_editorial_workflow(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Relecture des pages publiques activée ou non."""
    _require_staff_min(current_user)
    return {"enabled": workflow_enabled(db, _get_tenant_id(request, current_user, db))}


@admin_router.put("/editorial-workflow/", response_model=EditorialWorkflow)
def set_editorial_workflow(
    request: Request,
    body: EditorialWorkflow,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Active ou désactive la relecture : administration de l'établissement seulement."""
    if not any(r in ("TENANT_ADMIN", "SUPER_ADMIN") for r in current_user.get("roles", [])):
        raise HTTPException(status_code=403, detail="Accès réservé à l'administration de l'établissement")
    tenant_id = _get_tenant_id(request, current_user, db)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).populate_existing().with_for_update().first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    settings_now = tenant.settings if isinstance(tenant.settings, dict) else {}
    section = settings_now.get(SETTINGS_KEY) if isinstance(settings_now.get(SETTINGS_KEY), dict) else {}
    tenant.settings = {**settings_now, SETTINGS_KEY: {**section, "editorialWorkflow": body.enabled}}
    flag_modified(tenant, "settings")
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="SET_EDITORIAL_WORKFLOW",
        resource_type="TENANT",
        resource_id=tenant_id,
        details={"enabled": body.enabled},
    )
    db.commit()
    return {"enabled": body.enabled}


@admin_router.get("/submissions/", response_model=List[PublicFormSubmissionResponse])
async def list_form_submissions(
    request: Request,
    is_read: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Messages received through any page's "contact_form" widget."""
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    query = db.query(PublicFormSubmission).filter(PublicFormSubmission.tenant_id == tenant_id)
    if is_read is not None:
        query = query.filter(PublicFormSubmission.is_read == is_read)

    submissions = query.order_by(PublicFormSubmission.created_at.desc()).limit(limit).all()
    replies = _replies_by_submission(db, tenant_id, [s.id for s in submissions])
    return [
        PublicFormSubmissionResponse.model_validate(s).model_copy(update={"replies": replies.get(s.id, [])})
        for s in submissions
    ]


def _replies_by_submission(db: Session, tenant_id, submission_ids) -> dict:
    """Historique des réponses de plusieurs messages en une requête, avec le nom de l'auteur."""
    if not submission_ids:
        return {}
    from app.models.user import User

    rows = (
        db.query(PublicFormReply, User.first_name, User.last_name)
        .outerjoin(User, User.id == PublicFormReply.author_id)
        .filter(PublicFormReply.tenant_id == tenant_id, PublicFormReply.submission_id.in_(submission_ids))
        .order_by(PublicFormReply.created_at.asc())
        .all()
    )
    result: dict = {}
    for reply, first_name, last_name in rows:
        name = " ".join(part for part in (first_name, last_name) if part) or None
        result.setdefault(reply.submission_id, []).append(
            PublicFormReplyResponse.model_validate(reply).model_copy(update={"author_name": name})
        )
    return result


def _reply_email(tenant_name: str, submission: PublicFormSubmission, body: str, has_reply_to: bool) -> tuple:
    """Sujet, HTML et texte de la réponse. Tout contenu saisi (réponse, sujet et message du
    visiteur, nom de l'établissement) est échappé : aucune balise n'atteint la boîte du visiteur."""
    import html as html_module

    safe_school = html_module.escape(tenant_name)
    safe_body = html_module.escape(body)
    safe_original = html_module.escape(submission.message)
    original_subject = (submission.subject or "").strip()
    subject = f"Re : {original_subject} — {tenant_name}" if original_subject else f"Réponse de {tenant_name}"
    footer = ("Vous pouvez répondre directement à cet e-mail." if has_reply_to
              else "Pour nous répondre, utilisez le formulaire de contact de notre site.")
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;padding:32px">
      <h2 style="color:#1e3a5f">{safe_school}</h2>
      <p style="white-space:pre-wrap">{safe_body}</p>
      <p style="color:#6b7280;font-size:13px">{footer}</p>
      <hr style="border:none;border-top:1px solid #e5e7eb;margin:24px 0">
      <p style="color:#6b7280;font-size:13px">Votre message :</p>
      <p style="white-space:pre-wrap;color:#6b7280;font-size:13px;background:#f9fafb;padding:12px;border-radius:8px">{safe_original}</p>
    </div>"""
    text = f"{tenant_name}\n\n{body}\n\n{footer}\n\n---\nVotre message :\n{submission.message}"
    return subject, html, text


@admin_router.post("/submissions/{submission_id}/reply/", response_model=PublicFormReplyResponse,
                   status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
def reply_to_submission(
    request: Request,
    submission_id: UUID,
    payload: PublicFormReplyCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("admissions:write")),
):
    """Répond par e-mail à un message reçu (2026-11-25, Q-C1 : mêmes rôles que la boîte de
    réception — administration, direction, personnel — et permission admissions:write). Adresse de
    réponse : l'e-mail de contact publié par l'établissement (Q-C2), jamais celui de l'agent.
    La réponse est conservée avec son statut ; un échec d'envoi est enregistré ET signalé (502)."""
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    submission = db.query(PublicFormSubmission).filter(
        PublicFormSubmission.id == submission_id,
        PublicFormSubmission.tenant_id == tenant_id,
    ).first()
    if not submission:
        raise HTTPException(status_code=404, detail="Message introuvable")

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    landing = (tenant.settings or {}).get("landing") if tenant and isinstance(tenant.settings, dict) else None
    reply_to = ((landing or {}).get("contact_email") or "").strip() or None
    tenant_name = tenant.name if tenant else ""
    subject, html, text = _reply_email(tenant_name, submission, payload.message, bool(reply_to))

    from app.services.notifications import EmailSender
    sender = EmailSender(
        resend_api_key=settings.RESEND_API_KEY, smtp_host=settings.SMTP_HOST, smtp_port=settings.SMTP_PORT,
        smtp_user=settings.SMTP_USER, smtp_pass=settings.SMTP_PASS, from_email=settings.FROM_EMAIL,
        from_name=tenant_name or settings.FROM_NAME,
    )
    try:
        sent = sender.send(to=submission.email, subject=subject, html=html, text=text, reply_to=reply_to) is True
    except Exception:
        logger.error("Réponse à un message de contact : envoi impossible (établissement %s)", tenant_id, exc_info=True)
        sent = False

    reply = PublicFormReply(
        tenant_id=tenant_id, submission_id=submission.id, author_id=current_user.get("id"),
        body=payload.message, status=REPLY_SENT if sent else REPLY_FAILED,
    )
    submission.is_read = True
    db.add(reply)
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="REPLY_PUBLIC_FORM_MESSAGE",
              resource_type="PUBLIC_FORM_SUBMISSION", resource_id=str(submission.id),
              details={"status": reply.status})
    db.commit()
    db.refresh(reply)
    if not sent:
        raise HTTPException(status_code=502, detail=(
            "L'e-mail n'a pas pu être envoyé. La réponse est enregistrée comme « échec d'envoi » : "
            "vérifiez la configuration de l'envoi d'e-mails ou réessayez."))
    from app.models.user import User
    author = db.query(User.first_name, User.last_name).filter(User.id == reply.author_id).first()
    name = " ".join(part for part in (author or ()) if part) or None
    return PublicFormReplyResponse.model_validate(reply).model_copy(update={"author_name": name})


@admin_router.patch("/submissions/{submission_id}/mark-read/", response_model=PublicFormSubmissionResponse)
async def mark_submission_read(
    request: Request,
    submission_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    submission = db.query(PublicFormSubmission).filter(
        PublicFormSubmission.id == submission_id,
        PublicFormSubmission.tenant_id == tenant_id,
    ).first()
    if not submission:
        raise HTTPException(status_code=404, detail="Message introuvable")

    submission.is_read = True
    db.commit()
    db.refresh(submission)
    return submission


@admin_router.delete("/submissions/{submission_id}/", status_code=status.HTTP_204_NO_CONTENT)
async def delete_submission(
    request: Request,
    submission_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """RGPD (Phase 5): let a tenant admin erase a single message on
    request (e.g. the sender asked to be forgotten). Admin/director only —
    stricter than list/mark-read (staff can triage, but deletion is
    irreversible so it's gated higher, same rationale as delete_public_page
    below)."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    submission = db.query(PublicFormSubmission).filter(
        PublicFormSubmission.id == submission_id,
        PublicFormSubmission.tenant_id == tenant_id,
    ).first()
    if not submission:
        raise HTTPException(status_code=404, detail="Message introuvable")

    db.delete(submission)
    db.commit()
    return None


@admin_router.get("/submissions/export/")
async def export_submissions_csv(
    request: Request,
    is_read: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """RGPD (Phase 5): CSV export of this tenant's received messages —
    lets an admin keep their own copy before a purge, or hand over their
    own data on request. Tenant-scoped like every other endpoint here;
    never includes source_ip_hash (internal abuse-investigation use only,
    not something an export recipient needs)."""
    import csv
    import io

    from app.utils.csv_safety import csv_safe

    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    query = db.query(PublicFormSubmission).filter(PublicFormSubmission.tenant_id == tenant_id)
    if is_read is not None:
        query = query.filter(PublicFormSubmission.is_read == is_read)
    rows = query.order_by(PublicFormSubmission.created_at.desc()).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["date", "nom", "email", "telephone", "sujet", "message", "lu"])
    for row in rows:
        writer.writerow([
            row.created_at.isoformat() if row.created_at else "",
            # Saisi par un visiteur : jamais interprétable comme formule.
            csv_safe(row.name), csv_safe(row.email), csv_safe(row.phone), csv_safe(row.subject),
            csv_safe(row.message), "oui" if row.is_read else "non",
        ])

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=messages.csv"},
    )


@admin_router.get("/nav/", response_model=List[PublicPageNavResponse])
async def list_nav_pages(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    List pages that should appear in the navigation menu.
    Only includes published pages where show_in_nav=True.
    """
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    pages = (
        db.query(PublicPage)
        .filter(
            PublicPage.tenant_id == tenant_id,
            PublicPage.is_published == True,
            PublicPage.show_in_nav == True,
        )
        .order_by(PublicPage.sort_order)
        .all()
    )
    return pages


@admin_router.get("/{page_id}/", response_model=PublicPageResponse)
async def get_public_page(
    request: Request,
    page_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Get a single page by ID (admin view, includes draft info).
    Requires TENANT_ADMIN, DIRECTOR, or STAFF role.
    """
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    page = db.query(PublicPage).filter(
        PublicPage.id == page_id,
        PublicPage.tenant_id == tenant_id,
    ).first()
    if not page:
        raise HTTPException(status_code=404, detail="Page non trouvée")
    return page


@admin_router.put("/{page_id}/", response_model=PublicPageResponse)
def update_public_page(
    request: Request,
    page_id: UUID,
    page_in: PublicPageUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Update an existing public page.
    Requires TENANT_ADMIN or DIRECTOR role.
    """
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    page = _editable_page(db, page_id, tenant_id)

    try:
        # Build update dict from non-None fields
        update_data = page_in.model_dump(exclude_unset=True)

        if needs_review(page, update_data) and workflow_enabled(db, tenant_id):
            raise HTTPException(status_code=409, detail="La relecture est activée : passez par un brouillon validé")

        # Check slug uniqueness if slug is being changed
        new_slug = update_data.get("slug")
        if new_slug and new_slug != page.slug:
            if _address_taken(db, tenant_id, new_slug, page_id):
                raise HTTPException(
                    status_code=400,
                    detail="Ce slug est déjà utilisé pour une autre page",
                )

        # CMS-1a : l'état remplacé reste dans l'historique, dans la même transaction.
        keep_previous_version(db, page, update_data, current_user.get("id"))

        for field, value in update_data.items():
            if field == "content":
                setattr(page, field, value)
                flag_modified(page, "content")
            else:
                setattr(page, field, value)

        page.updated_at = datetime.now()

        # log_audit() before the commit — it only flushes internally, so
        # calling it after db.commit() would write the audit row into a
        # transaction nothing ever commits, silently losing it.
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="UPDATE_PUBLIC_PAGE",
            resource_type="PUBLIC_PAGE",
            resource_id=page.id,
            details={"title": page.title, "updated_fields": list(update_data.keys())},
        )

        db.commit()
        db.refresh(page)

        return page
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error updating public page: %s", e, exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Erreur interne lors de la mise à jour de la page",
        )


def _version_item(version: PublicPageVersion, author_name: Optional[str]) -> dict:
    return {"id": version.id, "number": version.number, "status": version.status,
            "title": version.snapshot.get("title") or "", "base_number": version.base_number,
            "author_name": author_name, "created_at": version.created_at}


def _page_versions(db: Session, tenant_id, page_id):
    """Versions d'une page de cet établissement, avec le nom de leur auteur ; 404 si la page n'en est pas."""
    from app.models.user import User

    if not db.query(PublicPage.id).filter(PublicPage.id == page_id, PublicPage.tenant_id == tenant_id).first():
        raise HTTPException(status_code=404, detail="Page non trouvée")
    return (
        db.query(PublicPageVersion, User.first_name, User.last_name)
        .outerjoin(User, User.id == PublicPageVersion.author_id)
        .filter(PublicPageVersion.page_id == page_id, PublicPageVersion.tenant_id == tenant_id)
    )


def _page_version_or_404(db: Session, tenant_id, page_id, version_id):
    row = _page_versions(db, tenant_id, page_id).filter(PublicPageVersion.id == version_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Version non trouvée")
    version, first_name, last_name = row
    return version, " ".join(part for part in (first_name, last_name) if part) or None


@admin_router.get("/{page_id}/versions/", response_model=List[PublicPageVersionItem])
def list_page_versions(
    request: Request,
    page_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Historique d'une page, de la plus récente à la plus ancienne (mêmes droits que la lecture)."""
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    rows = _page_versions(db, tenant_id, page_id).order_by(PublicPageVersion.number.desc()).limit(limit).all()
    return [_version_item(v, " ".join(p for p in (first, last) if p) or None) for v, first, last in rows]


@admin_router.get("/{page_id}/versions/{version_id}/", response_model=PublicPageVersionResponse)
def get_page_version(
    request: Request,
    page_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    version, author_name = _page_version_or_404(db, tenant_id, page_id, version_id)
    return {**_version_item(version, author_name), "snapshot": version.snapshot}


@admin_router.post("/{page_id}/versions/{version_id}/restore/", response_model=PublicPageVersionResponse,
                   status_code=status.HTTP_201_CREATED)
def restore_page_version(
    request: Request,
    page_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Copie une version dans un brouillon. La page en ligne n'est pas modifiée."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    page = _editable_page(db, page_id, tenant_id)
    version, _ = _page_version_or_404(db, tenant_id, page_id, version_id)
    draft = restore_to_draft(db, page, version, current_user.get("id"))
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="RESTORE_PUBLIC_PAGE_VERSION",
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"from_number": version.number, "draft_number": draft.number},
    )
    db.commit()
    draft, author_name = _page_version_or_404(db, tenant_id, page_id, draft.id)
    return {**_version_item(draft, author_name), "snapshot": draft.snapshot}


def _draft_response(db: Session, tenant_id, page_id, draft_id) -> dict:
    draft, author_name = _page_version_or_404(db, tenant_id, page_id, draft_id)
    return {**_version_item(draft, author_name), "snapshot": draft.snapshot,
            "revision": revision_of(draft.snapshot), "is_stale": is_stale(db, draft), "note": draft.note}


@admin_router.get("/{page_id}/draft/", response_model=PublicPageDraftResponse)
def get_page_draft(
    request: Request,
    page_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Brouillon en cours (mêmes droits que la lecture d'une page) ; 404 s'il n'y en a pas."""
    _require_staff_min(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    draft = current_draft(db, page_id, tenant_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Aucun brouillon pour cette page")
    return _draft_response(db, tenant_id, page_id, draft.id)


# Fonctions synchrones (PAGES-LOCK-01) : elles attendent un verrou de ligne hors de la boucle.
@admin_router.put("/{page_id}/draft/", response_model=PublicPageDraftResponse)
def save_page_draft(
    request: Request,
    page_id: UUID,
    draft_in: PublicPageDraftUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Crée ou met à jour le brouillon. La page en ligne n'est pas modifiée ; 409 si un autre
    enregistrement a eu lieu depuis la révision lue."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    page = _editable_page(db, page_id, tenant_id)
    draft = current_draft(db, page_id, tenant_id)
    if draft_in.revision != (revision_of(draft.snapshot) if draft else None):
        raise HTTPException(status_code=409, detail="Le brouillon a changé entre-temps ; rechargez avant de continuer")
    sent = draft_in.model_dump(exclude_unset=True)
    changes = {field: sent[field] for field in SNAPSHOT_FIELDS if field in sent}
    draft = save_draft(db, page, draft, changes, current_user.get("id"))
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="SAVE_PUBLIC_PAGE_DRAFT",
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"draft_number": draft.number, "updated_fields": list(changes)},
    )
    draft_id = draft.id
    db.commit()
    return _draft_response(db, tenant_id, page_id, draft_id)


def _review_step(db: Session, request: Request, current_user: dict, page_id, revision: str, *,
                 expected: tuple, status_after: str, action: str, note: Optional[str] = None, approve: bool = False) -> dict:
    """Étape de relecture sur une page verrouillée, auditée. 409 si elle n'est pas possible."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    page = _editable_page(db, page_id, tenant_id)
    if not workflow_enabled(db, tenant_id):
        raise HTTPException(status_code=409, detail="La relecture n'est pas activée")
    draft = current_draft(db, page_id, tenant_id)
    if not draft or revision != revision_of(draft.snapshot):
        raise HTTPException(status_code=409, detail="Le brouillon a changé entre-temps ; rechargez avant de continuer")
    if draft.status not in expected:
        raise HTTPException(status_code=409, detail="Cette étape n'est pas possible pour ce brouillon")
    reviewer_id = None
    if approve:
        reviewer_id = member_id(db, tenant_id, current_user.get("id"))
        if reviewer_id is None or reviewer_id == draft.author_id:
            raise HTTPException(
                status_code=403,
                detail="La validation revient à une autre personne de l'établissement que la dernière à avoir modifié le brouillon",
            )
    draft.status = status_after
    draft.reviewer_id = reviewer_id
    draft.note = note
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action=action,
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"draft_number": draft.number},
    )
    draft_id = draft.id
    db.commit()
    return _draft_response(db, tenant_id, page_id, draft_id)


@admin_router.post("/{page_id}/draft/submit/", response_model=PublicPageDraftResponse)
def submit_page_draft(
    request: Request,
    page_id: UUID,
    body: PublicPageReview,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Soumet le brouillon à la relecture."""
    return _review_step(db, request, current_user, page_id, body.revision, expected=(VERSION_DRAFT,),
                        status_after=VERSION_IN_REVIEW, action="SUBMIT_PUBLIC_PAGE_DRAFT")


@admin_router.post("/{page_id}/draft/request-changes/", response_model=PublicPageDraftResponse)
def request_page_draft_changes(
    request: Request,
    page_id: UUID,
    body: PublicPageChangesRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Renvoie le brouillon avec une explication."""
    return _review_step(db, request, current_user, page_id, body.revision, expected=(VERSION_IN_REVIEW, VERSION_APPROVED),
                        status_after=VERSION_DRAFT, action="REQUEST_PUBLIC_PAGE_CHANGES", note=body.note)


@admin_router.post("/{page_id}/draft/approve/", response_model=PublicPageDraftResponse)
def approve_page_draft(
    request: Request,
    page_id: UUID,
    body: PublicPageReview,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Valide le brouillon : jamais la dernière personne à l'avoir modifié."""
    return _review_step(db, request, current_user, page_id, body.revision, expected=(VERSION_IN_REVIEW,),
                        status_after=VERSION_APPROVED, action="APPROVE_PUBLIC_PAGE_DRAFT", approve=True)


@admin_router.post("/{page_id}/publish/", response_model=PublicPageResponse)
def publish_page_draft(
    request: Request,
    page_id: UUID,
    publish_in: PublicPagePublish,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Met le brouillon en ligne. 409 si le brouillon ou la page en ligne a changé ; pour la page,
    ``replace_newer`` confirme le remplacement (la version remplacée reste dans l'historique)."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    page = _editable_page(db, page_id, tenant_id)
    draft = current_draft(db, page_id, tenant_id)
    if not draft or publish_in.revision != revision_of(draft.snapshot):
        raise HTTPException(status_code=409, detail="Le brouillon a changé entre-temps ; rechargez avant de continuer")
    if draft.status != VERSION_APPROVED and workflow_enabled(db, tenant_id):
        raise HTTPException(status_code=409, detail="Ce brouillon doit être validé avant publication")
    if is_stale(db, draft) and not publish_in.replace_newer:
        raise HTTPException(status_code=409, detail="La page en ligne a changé depuis la création du brouillon")
    if _address_taken(db, tenant_id, draft.snapshot.get("slug"), page.id):
        raise HTTPException(status_code=400, detail="Ce slug est déjà utilisé pour une autre page")
    publish_draft(db, page, draft, current_user.get("id"))
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="PUBLISH_PUBLIC_PAGE_DRAFT",
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"draft_number": draft.number, "replace_newer": publish_in.replace_newer},
    )
    db.commit()
    db.refresh(page)
    return page


@admin_router.delete("/{page_id}/", status_code=status.HTTP_200_OK)
def delete_public_page(
    request: Request,
    page_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Archive une page (CMS-1d, D4) : dépubliée et retirée des listes ; contenu, historique et messages
    sont conservés. Même route et mêmes droits que la suppression remplacée.
    Requires TENANT_ADMIN or DIRECTOR role.
    """
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    page = _locked_page_or_404(db, page_id, tenant_id)
    if page.archived_at is not None:
        return {"detail": "Page archivée"}
    page.archived_at = datetime.now()
    page.is_published = False

    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="ARCHIVE_PUBLIC_PAGE",
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"title": page.title, "slug": page.slug},
    )

    db.commit()

    return {"detail": "Page archivée"}


@admin_router.post("/{page_id}/unarchive/", response_model=PublicPageResponse)
def unarchive_public_page(
    request: Request,
    page_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Remet une page archivée en service, non publiée ; 409 si son adresse est reprise."""
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)
    page = _locked_page_or_404(db, page_id, tenant_id)
    if page.archived_at is None:
        return page
    if _address_taken(db, tenant_id, page.slug, page.id):
        raise HTTPException(status_code=409, detail="L'adresse de cette page est utilisée par une autre page")
    page.archived_at = None
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UNARCHIVE_PUBLIC_PAGE",
        resource_type="PUBLIC_PAGE",
        resource_id=page.id,
        details={"title": page.title, "slug": page.slug},
    )
    db.commit()
    db.refresh(page)
    return page


@admin_router.post("/reorder/", status_code=status.HTTP_200_OK)
def reorder_public_pages(
    request: Request,
    reorder_in: PageReorderRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    Reorder pages by updating sort_order for multiple pages.
    Requires TENANT_ADMIN or DIRECTOR role.
    """
    _require_admin_or_director(current_user)
    tenant_id = _get_tenant_id(request, current_user, db)

    try:
        updated_count = 0
        for item in reorder_in.pages:
            page = db.query(PublicPage).filter(
                PublicPage.id == item.page_id,
                PublicPage.tenant_id == tenant_id,
            ).first()
            if page:
                page.sort_order = item.sort_order
                page.updated_at = datetime.now()
                updated_count += 1
            else:
                logger.warning(
                    f"Reorder: page {item.page_id} not found in tenant {tenant_id}"
                )

        # log_audit() before the commit — it only flushes internally, so
        # calling it after db.commit() would write the audit row into a
        # transaction nothing ever commits, silently losing it.
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="REORDER_PUBLIC_PAGES",
            resource_type="PUBLIC_PAGE",
            resource_id=None,
            details={"updated_count": updated_count},
        )

        db.commit()

        return {
            "detail": f"{updated_count} page(s) réordonnée(s) avec succès",
            "updated_count": updated_count,
        }
    except Exception as e:
        logger.error("Error reordering public pages: %s", e, exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Erreur interne lors du réordonnancement",
        )


# ─── Public router (NO auth required) ─────────────────────────────────

public_router = APIRouter()

# PAGES-RLS-01 : ces routes sont exemptées du TenantMiddleware (aucun jeton). Chacune pose elle-même
# le contexte RLS de l'établissement ACTIF trouvé par son identifiant ; sans lui, le rôle d'exécution
# restreint ne voit aucune ligne.

# Read-only public browsing routes below — see the matching comment on
# app/api/v1/endpoints/core/tenants.py::public_browsing_limiter for why
# these carry a much higher ceiling than the app-wide 100/minute default
# (real production incident, 2026-08-22) and for why get_client_ip
# (not slowapi's raw get_remote_address) is required behind Render's
# proxy (root-caused and fixed 2026-08-28, see app/core/client_ip.py).
public_browsing_limiter = Limiter(key_func=get_client_ip)


@public_router.get("/{tenant_slug}/pages/", response_model=List[PublicPageListItem])
@public_browsing_limiter.limit("300/minute")
async def list_published_pages_public(
    request: Request,
    tenant_slug: str,
    db: Session = Depends(get_db),
):
    """
    List published pages for a tenant by slug (public, no auth required).
    Only returns published pages ordered by sort_order.
    """
    tenant = db.query(Tenant).filter(
        Tenant.slug == tenant_slug,
        Tenant.is_active == True,
    ).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    enter_tenant_context_or_404(db, tenant.id)

    pages = (
        db.query(PublicPage)
        .filter(
            PublicPage.tenant_id == tenant.id,
            PublicPage.is_published == True,
        )
        .order_by(PublicPage.sort_order, PublicPage.created_at)
        .all()
    )
    return pages


@public_router.get("/{tenant_slug}/nav/", response_model=List[PublicPageNavResponse])
@public_browsing_limiter.limit("300/minute")
async def list_nav_pages_public(
    request: Request,
    tenant_slug: str,
    db: Session = Depends(get_db),
):
    """
    Get navigation menu items for a tenant by slug (public, no auth required).
    Only includes published pages where show_in_nav=True.
    """
    tenant = db.query(Tenant).filter(
        Tenant.slug == tenant_slug,
        Tenant.is_active == True,
    ).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    enter_tenant_context_or_404(db, tenant.id)

    pages = (
        db.query(PublicPage)
        .filter(
            PublicPage.tenant_id == tenant.id,
            PublicPage.is_published == True,
            PublicPage.show_in_nav == True,
        )
        .order_by(PublicPage.sort_order)
        .all()
    )
    return pages


@public_router.get("/{tenant_slug}/pages/{page_slug}/", response_model=PublicPagePublicResponse)
@public_browsing_limiter.limit("300/minute")
async def get_published_page_public(
    request: Request,
    tenant_slug: str,
    page_slug: str,
    db: Session = Depends(get_db),
):
    """
    Get a single published page by tenant slug + page slug (public, no auth required).
    Returns 404 if the page is not published or not found.
    """
    tenant = db.query(Tenant).filter(
        Tenant.slug == tenant_slug,
        Tenant.is_active == True,
    ).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    enter_tenant_context_or_404(db, tenant.id)

    page = db.query(PublicPage).filter(
        PublicPage.tenant_id == tenant.id,
        PublicPage.slug == page_slug,
        PublicPage.is_published == True,
    ).first()
    if not page:
        raise HTTPException(status_code=404, detail="Page non trouvée")

    return page


@public_router.post("/{tenant_slug}/submit-form/", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def submit_public_form(
    request: Request,
    tenant_slug: str,
    body: PublicFormSubmissionCreate,
    db: Session = Depends(get_db),
):
    """
    Receive a "contact_form" widget submission (public, no auth required).

    ContactFormSection (the actual form a visitor fills in) previously only
    ever called setSubmitted(true) client-side — nothing was ever sent
    here, so this endpoint is what makes it a real form.

    Hardened (Phase 1 security pass): honeypot check, per-IP+tenant rate
    limit (see _submit_form_rate_key), strict field lengths, real email
    validation + normalization, and a spam-shape heuristic on the message
    (see PublicFormSubmissionCreate) — all rejections a bot triggers are
    logged with a hashed IP only, never the submitted content.
    """
    ip_hash = _hash_ip(get_client_ip(request), tenant_slug)

    # Honeypot: a real visitor's browser never populates this field (it's
    # hidden via CSS, not `type="hidden"` — some bots skip those but still
    # fill anything visually present in the DOM). Bail out BEFORE touching
    # the DB or even checking the tenant exists: a bot gets a
    # success-shaped, contentless response and no information about why,
    # so it can't distinguish "blocked" from "this tenant doesn't exist"
    # from "it worked".
    if body.website:
        logger.info("submit_public_form: honeypot triggered ip_hash=%s tenant=%s", ip_hash, tenant_slug)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    tenant = db.query(Tenant).filter(
        Tenant.slug == tenant_slug,
        Tenant.is_active == True,
    ).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Établissement non trouvé")
    enter_tenant_context_or_404(db, tenant.id)

    if body.page_id:
        page_exists = db.query(PublicPage.id).filter(
            PublicPage.id == body.page_id,
            PublicPage.tenant_id == tenant.id,
        ).first()
        if not page_exists:
            raise HTTPException(status_code=404, detail="Page non trouvée")

    submission = PublicFormSubmission(
        tenant_id=tenant.id,
        page_id=body.page_id,
        name=body.name,
        email=body.email,
        phone=body.phone,
        subject=body.subject,
        message=body.message,
        source_ip_hash=ip_hash,
    )
    db.add(submission)
    db.commit()
    db.refresh(submission)

    # Notify tenant admins outside the request path (Phase 2) — never let a
    # notification failure turn a successfully-stored message into a
    # failed submission for the visitor.
    try:
        from app.core.jobs import enqueue_job

        await enqueue_job(
            "send_public_form_submission_alert",
            tenant_id=str(tenant.id),
            submission_id=str(submission.id),
        )
    except Exception as exc:  # pragma: no cover - enqueue_job already fails open
        logger.warning("submit_public_form: could not enqueue notification job: %s", exc)

    return {"success": True}
