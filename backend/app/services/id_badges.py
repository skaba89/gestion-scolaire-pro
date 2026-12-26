"""Cycle de vie des badges : élèves (P15-L3), personnel et visiteurs (P15-L5).

`students.card_uid` reste le code actif lu par les bornes ; chaque changement passe par ces
fonctions, qui tiennent l'historique dans `id_badges` (une ligne par carte émise).

Règles :
- au plus une carte ACTIVE par élève (index unique partiel) ;
- une carte remplacée, perdue ou révoquée garde sa ligne avec son motif, sa date et son auteur ;
- l'expiration suit la fin de l'année scolaire courante de l'établissement, si elle est connue.
"""
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.academic_year import AcademicYear
from app.models.id_badge import IdBadge

END_STATUSES = ("LOST", "REVOKED", "REPLACED", "EXPIRED")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def current_year(db: Session, tenant_id: str) -> Optional[AcademicYear]:
    return (
        db.query(AcademicYear)
        .filter(AcademicYear.tenant_id == tenant_id, AcademicYear.is_current.is_(True))
        .order_by(AcademicYear.end_date.desc())
        .first()
    )


def expiry_for(year: Optional[AcademicYear]) -> Optional[date]:
    """Fin de l'année scolaire en cours. Année déjà terminée mais pas encore remplacée : pas de date de fin,
    sinon la carte serait refusée dès son émission."""
    return year.end_date if year and year.end_date and year.end_date >= date.today() else None


def active_badge(db: Session, tenant_id: str, student_id) -> Optional[IdBadge]:
    return (
        db.query(IdBadge)
        .filter(IdBadge.tenant_id == tenant_id, IdBadge.student_id == str(student_id), IdBadge.status == "ACTIVE")
        .first()
    )


def close_active(db: Session, tenant_id: str, student_id, *, status: str, reason: Optional[str],
                 user_id: Optional[str]) -> Optional[IdBadge]:
    """Termine la carte ACTIVE de l'élève (si elle existe) avec le statut donné."""
    if status not in END_STATUSES:
        raise ValueError(f"statut de fin inconnu : {status}")
    badge = active_badge(db, tenant_id, student_id)
    if badge is None:
        return None
    return end_badge(db, badge, status=status, reason=reason, user_id=user_id)


def end_badge(db: Session, badge: IdBadge, *, status: str, reason: Optional[str], user_id: Optional[str]) -> IdBadge:
    """Clôt un badge, quel que soit son titulaire."""
    if status not in END_STATUSES:
        raise ValueError(f"statut de fin inconnu : {status}")
    badge.status = status
    badge.ended_at = _now()
    badge.end_reason = (reason or "").strip()[:200] or None
    badge.ended_by_user_id = user_id
    db.flush()   # libère l'index « un badge ACTIVE par titulaire » avant l'ouverture suivante
    return badge


def open_badge(db: Session, tenant_id: str, student, card_uid: str, *, user_id: Optional[str]) -> IdBadge:
    """Enregistre la nouvelle carte ACTIVE de l'élève (le code est déjà posé sur students.card_uid)."""
    year = current_year(db, tenant_id)
    badge = IdBadge(
        tenant_id=tenant_id, holder_type="STUDENT", student_id=str(student.id), card_uid=card_uid,
        status="ACTIVE", academic_year_id=str(year.id) if year else None, issued_at=_now(),
        expires_on=expiry_for(year), issued_by_user_id=user_id,
    )
    db.add(badge)
    return badge


def ensure_history_for_current_card(db: Session, tenant_id: str, student, *, user_id: Optional[str]) -> None:
    """Carte posée hors de ces fonctions (reprise, ancien code) : crée sa ligne si elle manque."""
    if student.card_uid and active_badge(db, tenant_id, student.id) is None:
        exists = db.query(IdBadge.id).filter(IdBadge.card_uid == student.card_uid).first()
        if exists is None:
            open_badge(db, tenant_id, student, student.card_uid, user_id=user_id)
            db.flush()   # la session n'a pas d'autoflush : rendre la ligne visible à close_active


def is_expired(badge: Optional[IdBadge], today: Optional[date] = None) -> bool:
    return bool(badge and badge.expires_on and badge.expires_on < (today or date.today()))


def badge_row(badge: IdBadge) -> dict:
    return {
        "id": str(badge.id),
        "student_id": str(badge.student_id) if badge.student_id else None,
        "card_uid": badge.card_uid,
        "status": badge.status,
        "academic_year_id": str(badge.academic_year_id) if badge.academic_year_id else None,
        "issued_at": badge.issued_at.isoformat() if badge.issued_at else None,
        "expires_on": badge.expires_on.isoformat() if badge.expires_on else None,
        "ended_at": badge.ended_at.isoformat() if badge.ended_at else None,
        "end_reason": badge.end_reason,
    }
