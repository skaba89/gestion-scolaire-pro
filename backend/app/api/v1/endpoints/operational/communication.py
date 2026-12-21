import logging
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from uuid import UUID
import datetime, json

from app.core.cycle_scope import family_account_scope_sql, is_student_scope_restricted, scoped_class_ids, student_scope_clause
from app.core.database import get_db
from app.core.idempotency import get_idempotent_response_or_lock, store_idempotent_response
from app.core.security import get_current_user, require_permission, user_has_permission
from app.core.tenant_refs import ensure_in_tenant
from app.core.tenant_resolution import resolve_current_tenant_id
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)
router = APIRouter()

# ─── Schemas ──────────────────────────────────────────────────────────────────

class AnnouncementCreate(BaseModel):
    title: str
    content: str
    target_roles: List[str]
    pinned: bool = False

class MessageCreate(BaseModel):
    content: str
    conversation_id: Optional[str] = None  # existing conversation
    recipient_id: Optional[str] = None      # create new 1-on-1 conversation

class ConversationCreate(BaseModel):
    recipient_id: str
    initial_message: Optional[str] = None


class WhatsAppReplyCreate(BaseModel):
    body: str
    parent_id: Optional[str] = None
    student_id: Optional[str] = None


# ─── Announcements ────────────────────────────────────────────────────────────

# Rôles proposés par le formulaire d'annonce : tous cochés = annonce pour tout le monde,
# y compris les rôles que le formulaire ne propose pas (ancien élève, par exemple).
ANNOUNCEMENT_ROLES = {"TENANT_ADMIN", "DIRECTOR", "TEACHER", "STUDENT", "PARENT", "STAFF"}


def _announcement_audience_sql(user: dict) -> tuple[str, dict]:
    """Une annonce n'est lue que par ses destinataires, son auteur et ceux qui gèrent les
    annonces (communications:write). Sans destinataire précisé, elle est pour tout le monde.
    ``to_jsonb`` : la colonne est JSONB ou text[] selon l'ancienneté de la base ; une
    liste vide y est enregistrée « {} » (littéral de tableau PostgreSQL lu comme du JSON)."""
    if user_has_permission(user, "communications:write"):
        return "", {}
    roles = set(user.get("roles") or [])
    if "DEPARTMENT_HEAD" in roles:
        roles |= {"STAFF", "TEACHER"}  # non proposé par le formulaire : il reçoit celles de l'équipe
    targets = "COALESCE(to_jsonb(target_roles), '[]'::jsonb)"
    return f""" AND (author_id = CAST(:reader_id AS uuid)
              OR {targets} IN ('[]'::jsonb, '{{}}'::jsonb, 'null'::jsonb)
              OR {targets} @> CAST(:everyone AS jsonb)
              OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(
                         CASE WHEN jsonb_typeof({targets}) = 'array' THEN {targets} ELSE '[]'::jsonb END) AS r(role)
                         WHERE r.role = ANY(:reader_roles)))""", {
        "reader_id": str(user.get("id")), "everyone": json.dumps(sorted(ANNOUNCEMENT_ROLES)),
        "reader_roles": sorted(roles),
    }


@router.get("/announcements/")
def get_announcements(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        audience, binds = _announcement_audience_sql(current_user)
        query = text(f"""
            SELECT id, tenant_id, author_id, title, content, target_roles, pinned, published_at, created_at, deleted_at
            FROM announcements
            WHERE tenant_id = :tenant_id AND deleted_at IS NULL{audience}
            ORDER BY pinned DESC, created_at DESC, id DESC
            LIMIT :limit OFFSET :offset
        """)
        result = db.execute(query, {
            "tenant_id": tenant_id, "limit": page_size, "offset": (page - 1) * page_size, **binds,
        }).mappings().all()
        return result
    except Exception as e:
        db.rollback()
        logger.error("Error getting announcements: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/announcements/")
def create_announcement(
    request: Request,
    announcement: AnnouncementCreate,
    db: Session = Depends(get_db),
    # SECURITY (institutional-readiness audit, 2026-09): previously
    # get_current_user() only — any authenticated user of any role
    # (STUDENT, PARENT, ALUMNI included) could broadcast a school-wide
    # announcement. GET /announcements/ needs no permission, but only returns
    # what is addressed to the reader (_announcement_audience_sql).
    current_user: dict = Depends(require_permission("communications:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        author_id = current_user.get("id")
        try:
            result = db.execute(text("""
                INSERT INTO announcements (id, tenant_id, author_id, title, content, target_roles, pinned, published_at, created_at)
                VALUES (gen_random_uuid(), :tenant_id, :author_id, :title, :content, :target_roles, :pinned, :published_at, NOW())
                RETURNING id, tenant_id, author_id, title, content, target_roles, pinned, published_at, created_at, deleted_at
            """), {
                "tenant_id": tenant_id, "author_id": author_id,
                "title": announcement.title, "content": announcement.content,
                "target_roles": announcement.target_roles,
                "pinned": announcement.pinned, "published_at": datetime.datetime.now()
            }).mappings().first()
            db.commit()
            return result
        except Exception:
            db.rollback()
            result = db.execute(text("""
                INSERT INTO announcements (tenant_id, author_id, title, content, target_roles, pinned, published_at)
                VALUES (:tenant_id, :author_id, :title, :content, cast(:target_roles as jsonb), :pinned, :published_at)
                RETURNING id, tenant_id, author_id, title, content, target_roles, pinned, published_at, created_at, deleted_at
            """), {
                "tenant_id": tenant_id, "author_id": author_id,
                "title": announcement.title, "content": announcement.content,
                "target_roles": json.dumps(announcement.target_roles),
                "pinned": announcement.pinned, "published_at": datetime.datetime.now()
            }).mappings().first()
            db.commit()
            return result
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating announcement: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.delete("/announcements/{announcement_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_announcement(
    request: Request,
    announcement_id: UUID,
    db: Session = Depends(get_db),
    # SECURITY: same fix as create_announcement above — previously anyone
    # authenticated could delete any announcement, no role or ownership
    # check at all.
    current_user: dict = Depends(require_permission("communications:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        db.execute(text("""
            UPDATE announcements SET deleted_at = NOW() 
            WHERE id = :id AND tenant_id = :tenant_id
        """), {"id": str(announcement_id), "tenant_id": tenant_id})
        db.commit()
        return None
    except Exception as e:
        db.rollback()
        logger.error("Error deleting announcement: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Messaging Helper endpoints ───────────────────────────────────────────────

def _recipient_scope_sql(db: Session, tenant_id: str, user: dict, alias: str = "u"):
    """Périmètre par cycle des destinataires (messagerie, décision Q-B3-2) : ``("", [])`` pour un
    compte non restreint. Compte restreint : tout le personnel (rôle autre qu'élève, parent ou
    ancien) ; un parent seulement s'il a un enfant dans le périmètre ; un élève seulement s'il est
    lui-même dans le périmètre ; jamais un ancien élève. Paramètres liés uniquement."""
    if not is_student_scope_restricted(user):
        return "", []
    sql, binds = family_account_scope_sql(db, tenant_id, user, alias)
    return f" AND {sql}", binds


def _require_thread_in_scope(db: Session, tenant_id: str, user: dict, thread) -> None:
    """Fil WhatsApp : pour un compte restreint, l'élève du fil doit être dans le périmètre ; fil
    sans élève ou hors périmètre : 404 identique à un fil inexistant."""
    if not is_student_scope_restricted(user):
        return
    from app.models import Student
    in_scope = thread.student_id is not None and db.query(Student.id).filter(
        Student.id == thread.student_id, Student.tenant_id == tenant_id,
        student_scope_clause(Student.id, scoped_class_ids(db, tenant_id, user), tenant_id=tenant_id),
    ).first() is not None
    if not in_scope:
        raise HTTPException(status_code=404, detail="Conversation introuvable")


@router.get("/messaging/users/")
def get_messaging_users(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): had NO
    # permission check at all (get_current_user only) — any authenticated
    # tenant user (STUDENT/PARENT/ALUMNI included) could enumerate every
    # user's id/name/email/roles tenant-wide. Frontend only calls this from
    # admin composer components (AdminMessageComposer/ExternalMessageComposer,
    # both rendered exclusively on /admin/messages and /admin/users), so
    # gating on users:read matches its real "list all users" semantics and
    # the roles already meant to reach it.
    current_user: dict = Depends(require_permission("users:read"))
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        # Périmètre par cycle : personnel, parents et élèves des cycles du compte seulement.
        scope_sql, scope_binds = _recipient_scope_sql(db, tenant_id, current_user)
        rows = db.execute(text(f"""
            SELECT u.id, u.first_name, u.last_name, u.email,
                   array_agg(DISTINCT ur.role) AS roles
            FROM users u
            LEFT JOIN user_roles ur ON ur.user_id = u.id
            WHERE u.tenant_id = :tenant_id{scope_sql}
            GROUP BY u.id, u.first_name, u.last_name, u.email
            ORDER BY u.last_name, u.first_name, u.id
            LIMIT :limit OFFSET :offset
        """).bindparams(*scope_binds), {
            "tenant_id": tenant_id, "limit": page_size, "offset": (page - 1) * page_size,
        }).mappings().all()
        return [
            {**dict(r), "roles": [role for role in r["roles"] if role]}
            for r in rows
        ]
    except Exception as e:
        db.rollback()
        logger.error("Error getting messaging users: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/messaging/recipients/")
def get_messaging_recipients(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("communications:write")),
):
    """Destinataires possibles du formulaire de rédaction de l'administration.

    2026-11-12 (audit de recette) : les formulaires appelaient
    /messaging/users/ (users:read) — le comptable, qui rédige des messages
    (communications:write) sans voir la liste complète des comptes, recevait
    403 et ne pouvait choisir aucun destinataire. Ici :
    - avec users:read : tous les comptes de l'établissement, e-mail compris
      (comportement inchangé pour l'administration) ;
    - sinon : personnel et parents (comptes ayant au moins un rôle autre que
      STUDENT/ALUMNI), sans e-mail.
    """
    from app.core.security import user_has_permission
    full = user_has_permission(current_user, "users:read")
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle : personnel, parents et élèves des cycles du compte seulement.
    scope_sql, scope_binds = _recipient_scope_sql(db, tenant_id, current_user)
    rows = db.execute(text(f"""
        SELECT u.id, u.first_name, u.last_name, u.email,
               array_agg(DISTINCT ur.role) AS roles
        FROM users u
        LEFT JOIN user_roles ur ON ur.user_id = u.id
        WHERE u.tenant_id = :tenant_id AND u.is_active{scope_sql}
        GROUP BY u.id, u.first_name, u.last_name, u.email
        {"" if full else "HAVING bool_or(ur.role NOT IN ('STUDENT', 'ALUMNI'))"}
        ORDER BY u.last_name, u.first_name, u.id
        LIMIT :limit OFFSET :offset
    """).bindparams(*scope_binds), {"tenant_id": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).mappings().all()
    out = []
    for r in rows:
        item = {"id": str(r["id"]), "first_name": r["first_name"], "last_name": r["last_name"],
                "roles": [role for role in (r["roles"] or []) if role]}
        if full:
            item["email"] = r["email"]
        out.append(item)
    return out


@router.get("/messaging/teacher-recipients/")
def get_teacher_recipients(
    request: Request,
    db: Session = Depends(get_db),
    # TEACHER-RECIPIENTS-STATUS-01 (Q-T1, 2026-11-24) : était get_current_user seul — un élève ou
    # un parent obtenait la liste de tous les enseignants, e-mails compris. users:read est détenue
    # par tout le personnel (enseignant et chef de département compris) et par aucune famille ;
    # aucun écran élève ou parent n'appelle cette route.
    current_user: dict = Depends(require_permission("users:read")),
):
    try:
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        # Parents des élèves des classes de l'enseignant. Correctif : statut comparé en majuscules
        # (stocké « ACTIVE » : la liste était vide), inscription de l'année en cours (toute
        # inscription active s'il n'y en a pas), établissement imposé sur chaque table jointe.
        parents = db.execute(text("""
            SELECT DISTINCT u.id, u.first_name, u.last_name, u.email, 'Parent' as info
            FROM teacher_assignments ta
            JOIN enrollments e ON e.class_id = ta.classroom_id AND e.tenant_id = ta.tenant_id
                AND UPPER(e.status) = 'ACTIVE'
                AND (e.academic_year_id IN (SELECT ay.id FROM academic_years ay
                                            WHERE ay.tenant_id = ta.tenant_id AND ay.is_current IS TRUE)
                     OR NOT EXISTS (SELECT 1 FROM academic_years ay
                                    WHERE ay.tenant_id = ta.tenant_id AND ay.is_current IS TRUE))
            JOIN parent_students ps ON ps.student_id = e.student_id AND ps.tenant_id = ta.tenant_id
            JOIN users u ON u.id = ps.parent_id AND u.tenant_id = ta.tenant_id
            WHERE ta.user_id = :user_id AND ta.tenant_id = :tenant_id
        """), {"user_id": user_id, "tenant_id": tenant_id}).mappings().all()

        teachers = db.execute(text("""
            SELECT DISTINCT u.id, u.first_name, u.last_name, u.email, 'Enseignant' as info
            FROM teacher_assignments ta
            JOIN users u ON u.id = ta.user_id AND u.tenant_id = ta.tenant_id
            WHERE ta.tenant_id = :tenant_id AND ta.user_id != :user_id
        """), {"user_id": user_id, "tenant_id": tenant_id}).mappings().all()

        def fmt(row):
            return {
                "id": str(row["id"]),
                "name": f"{row.get('first_name', '')} {row.get('last_name', '')}".strip(),
                "first_name": row.get("first_name", ""),
                "last_name": row.get("last_name", ""),
                "email": row.get("email", ""),
                "info": row.get("info", "")
            }
        return [fmt(r) for r in list(parents) + list(teachers)]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error getting teacher recipients: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Conversations ────────────────────────────────────────────────────────────

@router.get("/conversations/")
def list_conversations(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        """List all conversations for the current user with last message preview."""
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        rows = db.execute(text("""
            SELECT 
                c.id, c.type, c.title, c.tenant_id, c.created_at,
                m.content AS last_message, m.created_at AS last_message_at,
                sender.first_name AS sender_first, sender.last_name AS sender_last,
                COUNT(um.id) FILTER (WHERE um.is_read = false AND um.user_id = :user_id) AS unread_count,
                -- Other participant info for 1-on-1 conversations
                (
                    SELECT CONCAT(u2.first_name, ' ', u2.last_name) 
                    FROM conversation_participants cp2
                    JOIN users u2 ON u2.id = cp2.user_id
                    WHERE cp2.conversation_id = c.id AND cp2.user_id != :user_id
                    LIMIT 1
                ) AS other_name,
                (
                    SELECT cp2.user_id
                    FROM conversation_participants cp2
                    WHERE cp2.conversation_id = c.id AND cp2.user_id != :user_id
                    LIMIT 1
                ) AS other_user_id
            FROM conversations c
            JOIN conversation_participants cp ON cp.conversation_id = c.id AND cp.user_id = :user_id
            LEFT JOIN messages m ON m.id = (
                SELECT id FROM messages WHERE conversation_id = c.id ORDER BY created_at DESC LIMIT 1
            )
            LEFT JOIN users sender ON sender.id = m.sender_id
            LEFT JOIN user_message_status um ON um.message_id = m.id
            WHERE c.tenant_id = :tenant_id
            GROUP BY c.id, c.type, c.title, c.tenant_id, c.created_at, m.content, m.created_at,
                     sender.first_name, sender.last_name
            ORDER BY COALESCE(m.created_at, c.created_at) DESC, c.id DESC
            LIMIT :limit OFFSET :offset
        """), {
            "user_id": user_id, "tenant_id": tenant_id,
            "limit": page_size, "offset": (page - 1) * page_size,
        }).fetchall()

        return [{
            "id": str(r.id), "type": r.type, "title": r.title or r.other_name,
            "last_message": r.last_message,
            "last_message_at": r.last_message_at.isoformat() if r.last_message_at else None,
            "sender_name": f"{r.sender_first or ''} {r.sender_last or ''}".strip(),
            "unread_count": int(r.unread_count or 0),
            "other_user_id": str(r.other_user_id) if r.other_user_id else None,
        } for r in rows]
    except Exception as e:
        db.rollback()
        logger.error("Error listing conversations: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/conversations/", status_code=status.HTTP_201_CREATED)
def create_or_find_conversation(
    request: Request,
    body: ConversationCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Find or create a direct 1-on-1 conversation. Returns conversation_id."""
    # 2026-11-11 (CRAWL-W) : le destinataire n'était pas vérifié — une
    # conversation pouvait inclure un utilisateur d'un autre établissement
    # (clé étrangère vérifiée sans RLS) ; un identifiant inconnu donnait 500.
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    ensure_in_tenant(db, tenant_id, "users", body.recipient_id)
    # Périmètre par cycle : un compte restreint n'écrit qu'aux destinataires de sa liste filtrée
    # (même 404 qu'un utilisateur d'un autre établissement, sans écriture).
    scope_sql, scope_binds = _recipient_scope_sql(db, tenant_id, current_user)
    if scope_sql and db.execute(text(
        f"SELECT 1 FROM users u WHERE u.id = :rid AND u.tenant_id = :tenant_id{scope_sql}"
    ).bindparams(*scope_binds), {"rid": str(body.recipient_id), "tenant_id": tenant_id}).first() is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable dans cet établissement")
    if str(body.recipient_id) == str(current_user.get("id")):
        raise HTTPException(status_code=422, detail="Impossible d'ouvrir une conversation avec soi-même")
    try:
        user_id = current_user.get("id")
        # Check if 1-on-1 conversation already exists
        existing = db.execute(text("""
            SELECT c.id FROM conversations c
            JOIN conversation_participants cp1 ON cp1.conversation_id = c.id AND cp1.user_id = :user_id
            JOIN conversation_participants cp2 ON cp2.conversation_id = c.id AND cp2.user_id = :recipient_id
            WHERE c.type = 'DIRECT' AND c.tenant_id = :tenant_id
            LIMIT 1
        """), {"user_id": user_id, "recipient_id": body.recipient_id, "tenant_id": tenant_id}).fetchone()

        if existing:
            conv_id = str(existing.id)
        else:
            conv_id = db.execute(text("""
                INSERT INTO conversations (tenant_id, type, created_at)
                VALUES (:tenant_id, 'DIRECT', NOW())
                RETURNING id
            """), {"tenant_id": tenant_id}).scalar()

            db.execute(text("""
                INSERT INTO conversation_participants (conversation_id, user_id)
                VALUES (:conv_id, :user1), (:conv_id, :user2)
            """), {"conv_id": str(conv_id), "user1": user_id, "user2": body.recipient_id})

        # Send initial message if provided
        if body.initial_message:
            msg_id = db.execute(text("""
                INSERT INTO messages (conversation_id, sender_id, content, tenant_id, created_at)
                VALUES (:conv_id, :sender_id, :content, :tenant_id, NOW())
                RETURNING id
            """), {"conv_id": str(conv_id), "sender_id": user_id,
                   "content": body.initial_message, "tenant_id": tenant_id}).scalar()
            db.execute(text("""
                INSERT INTO user_message_status (message_id, user_id, is_read)
                SELECT :msg_id, cp.user_id, (cp.user_id = :sender_id)
                FROM conversation_participants cp WHERE cp.conversation_id = :conv_id
            """), {"msg_id": str(msg_id), "sender_id": user_id, "conv_id": str(conv_id)})

        db.commit()
        return {"conversation_id": str(conv_id)}
    except Exception as e:
        db.rollback()
        logger.error("Error creating conversation: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Messages ─────────────────────────────────────────────────────────────────

@router.get("/conversations/{conversation_id}/messages/")
def get_messages(
    request: Request,
    conversation_id: str,
    before: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        """Get messages for a conversation with pagination. Also marks messages as read."""
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        # Verify user is participant
        part = db.execute(text("""
            SELECT id FROM conversation_participants
            WHERE conversation_id = :conv_id AND user_id = :user_id
        """), {"conv_id": conversation_id, "user_id": user_id}).fetchone()
        if not part:
            raise HTTPException(status_code=403, detail="Accès refusé")

        cursor = f"AND m.created_at < :before" if before else ""
        params: dict = {"conv_id": conversation_id, "limit": limit}
        if before:
            params["before"] = before

        rows = db.execute(text(f"""
            SELECT m.id, m.content, m.created_at, m.sender_id,
                   u.first_name AS sender_first, u.last_name AS sender_last,
                   u.avatar_url AS sender_avatar,
                   ums.is_read
            FROM messages m
            LEFT JOIN users u ON u.id = m.sender_id
            LEFT JOIN user_message_status ums ON ums.message_id = m.id AND ums.user_id = :user_id
            WHERE m.conversation_id = :conv_id {cursor}
            ORDER BY m.created_at DESC
            LIMIT :limit
        """), {**params, "user_id": user_id}).fetchall()

        # Mark as read
        db.execute(text("""
            UPDATE user_message_status SET is_read = true
            WHERE user_id = :user_id AND is_read = false
            AND message_id IN (
                SELECT id FROM messages WHERE conversation_id = :conv_id
            )
        """), {"user_id": user_id, "conv_id": conversation_id})
        db.commit()

        return [{
            "id": str(r.id),
            "content": r.content,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "sender_id": str(r.sender_id) if r.sender_id else None,
            "sender": {
                "first_name": r.sender_first,
                "last_name": r.sender_last,
                "avatar_url": r.sender_avatar,
            },
            "is_read": r.is_read,
            "is_own": str(r.sender_id) == str(user_id),
        } for r in reversed(rows)]
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error getting messages: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/conversations/{conversation_id}/messages/", status_code=status.HTTP_201_CREATED)
def send_message(
    request: Request,
    conversation_id: str,
    body: MessageCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        """Send a message in a conversation."""
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        # Verify participant
        part = db.execute(text("""
            SELECT id FROM conversation_participants
            WHERE conversation_id = :conv_id AND user_id = :user_id
        """), {"conv_id": conversation_id, "user_id": user_id}).fetchone()
        if not part:
            raise HTTPException(status_code=403, detail="Accès refusé")

        idem_key = request.headers.get("x-idempotency-key")
        endpoint = f"/communication/conversations/{conversation_id}/messages/"
        request_body = body.model_dump(mode="json")
        if idem_key:
            cached = get_idempotent_response_or_lock(
                db, tenant_id=tenant_id, user_id=user_id, key=idem_key,
                method="POST", endpoint=endpoint, request_body=request_body,
            )
            if cached is not None:
                return cached[0]

        msg_id = db.execute(text("""
            INSERT INTO messages (conversation_id, sender_id, content, tenant_id, created_at)
            VALUES (:conv_id, :sender_id, :content, :tenant_id, NOW())
            RETURNING id
        """), {"conv_id": conversation_id, "sender_id": user_id,
               "content": body.content, "tenant_id": tenant_id}).scalar()

        # Set read status for all participants
        db.execute(text("""
            INSERT INTO user_message_status (message_id, user_id, is_read)
            SELECT :msg_id, cp.user_id, (cp.user_id = :sender_id)
            FROM conversation_participants cp
            WHERE cp.conversation_id = :conv_id
            ON CONFLICT DO NOTHING
        """), {"msg_id": str(msg_id), "sender_id": user_id, "conv_id": conversation_id})

        db.commit()
        response = {"id": str(msg_id), "created_at": datetime.datetime.now().isoformat()}
        if idem_key:
            store_idempotent_response(
                db, tenant_id=tenant_id, user_id=user_id, key=idem_key,
                method="POST", endpoint=endpoint, request_body=request_body,
                response_body=response, status_code=201,
            )
        return response
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error sending message: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# Roles allowed to see/reply to parents' WhatsApp conversations on behalf
# of the school — a plain STUDENT/PARENT/ALUMNI account never sees this
# list even if it happens to be a thread's own parent (this is the
# school-side inbox; the parent's own view of the conversation is
# WhatsApp itself, not this admin screen).
_WHATSAPP_REPLY_ROLES = {
    "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD", "TEACHER", "SECRETARY",
}


def _utc_iso(dt) -> Optional[str]:
    """message_threads/message_items store UTC timestamps in a Postgres
    TIMESTAMP WITHOUT TIME ZONE column — SQLAlchemy round-trips them as
    naive datetimes, so a plain .isoformat() produces a string with no 'Z'
    or offset. A browser's `new Date(...)` then parses that as LOCAL time
    instead of UTC, shifting every relative timestamp in the UI by the
    viewer's UTC offset. These values are always UTC by construction
    (created_at/updated_at default to datetime.now(timezone.utc)), so it's
    safe to always append 'Z' here rather than trust tzinfo being present.
    """
    if dt is None:
        return None
    return dt.isoformat() + ("Z" if dt.tzinfo is None else "")


@router.get("/whatsapp-threads/")
def list_whatsapp_threads(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """School-side inbox of WhatsApp conversations — one row per
    message_threads, most recently active first, with the last message's
    preview so the list can render without a second round-trip per row."""
    from app.models import MessageItem, MessageThread, ParentStudent, Student, User

    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        roles = current_user.get("roles", [])
        if not (_WHATSAPP_REPLY_ROLES & set(roles)):
            raise HTTPException(status_code=403, detail="Accès refusé")

        query = db.query(MessageThread).filter(MessageThread.tenant_id == tenant_id)
        if is_student_scope_restricted(current_user):
            # Périmètre par cycle : fils dont l'élève est dans le périmètre (fil sans élève exclu).
            query = query.filter(student_scope_clause(
                MessageThread.student_id, scoped_class_ids(db, tenant_id, current_user), tenant_id=tenant_id))
        threads = query.order_by(MessageThread.updated_at.desc()).limit(200).all()

        result = []
        for thread in threads:
            last_item = (
                db.query(MessageItem)
                .filter(MessageItem.thread_id == thread.id)
                .order_by(MessageItem.created_at.desc())
                .first()
            )
            parent = db.query(User).filter(User.id == thread.parent_id).first() if thread.parent_id else None
            student = db.query(Student).filter(Student.id == thread.student_id).first() if thread.student_id else None
            result.append({
                "id": str(thread.id),
                "status": thread.status,
                "parent_name": f"{parent.first_name} {parent.last_name}".strip() if parent else None,
                # Unknown sender (no parent match): masked number only —
                # never the raw phone — so the inbox can still tell two
                # different strangers apart instead of showing "Numéro
                # inconnu" for every one of them.
                "external_sender_masked": thread.external_sender_masked if not parent else None,
                "student_name": f"{student.first_name} {student.last_name}".strip() if student else None,
                "last_message": last_item.body[:200] if last_item else None,
                "last_message_direction": last_item.direction if last_item else None,
                "last_message_at": _utc_iso(last_item.created_at) if last_item else None,
                "updated_at": _utc_iso(thread.updated_at),
            })
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error listing WhatsApp threads: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/whatsapp-threads/{thread_id}/messages/")
def list_whatsapp_thread_messages(
    request: Request,
    thread_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Full message history for one WhatsApp thread, oldest first."""
    from app.models import MessageItem, MessageThread

    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        roles = current_user.get("roles", [])
        if not (_WHATSAPP_REPLY_ROLES & set(roles)):
            raise HTTPException(status_code=403, detail="Accès refusé")

        thread = (
            db.query(MessageThread)
            .filter(MessageThread.id == thread_id, MessageThread.tenant_id == tenant_id)
            .first()
        )
        if not thread:
            raise HTTPException(status_code=404, detail="Conversation introuvable")
        _require_thread_in_scope(db, tenant_id, current_user, thread)

        items = (
            db.query(MessageItem)
            .filter(MessageItem.thread_id == thread_id)
            .order_by(MessageItem.created_at.asc())
            .all()
        )
        return [{
            "id": str(item.id),
            "direction": item.direction,
            "sender_type": item.sender_type,
            "body": item.body,
            "status": item.status,
            "created_at": _utc_iso(item.created_at),
        } for item in items]
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error listing WhatsApp thread messages: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.post("/conversations/{conversation_id}/reply-whatsapp/", status_code=status.HTTP_202_ACCEPTED)
async def reply_whatsapp(
    request: Request,
    conversation_id: str,
    body: WhatsAppReplyCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Reply to a parent's WhatsApp conversation as the school.
    `conversation_id` here is a message_threads.id (Phase 3) — a real
    WhatsApp back-and-forth with a parent, not the internal staff-to-staff
    `conversations` table used by the rest of this router. The actual send
    happens in an Arq job (send_whatsapp_reply_job), never inside this
    request — a slow/rate-limited Graph API call must not block the caller.
    """
    from app.models import MessageItem, MessageThread

    try:
        if not body.body or not body.body.strip():
            raise HTTPException(status_code=400, detail="Le message ne peut pas être vide")

        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        roles = current_user.get("roles", [])
        is_allowed_role = bool(_WHATSAPP_REPLY_ROLES & set(roles))

        thread = (
            db.query(MessageThread)
            .filter(MessageThread.id == conversation_id, MessageThread.tenant_id == tenant_id)
            .first()
        )
        if not thread:
            raise HTTPException(status_code=404, detail="Conversation introuvable")
        _require_thread_in_scope(db, tenant_id, current_user, thread)

        is_participant = str(thread.created_by) == str(current_user.get("id")) if thread.created_by else False
        if not is_allowed_role and not is_participant:
            raise HTTPException(status_code=403, detail="Accès refusé")

        idem_key = request.headers.get("x-idempotency-key")
        endpoint = f"/communication/conversations/{conversation_id}/reply-whatsapp/"
        request_body = body.model_dump(mode="json")
        if idem_key:
            cached = get_idempotent_response_or_lock(
                db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
                method="POST", endpoint=endpoint, request_body=request_body,
            )
            if cached is not None:
                return cached[0]

        item = MessageItem(
            tenant_id=tenant_id,
            thread_id=thread.id,
            sender_type="school",
            sender_user_id=current_user.get("id"),
            direction="OUTBOUND",
            channel="whatsapp",
            body=body.body.strip()[:4096],
            status="QUEUED",
        )
        db.add(item)
        db.flush()

        log_audit(
            db, user_id=current_user.get("id"), tenant_id=tenant_id,
            action="whatsapp_reply_queued", resource_type="message_item", resource_id=str(item.id),
            details={"thread_id": str(thread.id)},
        )
        db.commit()
        db.refresh(item)

        from app.core.jobs import enqueue_job

        job_id = await enqueue_job(
            "send_whatsapp_reply_job",
            tenant_id=tenant_id, message_item_id=str(item.id),
            _job_id=f"wa-reply:{item.id}",
        )
        if job_id is None:
            # Redis unreachable, or already enqueued — the reply stays
            # QUEUED either way; if Redis was the problem, the row is
            # still there for a support agent/retry job to pick up rather
            # than silently losing the reply.
            logger.warning("Could not enqueue send_whatsapp_reply_job for message_item %s", item.id)

        response = {"id": str(item.id), "thread_id": str(thread.id), "status": item.status}
        if idem_key:
            store_idempotent_response(
                db, tenant_id=tenant_id, user_id=current_user.get("id"), key=idem_key,
                method="POST", endpoint=endpoint, request_body=request_body,
                response_body=response, status_code=202,
            )
        return response
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error queuing WhatsApp reply: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


class ReactionCreate(BaseModel):
    emoji: str


def _require_message_participant(db: Session, *, tenant_id: str, user_id: str, message_id: str) -> None:
    """SECURITY (institutional-readiness audit, 2026-09): list/add reaction
    took an arbitrary message_id with no check that the caller is even a
    participant of the conversation it belongs to — any authenticated
    tenant user could see who reacted to, or react to, a message inside a
    private 1-on-1 conversation they have no part in. Same participant
    check already enforced by get_messages/send_message above."""
    row = db.execute(text("""
        SELECT 1 FROM messages m
        JOIN conversation_participants cp
            ON cp.conversation_id = m.conversation_id AND cp.user_id = :uid
        WHERE m.id = :mid AND m.tenant_id = :tid
    """), {"mid": message_id, "uid": user_id, "tid": tenant_id}).first()
    if not row:
        raise HTTPException(status_code=403, detail="Accès refusé")


@router.get("/messages/{message_id}/reactions/")
def list_message_reactions(
    request: Request,
    message_id: str,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    _require_message_participant(db, tenant_id=tenant_id, user_id=current_user.get("id"), message_id=message_id)
    rows = db.execute(text("""
        SELECT emoji, user_id FROM message_reactions
        WHERE message_id = :mid AND tenant_id = :tid
    """), {"mid": message_id, "tid": tenant_id}).fetchall()
    return [{"emoji": r.emoji, "user_id": str(r.user_id)} for r in rows]


@router.post("/messages/{message_id}/reactions/", status_code=status.HTTP_201_CREATED)
def add_message_reaction(
    request: Request,
    message_id: str,
    body: ReactionCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    _require_message_participant(db, tenant_id=tenant_id, user_id=user_id, message_id=message_id)
    try:
        db.execute(text("""
            INSERT INTO message_reactions (tenant_id, message_id, user_id, emoji)
            VALUES (:tid, :mid, :uid, :emoji)
        """), {"tid": tenant_id, "mid": message_id, "uid": user_id, "emoji": body.emoji})
        db.commit()
        return {"emoji": body.emoji, "user_id": user_id}
    except Exception as e:
        db.rollback()
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            raise HTTPException(status_code=409, detail="Reaction already exists")
        logger.error("Error adding reaction: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail="Failed to add reaction")


@router.delete("/messages/{message_id}/reactions/")
def remove_message_reaction(
    request: Request,
    message_id: str,
    emoji: str = Query(...),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    db.execute(text("""
        DELETE FROM message_reactions
        WHERE message_id = :mid AND user_id = :uid AND emoji = :emoji AND tenant_id = :tid
    """), {"mid": message_id, "uid": user_id, "emoji": emoji, "tid": tenant_id})
    db.commit()
    return {"status": "removed"}


@router.get("/messaging/unread-count/")
def get_unread_count(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        """Return total unread message count for the current user — used for polling."""
        user_id = current_user.get("id")
        count = db.execute(text("""
            SELECT COUNT(*) FROM user_message_status
            WHERE user_id = :user_id AND is_read = false
        """), {"user_id": user_id}).scalar() or 0
        return {"unread": int(count)}
    except Exception as e:
        db.rollback()
        logger.error("Error getting unread count: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/messaging/poll/")
def poll_new_messages(
    request: Request,
    since: str = Query(..., description="ISO timestamp: return messages after this"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    try:
        """Long-poll endpoint: returns new messages since timestamp — replaces Supabase Realtime."""
        user_id = current_user.get("id")
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        rows = db.execute(text("""
            SELECT m.id, m.content, m.created_at, m.sender_id, m.conversation_id,
                   u.first_name, u.last_name
            FROM messages m
            JOIN conversation_participants cp ON cp.conversation_id = m.conversation_id AND cp.user_id = :user_id
            LEFT JOIN users u ON u.id = m.sender_id
            WHERE m.created_at > :since AND m.tenant_id = :tenant_id AND m.sender_id != :user_id
            ORDER BY m.created_at ASC
            LIMIT 50
        """), {"user_id": user_id, "tenant_id": tenant_id, "since": since}).fetchall()

        return [{
            "id": str(r.id), "content": r.content,
            "created_at": r.created_at.isoformat(),
            "sender_id": str(r.sender_id),
            "conversation_id": str(r.conversation_id),
            "sender_name": f"{r.first_name or ''} {r.last_name or ''}".strip()
        } for r in rows]
    except HTTPException:
        # resolve_current_tenant_id() raises its own HTTPException (400/403)
        # when the tenant can't be resolved — the broad except below used to
        # catch that too and mask it as a generic 500, hiding the real
        # cause. Now that useRealtimeMessages() polls from all 6 portal
        # layouts (previously only Parent), this endpoint is hit far more
        # often across more identities, making any tenant-resolution edge
        # case in this specific call site much more visible than before.
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error polling messages: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

# --- Forums ---

@router.get("/forums/")
def list_forums(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return []
        return db.execute(text("""
            SELECT f.*, p.first_name, p.last_name
            FROM student_forums f
            LEFT JOIN users p ON p.id = f.created_by
            WHERE f.tenant_id = :tid
            ORDER BY f.created_at DESC, f.id DESC
            LIMIT :limit OFFSET :offset
        """), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).mappings().all()
    except Exception as e:
        db.rollback()
        logger.error("Error listing forums: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/forums/post-counts/")
def get_forum_post_counts(request: Request, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            return {}
        rows = db.execute(text("""
            SELECT forum_id, COUNT(*) as count
            FROM forum_posts
            WHERE tenant_id = :tid
            GROUP BY forum_id
        """), {"tid": tenant_id}).mappings().all()
        return {str(r["forum_id"]): r["count"] for r in rows}
    except Exception as e:
        db.rollback()
        logger.error("Error getting forum post counts: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

class ForumIn(BaseModel):
    """2026-11-11 (CRAWL-W) : le corps était un dict lu par body["title"] —
    sans titre, KeyError avalé en 500 générique."""
    title: str = Field(min_length=1, max_length=500)
    description: Optional[str] = None
    category: Optional[str] = Field(default=None, max_length=100)
    is_active: bool = True


@router.post("/forums/")
def create_forum(
    request: Request, body: ForumIn, db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): previously
    # get_current_user() only, same class of bug already fixed for
    # create_announcement() above — any authenticated user of any role
    # could create/retitle/delete a tenant's student forums. Real caller
    # is Forums.tsx, an admin-only page.
    current_user: dict = Depends(require_permission("communications:write")),
):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        user_id = current_user.get("id")
        if not tenant_id:
            raise HTTPException(status_code=403, detail="No tenant context")
        forum_id = db.execute(text("""
            INSERT INTO student_forums (tenant_id, title, description, category, is_active, created_by, created_at)
            VALUES (:tid, :title, :desc, :cat, :active, :uid, NOW())
            RETURNING id
        """), {
            "tid": tenant_id, "title": body.title, "desc": body.description,
            "cat": body.category, "active": body.is_active,
            "uid": user_id
        }).scalar()
        db.commit()
        return {"id": str(forum_id)}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error creating forum: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.patch("/forums/{forum_id}/")
def update_forum(request: Request, forum_id: UUID, body: ForumIn, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("communications:write"))):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            raise HTTPException(status_code=403, detail="No tenant context")
        result = db.execute(text("""
            UPDATE student_forums SET 
                title = :title, description = :desc, category = :cat, is_active = :active
            WHERE id = :fid AND tenant_id = :tid
        """), {
            "fid": str(forum_id), "tid": tenant_id,
            "title": body.title, "desc": body.description,
            "cat": body.category, "active": body.is_active,
        })
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Forum introuvable")
        db.commit()
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error updating forum: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.delete("/forums/{forum_id}/")
def delete_forum(request: Request, forum_id: UUID, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("communications:write"))):
    try:
        tenant_id = str(resolve_current_tenant_id(request, current_user, db))
        if not tenant_id:
            raise HTTPException(status_code=403, detail="No tenant context")
        db.execute(text("DELETE FROM student_forums WHERE id = :fid AND tenant_id = :tid"), {"fid": str(forum_id), "tid": tenant_id})
        db.commit()
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Error deleting forum: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


# ─── Multi-channel Notifications ────────────────────────────────────────────

class NotificationEmailPayload(BaseModel):
    type: str
    recipientEmail: Optional[str] = None
    recipientPhone: Optional[str] = None       # WhatsApp phone (E.164)
    recipientName: Optional[str] = None
    oneSignalUserId: Optional[str] = None      # OneSignal external user ID
    data: Optional[Dict[str, Any]] = None


@router.post("/send-notification-email/")
async def send_notification_email(
    request: Request,
    payload: NotificationEmailPayload,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    POST /communication/send-notification-email/
    Sends via WhatsApp (free), OneSignal push, SMS, and/or email depending on tenant config.
    Channels are tried in order: WhatsApp → Push → SMS → Email.

    Phase 6 (national audit): for absence_alert/grade_alert/bulletin_ready,
    the WhatsApp leg is queued on the same Arq pipeline payment reminders
    already use (send_absence_alert_whatsapp_job / send_grade_alert_
    whatsapp_job / send_bulletin_ready_whatsapp_job) instead of blocking
    this request on a live Graph API call — "whatsapp" in the response
    means *queued*, not *delivered*, for these three types (delivered/read
    status shows up later in notification_events via the webhook, same as
    payment reminders). invoice_reminder keeps its original fully-
    synchronous WhatsApp send here unchanged — this single-recipient path
    is separate from the already-async bulk /payments/send-reminders/
    endpoint and callers of it still expect an immediate real result.
    If the Arq enqueue itself fails (Redis unreachable), this falls back to
    the previous synchronous WhatsApp send so a parent notification is
    never silently dropped just because the queue is down.
    """
    from app.core.jobs import enqueue_job
    from app.services.notifications import build_service_from_db

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    sender_id = current_user.get("id")
    data = payload.data or {}

    channels_used: list[str] = []
    ASYNC_WHATSAPP_TYPES = {"absence_alert", "grade_alert", "bulletin_ready"}
    ASYNC_JOB_BY_TYPE = {
        "absence_alert": "send_absence_alert_whatsapp_job",
        "grade_alert": "send_grade_alert_whatsapp_job",
        "bulletin_ready": "send_bulletin_ready_whatsapp_job",
    }

    # ── Try real delivery ─────────────────────────────────────────────────────
    if tenant_id:
        svc = build_service_from_db(db, tenant_id)
        if svc:
            student_name = data.get("studentName", "")
            parent_name = payload.recipientName or data.get("parentName", "")
            student_id = data.get("studentId")
            parent_id_field = data.get("parentId")

            # Route absence/grade/bulletin's WhatsApp leg through Arq instead
            # of the synchronous _dispatch() call below — temporarily hide
            # svc.whatsapp so send_X() below only handles push/SMS/email.
            # Restored immediately after, before the enqueue attempt.
            original_whatsapp = svc.whatsapp
            use_async_whatsapp = bool(
                payload.type in ASYNC_WHATSAPP_TYPES and payload.recipientPhone and original_whatsapp
            )
            if use_async_whatsapp:
                svc.whatsapp = None

            if payload.type == "invoice_reminder":
                result = svc.send_payment_reminder(
                    to_phone=payload.recipientPhone,
                    to_email=payload.recipientEmail,
                    onesignal_user_id=payload.oneSignalUserId,
                    parent_name=parent_name,
                    student_name=student_name,
                    invoice_number=data.get("invoiceNumber", ""),
                    amount=data.get("amount", ""),
                    due_date=data.get("dueDate", ""),
                )
            elif payload.type == "absence_alert":
                result = svc.send_absence_alert(
                    to_phone=payload.recipientPhone,
                    to_email=payload.recipientEmail,
                    onesignal_user_id=payload.oneSignalUserId,
                    parent_name=parent_name,
                    student_name=student_name,
                    date=data.get("date", ""),
                    subject=data.get("subject", ""),
                )
            elif payload.type == "grade_alert":
                result = svc.send_grade_alert(
                    to_phone=payload.recipientPhone,
                    to_email=payload.recipientEmail,
                    onesignal_user_id=payload.oneSignalUserId,
                    parent_name=parent_name,
                    student_name=student_name,
                    subject=data.get("subject", ""),
                    grade=str(data.get("grade", "")),
                    max_grade=str(data.get("maxGrade", "20")),
                    assessment_name=data.get("assessmentName", ""),
                )
            elif payload.type == "bulletin_ready":
                result = svc.send_bulletin_ready(
                    to_phone=payload.recipientPhone,
                    to_email=payload.recipientEmail,
                    onesignal_user_id=payload.oneSignalUserId,
                    parent_name=parent_name,
                    student_name=student_name,
                    term=data.get("term", ""),
                    portal_url=data.get("portalUrl", ""),
                )
            else:
                # Generic: send via email only (used e.g. by the free-form
                # "Email" composer in the admin messaging page, one call per
                # recipient — data.subject/data.message carry the content).
                result_email = svc.email.send(
                    to=payload.recipientEmail or "",
                    subject=data.get("subject") or f"Notification — {payload.type}",
                    html=f"<p>{data.get('message', payload.type)}</p>",
                )
                from app.services.notifications import NotifResult
                result = NotifResult(email=result_email)

            # svc.whatsapp was hidden (not disabled) only for the duration of
            # the send_X() call above — restore it now so the fallback path
            # below (and any other future caller of svc) sees the real state.
            if use_async_whatsapp:
                svc.whatsapp = original_whatsapp

            if result.push:
                channels_used.append("push")
            if getattr(result, "sms", False):
                channels_used.append("sms")
            if result.email:
                channels_used.append("email")

            whatsapp_queued = False
            if use_async_whatsapp:
                job_id = await enqueue_job(
                    ASYNC_JOB_BY_TYPE[payload.type],
                    tenant_id=tenant_id,
                    to_phone=payload.recipientPhone,
                    parent_name=parent_name,
                    student_name=student_name,
                    student_id=student_id,
                    parent_id=parent_id_field,
                    **(
                        {"date": data.get("date", ""), "subject": data.get("subject", "")}
                        if payload.type == "absence_alert" else
                        {
                            "subject": data.get("subject", ""), "grade": str(data.get("grade", "")),
                            "max_grade": str(data.get("maxGrade", "20")),
                            "assessment_name": data.get("assessmentName", ""),
                        } if payload.type == "grade_alert" else
                        {"term": data.get("term", ""), "portal_url": data.get("portalUrl", "")}
                    ),
                    _job_id=f"wa:{payload.type}:{student_id or payload.recipientPhone}:{data.get('date') or data.get('assessmentName') or data.get('term') or ''}",
                )
                whatsapp_queued = job_id is not None
                if whatsapp_queued:
                    channels_used.append("whatsapp")
            elif result.whatsapp:
                channels_used.append("whatsapp")

            # ── Track the WhatsApp attempt in notification_events ──────────
            # For invoice_reminder (still fully synchronous here) and for
            # the async types' Redis-unreachable fallback (job never
            # enqueued — send synchronously instead so the parent isn't
            # silently skipped just because the queue is down). The async
            # jobs above already create their own tracked NotificationEvent
            # via whatsapp_service.send_whatsapp_template — recording one
            # here too would double it.
            need_sync_tracking = (
                payload.type == "invoice_reminder"
                or (use_async_whatsapp and not whatsapp_queued)
            )
            if need_sync_tracking and payload.recipientPhone:
                fallback_result = result
                if use_async_whatsapp and not whatsapp_queued:
                    # Controlled fallback: Arq enqueue failed (Redis down) —
                    # send synchronously right now rather than drop the
                    # notification entirely.
                    fallback_msg = {
                        "absence_alert": lambda: svc.send_absence_alert(
                            to_phone=payload.recipientPhone, to_email=None, onesignal_user_id=None,
                            parent_name=parent_name, student_name=student_name,
                            date=data.get("date", ""), subject=data.get("subject", ""),
                        ),
                        "grade_alert": lambda: svc.send_grade_alert(
                            to_phone=payload.recipientPhone, to_email=None, onesignal_user_id=None,
                            parent_name=parent_name, student_name=student_name,
                            subject=data.get("subject", ""), grade=str(data.get("grade", "")),
                            max_grade=str(data.get("maxGrade", "20")), assessment_name=data.get("assessmentName", ""),
                        ),
                        "bulletin_ready": lambda: svc.send_bulletin_ready(
                            to_phone=payload.recipientPhone, to_email=None, onesignal_user_id=None,
                            parent_name=parent_name, student_name=student_name,
                            term=data.get("term", ""), portal_url=data.get("portalUrl", ""),
                        ),
                    }[payload.type]
                    fallback_result = fallback_msg()
                    if fallback_result.whatsapp and "whatsapp" not in channels_used:
                        channels_used.append("whatsapp")

                from app.services.whatsapp_service import create_pending_event, mark_event_failed, mark_event_sent

                event_type_map = {
                    "invoice_reminder": "payment_reminder",
                    "absence_alert": "absence_alert",
                    "grade_alert": "grade_alert",
                    "bulletin_ready": "bulletin_ready",
                }
                notif_event = create_pending_event(
                    db, tenant_id=tenant_id, event_type=event_type_map[payload.type], channel="whatsapp",
                    recipient_phone=payload.recipientPhone, payload=data,
                    student_id=student_id, parent_id=parent_id_field,
                )
                if fallback_result.whatsapp:
                    mark_event_sent(db, notif_event, None)
                else:
                    mark_event_failed(
                        db, notif_event,
                        "; ".join(getattr(fallback_result, "errors", None) or []) or "Envoi WhatsApp échoué",
                    )

    # ── Log to notifications table (audit trail) ──────────────────────────────
    try:
        db.execute(text("""
            INSERT INTO notifications
            (id, tenant_id, user_id, title, message, type, is_read, created_at)
            VALUES (gen_random_uuid(), :tid, :uid, :title, :message, :ntype, FALSE, NOW())
        """), {
            "tid": tenant_id,
            "uid": sender_id,
            "title": f"Notification: {payload.type}",
            "message": (
                f"Destinataire: {payload.recipientEmail or payload.recipientPhone} | "
                f"Canaux: {', '.join(channels_used) or 'aucun'}"
            ),
            "ntype": "notification_sent",
        })
        db.commit()
    except Exception as log_err:
        logger.warning("Could not log notification: %s", log_err)
        db.rollback()

    logger.info(
        "Notification [%s] → %s | canaux: %s",
        payload.type,
        payload.recipientEmail or payload.recipientPhone,
        channels_used or "none",
    )

    return {
        "success": True,
        "channels": channels_used,
        "message": (
            f"Envoyé via {', '.join(channels_used)}"
            if channels_used
            else "Aucun canal de notification configuré (vérifiez les paramètres)"
        ),
        "type": payload.type,
    }


# ─── Lecture de la présence, « en train d'écrire », recherche (2026-11-04) ─────
# La messagerie appelait GET /communication/presence/…, …/participants/ et
# /communication/messages/search/ : routes inexistantes. Conséquences :
# chaque contact apparaissait toujours « hors ligne », l'indicateur « en train
# d'écrire » ne s'affichait jamais, la recherche répondait « aucun résultat ».
# La présence est déjà ÉCRITE par PUT /presence/ (table user_presence, RLS).
#
# Confidentialité (utilisateurs mineurs) : on ne lit la présence que des
# personnes avec qui l'on partage une conversation, et la recherche ne porte
# que sur SES conversations. Toujours filtré par l'établissement courant.

ONLINE_WINDOW_SECONDS = 120   # comme OnlineStatus.tsx : « vu il y a moins de 2 min »
TYPING_WINDOW_SECONDS = 8     # un indicateur « en train d'écrire » plus vieux est périmé


def _is_participant(db: Session, conversation_id: str, user_id: str, tenant_id: str) -> bool:
    return db.execute(text("""
        SELECT 1 FROM conversation_participants cp
          JOIN conversations c ON c.id = cp.conversation_id
         WHERE cp.conversation_id = CAST(:cid AS uuid) AND cp.user_id = CAST(:uid AS uuid)
           AND c.tenant_id = CAST(:tid AS uuid)
    """), {"cid": conversation_id, "uid": user_id, "tid": tenant_id}).first() is not None


@router.get("/presence/{user_id}/")
def get_user_presence(
    request: Request,
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Présence d'un contact — seulement si l'on partage une conversation avec lui."""
    me = str(current_user.get("id"))
    target = str(user_id)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if target != me:
        shared = db.execute(text("""
            SELECT 1
              FROM conversation_participants a
              JOIN conversation_participants b ON b.conversation_id = a.conversation_id
              JOIN conversations c ON c.id = a.conversation_id
             WHERE a.user_id = CAST(:me AS uuid) AND b.user_id = CAST(:target AS uuid)
               AND c.tenant_id = CAST(:tid AS uuid)
             LIMIT 1
        """), {"me": me, "target": target, "tid": tenant_id}).first()
        if not shared:
            # Même réponse qu'un utilisateur inexistant : pas d'énumération.
            raise HTTPException(status_code=404, detail="Contact introuvable")
    row = db.execute(text("""
        SELECT status, updated_at,
               (status = 'online' AND updated_at > NOW() - make_interval(secs => :win)) AS online
          FROM user_presence
         WHERE user_id = CAST(:target AS uuid) AND tenant_id = CAST(:tid AS uuid)
    """), {"target": target, "tid": tenant_id, "win": ONLINE_WINDOW_SECONDS}).mappings().first()
    if not row:
        return {"user_id": target, "is_online": False, "last_seen_at": None}
    return {
        "user_id": target,
        "is_online": bool(row["online"]),
        "last_seen_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


@router.get("/conversations/{conversation_id}/typing/")
def get_typing_participants(
    request: Request,
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Participants (autres que moi) en train d'écrire dans cette conversation."""
    me = str(current_user.get("id"))
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not _is_participant(db, str(conversation_id), me, tenant_id):
        raise HTTPException(status_code=404, detail="Conversation introuvable")
    rows = db.execute(text("""
        SELECT u.id, u.first_name
          FROM conversation_participants cp
          JOIN user_presence p ON p.user_id = cp.user_id AND p.tenant_id = CAST(:tid AS uuid)
          JOIN users u ON u.id = cp.user_id
         WHERE cp.conversation_id = CAST(:cid AS uuid)
           AND cp.user_id <> CAST(:me AS uuid)
           AND p.is_typing
           AND p.current_conversation_id = CAST(:cid AS uuid)
           AND p.updated_at > NOW() - make_interval(secs => :win)
         ORDER BY u.first_name
    """), {"cid": str(conversation_id), "me": me, "tid": tenant_id, "win": TYPING_WINDOW_SECONDS}).mappings().all()
    return [{"user_id": str(r["id"]), "first_name": r["first_name"]} for r in rows]


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/messages/search/")
def search_my_messages(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Recherche dans les messages des conversations dont je suis participant."""
    me = str(current_user.get("id"))
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text(r"""
        SELECT m.id, m.content, m.created_at, m.conversation_id, m.sender_id,
               u.first_name, u.last_name, c.title AS conversation_subject
          FROM messages m
          JOIN conversations c ON c.id = m.conversation_id AND c.tenant_id = CAST(:tid AS uuid)
          JOIN conversation_participants cp ON cp.conversation_id = m.conversation_id
                                           AND cp.user_id = CAST(:me AS uuid)
          LEFT JOIN users u ON u.id = m.sender_id
         WHERE m.content ILIKE :pattern ESCAPE '\'
         ORDER BY m.created_at DESC
         LIMIT :limit
    """), {"tid": tenant_id, "me": me, "pattern": f"%{_escape_like(q.strip())}%", "limit": limit}).mappings().all()
    return [{
        "id": str(r["id"]),
        "content": r["content"],
        "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        "conversation_id": str(r["conversation_id"]),
        "sender": {"id": str(r["sender_id"]) if r["sender_id"] else None,
                   "first_name": r["first_name"], "last_name": r["last_name"]},
        "conversation_subject": r["conversation_subject"],
    } for r in rows]
