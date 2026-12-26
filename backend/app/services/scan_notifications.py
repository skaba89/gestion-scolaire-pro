"""Notification des parents lors d'un passage à la borne (P15-L6b).

Désactivée par défaut (`notifyParentsOnScan`). Dans l'application uniquement : aucun SMS, WhatsApp,
e-mail ni push. Ajoutée dans la transaction du pointage : un rejeu ou un double scan, qui n'ajoute
pas de pointage, n'ajoute donc pas de notification.
"""
import logging
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.parent_student import ParentStudent
from app.models.user import User

logger = logging.getLogger(__name__)


def enabled(settings: Optional[dict]) -> bool:
    return (settings or {}).get("notifyParentsOnScan") is True


def local_time(moment: datetime, tz_name: Optional[str]) -> str:
    """Heure affichée aux parents, dans le fuseau de l'établissement."""
    aware = moment.replace(tzinfo=timezone.utc)
    try:
        return aware.astimezone(ZoneInfo(tz_name or "Africa/Conakry")).strftime("%d/%m à %H:%M")
    except (KeyError, ValueError, OSError):
        logger.warning("Fuseau horaire d'établissement inconnu : %r, heure donnée en UTC", tz_name)
        return aware.strftime("%d/%m à %H:%M UTC")


def notify_parents(db: Session, *, tenant, student, direction: str, moment: datetime, at_gate: bool,
                   late: int, course_name: Optional[str]) -> int:
    """Portail : chaque entrée et sortie. Salle de classe : seulement un retard, pour ne pas alerter à chaque cours."""
    if not enabled(tenant.settings) or not (at_gate or late):
        return 0
    name, when = f"{student.first_name} {student.last_name}", local_time(moment, tenant.timezone)
    if late:
        title, message = "Retard", f"{name} : {late} min de retard en {course_name or 'cours'}, le {when}."
    elif direction == "IN":
        title, message = "Entrée dans l'établissement", f"{name} : entrée le {when}."
    else:
        title, message = "Sortie de l'établissement", f"{name} : sortie le {when}."
    parents = db.query(ParentStudent.parent_id).join(User, User.id == ParentStudent.parent_id).filter(
        ParentStudent.tenant_id == tenant.id, ParentStudent.student_id == student.id,
        User.tenant_id == tenant.id, User.is_active.is_(True),
    ).distinct().all()
    for (parent_id,) in parents:
        db.add(Notification(user_id=parent_id, tenant_id=tenant.id, title=title, message=message, type="attendance"))
    return len(parents)
