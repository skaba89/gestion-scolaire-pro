"""Anonymisation d'un élève (RGPD), avec ou sans compte utilisateur.

Source unique des données effacées : ``_anonymize_user`` (élève avec compte) et
``POST /rgpd/students/{id}/anonymize/`` (élève sans compte) passent toutes deux ici.

Conservé sans modification : factures, paiements, notes, présences, inscriptions et
matricule (décision du 2026-12-27 : il relie la comptabilité et les diplômes aux
dossiers papier). Le résultat est donc une pseudonymisation, pas un effacement total.

L'opération est irréversible. Aucune fonction d'ici ne valide la transaction :
l'appelant supprime les fichiers (``delete_files``) puis valide.
"""
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import unquote, urlsplit
from uuid import UUID

from sqlalchemy import func, null, or_, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.admission import AdmissionApplication
from app.models.attendance import Attendance
from app.models.enrollment import Enrollment
from app.models.grade import Grade
from app.models.id_badge import IdBadge
from app.models.notification import Notification
from app.models.notification_event import NotificationEvent
from app.models.parent_student import ParentStudent
from app.models.payment import Invoice, InvoiceStatus, Payment
from app.models.student import Student, StudentStatus
from app.models.user import User
from app.services import id_badges

ANON_FIRST_NAME = "Élève"
ANON_LAST_NAME = "Anonymisé"
# Colonnes NOT NULL des candidatures : valeurs neutres, jamais une vraie adresse.
ANON_EMAIL = "anonymise@schoolflow.deleted"

DEPARTED_STATUSES = (StudentStatus.GRADUATED, StudentStatus.DROPPED_OUT)

_IMAGE_KEY = re.compile(r"^(?P<owner>[0-9a-fA-F-]{36})/[\w-]+\.(?:jpe?g|png|gif|webp|bmp)$", re.IGNORECASE)


@dataclass
class AnonymizationResult:
    # Fichiers à supprimer du stockage par l'appelant, avant de valider.
    file_keys: list[str] = field(default_factory=list)
    # Fichiers référencés mais non supprimables sans risque : à vérifier à la main.
    unresolved_files: int = 0


def is_anonymized(student: Student) -> bool:
    return student.first_name == ANON_FIRST_NAME and student.last_name == ANON_LAST_NAME


def outstanding_balance(db: Session, student: Student):
    """Reste dû sur les factures non annulées de l'élève."""
    due = func.sum(Invoice.total_amount - func.coalesce(Invoice.paid_amount, 0))
    return db.query(due).filter(
        Invoice.tenant_id == student.tenant_id,
        Invoice.student_id == student.id,
        or_(Invoice.status.is_(None), Invoice.status != InvoiceStatus.CANCELLED),
        Invoice.total_amount > func.coalesce(Invoice.paid_amount, 0),
    ).scalar() or 0


def blocking_reason(db: Session, student: Student) -> Optional[str]:
    """Motif de refus pour le parcours « élève sans compte », ou None."""
    if is_anonymized(student):
        return "Cet élève est déjà anonymisé."
    if student.user_id is not None:
        return "Cet élève a un compte : utilisez la recherche par e-mail de la page RGPD."
    if student.status not in DEPARTED_STATUSES:
        return "Seul un élève diplômé ou sorti de l'établissement peut être anonymisé."
    if outstanding_balance(db, student) > 0:
        return "Cet élève a un solde impayé : réglez ou annulez les factures avant l'anonymisation."
    return None


def reason_names_student(reason: str, student: Student) -> bool:
    """Le motif est journalisé : il ne doit pas réintroduire le nom effacé."""
    words = set(re.findall(r"\w+", reason.casefold()))
    names = re.findall(r"\w+", f"{student.first_name or ''} {student.last_name or ''}".casefold())
    return any(len(name) >= 3 and name in words for name in names)


# ─── Fichiers ────────────────────────────────────────────────────────────────

def _key_from_url(url: str) -> Optional[str]:
    """Clé de stockage d'une adresse produite par ``get_presigned_url``."""
    path = unquote(urlsplit(url).path)
    for marker in (f"/minio-proxy/{settings.MINIO_BUCKET}/", "/uploads/"):
        if marker in path:
            return path.split(marker, 1)[1]
    return None


def _safe_key(key: Optional[str]) -> bool:
    return bool(key) and not key.startswith("/") and ".." not in key.split("/")


def _photo_key(db: Session, student: Student) -> Optional[str]:
    """Clé de la photo si elle peut être supprimée sans risque.

    ``photo_url`` est saisi librement : sans ces contrôles, une adresse forgée ferait
    supprimer le fichier d'un autre établissement ou celui d'un autre élève.
    """
    key = _key_from_url(student.photo_url or "")
    match = _IMAGE_KEY.match(key) if _safe_key(key) else None
    if match is None:
        return None
    try:
        owner_id = UUID(match.group("owner"))
    except ValueError:
        return None
    owner = db.query(User.id).filter(User.id == owner_id, User.tenant_id == student.tenant_id).first()
    shared = db.query(Student.id).filter(
        Student.tenant_id == student.tenant_id,
        Student.id != student.id,
        Student.photo_url.contains(key, autoescape=True),
    ).first()
    return key if owner is not None and shared is None else None


def delete_files(keys: list[str]) -> None:
    """Supprime les fichiers. À appeler AVANT le commit : si le stockage échoue,
    l'exception annule tout et l'opération peut être relancée."""
    if not keys:
        return
    from app.core.storage import storage_client
    for key in keys:
        storage_client.delete_file(key)


# ─── Candidatures ────────────────────────────────────────────────────────────

def _applications(db: Session, student: Student) -> list[AdmissionApplication]:
    """Candidatures converties en cet élève, et réinscriptions encore en attente."""
    converted = db.query(AdmissionApplication).filter(
        AdmissionApplication.tenant_id == student.tenant_id,
        AdmissionApplication.converted_student_id == student.id,
    ).all()
    pending_ids = [
        row.id
        for row in db.query(AdmissionApplication.id, AdmissionApplication.documents).filter(
            AdmissionApplication.tenant_id == student.tenant_id,
            AdmissionApplication.converted_student_id.is_(None),
        )
        if isinstance(row.documents, dict) and str(row.documents.get("student_id")) == str(student.id)
    ]
    if not pending_ids:
        return converted
    return converted + db.query(AdmissionApplication).filter(
        AdmissionApplication.tenant_id == student.tenant_id,
        AdmissionApplication.id.in_(pending_ids),
    ).all()


def _anonymize_application(application: AdmissionApplication, result: AnonymizationResult) -> None:
    documents = application.documents
    if isinstance(documents, list):
        # La clé vient d'un formulaire public : seulement le dossier de cet établissement.
        prefix = f"admissions/{application.tenant_id}/"
        for document in documents:
            key = document.get("key") if isinstance(document, dict) else None
            if isinstance(key, str) and _safe_key(key) and key.startswith(prefix):
                result.file_keys.append(key)
            else:
                result.unresolved_files += 1
    # Le type (INSCRIPTION, REINSCRIPTION…) n'est pas une donnée personnelle et sert à l'affichage.
    kept_type = documents.get("type") if isinstance(documents, dict) else None
    application.documents = {"type": kept_type} if kept_type else null()

    application.student_first_name = ANON_FIRST_NAME
    application.student_last_name = ANON_LAST_NAME
    application.student_date_of_birth = None
    application.student_address = None
    application.student_previous_school = None
    application.parent_first_name = "Parent"
    application.parent_last_name = ANON_LAST_NAME
    application.parent_email = ANON_EMAIL
    application.parent_phone = ""
    application.parent_address = None
    application.parent_occupation = None
    application.notes = None


# ─── Anonymisation ───────────────────────────────────────────────────────────

def anonymize_student_record(db: Session, student: Student, *, actor_id: Optional[str] = None) -> AnonymizationResult:
    """Efface l'identité de l'élève et de ses parents, partout où elle est structurée."""
    result = AnonymizationResult()
    tenant_id = student.tenant_id

    if student.photo_url:
        key = _photo_key(db, student)
        if key:
            result.file_keys.append(key)
        else:
            result.unresolved_files += 1

    for application in _applications(db, student):
        _anonymize_application(application, result)

    id_badges.close_active(db, str(tenant_id), student.id, status="REVOKED",
                           reason="anonymisation", user_id=actor_id)
    for badge in db.query(IdBadge).filter(IdBadge.tenant_id == tenant_id, IdBadge.student_id == student.id):
        badge.card_uid = f"ANON-{str(badge.id).replace('-', '')}"
        badge.end_reason = "anonymisation"

    db.query(NotificationEvent).filter(
        NotificationEvent.tenant_id == tenant_id, NotificationEvent.student_id == student.id,
    ).update({
        NotificationEvent.recipient_phone: None,
        NotificationEvent.recipient_email: None,
        NotificationEvent.payload_json: null(),
        NotificationEvent.error_reason: None,
    }, synchronize_session=False)

    # Le compte du parent reste intact : seul le lien, qui permettrait de réidentifier l'enfant, est retiré.
    db.query(ParentStudent).filter(
        ParentStudent.tenant_id == tenant_id, ParentStudent.student_id == student.id,
    ).delete(synchronize_session=False)

    student.first_name = ANON_FIRST_NAME
    student.last_name = ANON_LAST_NAME
    if student.date_of_birth:
        # Colonne obligatoire : seule l'année est gardée.
        student.date_of_birth = student.date_of_birth.replace(month=1, day=1)
    for column in ("email", "phone", "address", "city", "photo_url", "card_uid",
                   "parent_name", "parent_phone", "parent_email"):
        setattr(student, column, None)
    db.flush()
    return result


# ─── Aperçu ──────────────────────────────────────────────────────────────────

# Tables sans modèle ORM : textes libres rattachés à l'élève, jamais modifiés automatiquement.
_FREE_TEXT_QUERIES = {
    "incidents": text(
        "SELECT COUNT(*) FROM incidents i WHERE i.tenant_id = CAST(:tenant_id AS UUID) AND ("
        "i.student_id = CAST(:student_id AS UUID) OR EXISTS (SELECT 1 FROM incident_parties p "
        "WHERE p.incident_id = i.id AND p.student_id = CAST(:student_id AS UUID)))"),
    "early_warnings": text(
        "SELECT COUNT(*) FROM early_warnings WHERE tenant_id = CAST(:tenant_id AS UUID) "
        "AND student_id = CAST(:student_id AS UUID)"),
    "appointments": text(
        "SELECT COUNT(*) FROM appointments WHERE tenant_id = CAST(:tenant_id AS UUID) "
        "AND student_id = CAST(:student_id AS UUID) AND COALESCE(notes, '') <> ''"),
    "message_threads": text(
        "SELECT COUNT(*) FROM message_threads WHERE tenant_id = CAST(:tenant_id AS UUID) "
        "AND student_id = CAST(:student_id AS UUID)"),
    "homework_submissions": text(
        "SELECT COUNT(*) FROM homework_submissions WHERE tenant_id = CAST(:tenant_id AS UUID) "
        "AND CAST(student_id AS TEXT) = :student_id"),
}


def preview(db: Session, student: Student) -> dict:
    """Ce qui sera effacé, conservé, et ce qui reste à vérifier à la main. Lecture seule."""
    tenant_id = student.tenant_id

    def count(model, *conditions) -> int:
        return db.query(func.count(model.id)).filter(
            model.tenant_id == tenant_id, model.student_id == student.id, *conditions).scalar() or 0

    manual_review = {
        "invoices": count(Invoice, or_(
            func.coalesce(Invoice.notes, "") != "", func.coalesce(Invoice.description, "") != "",
            func.coalesce(Invoice.pdf_url, "") != "")),
        "payments": count(Payment, or_(
            func.coalesce(Payment.notes, "") != "", func.coalesce(Payment.receipt_url, "") != "")),
        "notifications": 0,
    }
    if student.first_name and student.last_name and not is_anonymized(student):
        # Notifications de l'application : aucun lien vers l'élève, seulement son nom dans le texte.
        content = func.coalesce(Notification.title, "") + " " + func.coalesce(Notification.message, "")
        manual_review["notifications"] = db.query(func.count(Notification.id)).filter(
            Notification.tenant_id == tenant_id,
            content.icontains(student.first_name, autoescape=True),
            content.icontains(student.last_name, autoescape=True),
        ).scalar() or 0
    if not settings.is_sqlite:
        params = {"tenant_id": str(tenant_id), "student_id": str(student.id)}
        for name, query in _FREE_TEXT_QUERIES.items():
            manual_review[name] = db.execute(query, params).scalar() or 0

    reason = blocking_reason(db, student)
    return {
        "student": student_row(student),
        "can_anonymize": reason is None,
        "blocking_reason": reason,
        "erased": {
            "photo": bool(student.photo_url),
            "admission_applications": len(_applications(db, student)),
            "badges": count(IdBadge),
            "notification_events": count(NotificationEvent),
            "parent_links": count(ParentStudent),
        },
        "kept": {
            "invoices": count(Invoice),
            "payments": count(Payment),
            "grades": count(Grade),
            "attendance": count(Attendance),
            "enrollments": count(Enrollment),
        },
        "manual_review": manual_review,
    }


def student_row(student: Student) -> dict:
    return {
        "id": str(student.id),
        "registration_number": student.registration_number,
        "first_name": student.first_name,
        "last_name": student.last_name,
        "class_name": student.class_name,
        "status": getattr(student.status, "value", student.status),
    }


def search_accountless(db: Session, tenant_id, query: str, limit: int = 20) -> list[Student]:
    """Élèves sans compte, par nom ou matricule. Chaque mot saisi doit correspondre."""
    rows = db.query(Student).filter(Student.tenant_id == tenant_id, Student.user_id.is_(None))
    for word in query.split():
        rows = rows.filter(or_(
            Student.first_name.icontains(word, autoescape=True),
            Student.last_name.icontains(word, autoescape=True),
            Student.registration_number.icontains(word, autoescape=True),
        ))
    return rows.order_by(Student.last_name, Student.first_name, Student.id).limit(limit).all()
