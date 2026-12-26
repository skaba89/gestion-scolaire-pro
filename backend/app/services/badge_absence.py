"""Absence automatique par badge (P16) : l'élève inscrit qui n'a pas badgé à un cours est marqué absent.

Désactivée par défaut (`autoAbsenceFromBadge`). En cas de doute, rien n'est inscrit : une fausse absence
est plus grave qu'une absence à saisir à la main.
- Seuls les cours dont la salle a reçu au moins un badge d'un élève de la classe comptent (cours annulé,
  borne en panne ou sans réseau : personne n'est marqué).
- Une présence déjà saisie n'est jamais modifiée, et une saisie ultérieure remplace l'absence automatique.
- Un élève déjà entré dans la salle ce jour-là et non ressorti n'est pas marqué (deux cours qui se suivent).
"""
import logging
from datetime import datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.database import platform_db_session, reset_tenant_context, switch_tenant_context
from app.models.attendance import Attendance
from app.models.audit_log import AuditLog
from app.models.enrollment import Enrollment
from app.models.id_badge import IdBadge
from app.models.kiosk_device import KioskDevice
from app.models.schedule import ScheduleSlot
from app.models.school_event import SchoolEvent
from app.models.student import Student, StudentStatus
from app.models.student_check_in import StudentCheckIn
from app.models.tenant import Tenant
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)

AUTO_ABSENCE_REASON = "Absence automatique : aucun badge pendant le cours"
SYSTEM_ACTOR = "system:badge-absence"
GRACE_AFTER_END = timedelta(minutes=30)
# Rattrape un arrêt du traitement, sans remonter loin quand l'option vient d'être activée.
LOOKBACK = timedelta(hours=6)
# Même tolérance que la borne : un badge juste avant l'heure vaut pour le cours qui commence.
EARLY_BADGE = timedelta(minutes=15)


def enabled(settings: Optional[dict]) -> bool:
    return (settings or {}).get("autoAbsenceFromBadge") is True


def automatic_absence_filter(tenant_id, student_id, day, subject_id) -> list:
    return [Attendance.tenant_id == tenant_id, Attendance.student_id == student_id, Attendance.date == day,
            Attendance.subject_id == subject_id if subject_id else Attendance.subject_id.is_(None),
            Attendance.status == "ABSENT", Attendance.reason == AUTO_ABSENCE_REASON]


def drop_automatic_absence(db: Session, *, tenant_id, student_id, day, subject_id,
                           scanned_at: Optional[datetime] = None) -> bool:
    """Retire l'absence automatique devant une saisie humaine ou un badge arrivé en différé (sans commit).

    `scanned_at` : seul un badge fait AVANT l'inscription de l'absence la contredit. Un badge postérieur
    concerne un autre cours de la même matière et ne l'efface pas."""
    query = db.query(Attendance).filter(*automatic_absence_filter(tenant_id, student_id, day, subject_id))
    if scanned_at is not None:
        query = query.filter(Attendance.created_at > scanned_at)
    return bool(query.delete(synchronize_session=False))


def _is_holiday(db: Session, tenant_id, day) -> bool:
    start, end = datetime.combine(day, time.min), datetime.combine(day, time.max)
    return db.query(SchoolEvent.id).filter(
        SchoolEvent.tenant_id == tenant_id, func.lower(SchoolEvent.event_type) == "holiday",
        SchoolEvent.start_date <= end, func.coalesce(SchoolEvent.end_date, SchoolEvent.start_date) >= start,
    ).first() is not None


def _already_marked(db: Session, tenant_id, slot: ScheduleSlot, day) -> bool:
    """Un cours n'est traité qu'une fois : une absence retirée par l'administration ne revient pas."""
    return db.query(AuditLog.id).filter(
        AuditLog.tenant_id == tenant_id, AuditLog.action == "AUTO_ABSENCE", AuditLog.resource_id == str(slot.id),
        AuditLog.created_at >= datetime.combine(day, slot.end_time)).first() is not None


def _mark_slot(db: Session, tenant_id, slot: ScheduleSlot, day) -> int:
    starts, ends = datetime.combine(day, slot.start_time), datetime.combine(day, slot.end_time)
    enrolled = {row[0] for row in db.query(Enrollment.student_id).join(
        Student, Student.id == Enrollment.student_id).filter(
        Enrollment.tenant_id == tenant_id, Enrollment.class_id == slot.class_id, Enrollment.status == "ACTIVE",
        or_(Enrollment.enrollment_date.is_(None), Enrollment.enrollment_date <= day),
        Student.tenant_id == tenant_id, Student.status == StudentStatus.ACTIVE)}
    if not enrolled or _already_marked(db, tenant_id, slot, day):
        return 0
    scans = db.query(StudentCheckIn.student_id, StudentCheckIn.direction, StudentCheckIn.checked_at).join(
        KioskDevice, KioskDevice.id == StudentCheckIn.kiosk_device_id).filter(
        StudentCheckIn.tenant_id == tenant_id, KioskDevice.tenant_id == tenant_id,
        KioskDevice.room_id == slot.room_id, StudentCheckIn.student_id.in_(enrolled),
        StudentCheckIn.checked_at >= datetime.combine(day, time.min), StudentCheckIn.checked_at <= ends,
    ).order_by(StudentCheckIn.checked_at).all()
    # Venu pendant le cours, ou encore dans la salle quand il commence.
    came = {s for s, direction, at in scans if direction == "IN" and at >= starts - EARLY_BADGE}
    if not came:
        return 0
    last_before = {s: direction for s, direction, at in scans if at < starts}
    came |= {s for s, direction in last_before.items() if direction == "IN"}

    # Carte utilisable à l'heure du cours : on ne reproche pas l'absence de badge à qui ne peut pas badger.
    holders = {row[0] for row in db.query(IdBadge.student_id).filter(
        IdBadge.tenant_id == tenant_id, IdBadge.student_id.in_(enrolled), IdBadge.status == "ACTIVE",
        or_(IdBadge.issued_at.is_(None), IdBadge.issued_at <= starts),
        or_(IdBadge.expires_on.is_(None), IdBadge.expires_on >= day))}
    recorded = {row[0] for row in db.query(Attendance.student_id).filter(
        Attendance.tenant_id == tenant_id, Attendance.date == day, Attendance.subject_id == slot.subject_id,
        Attendance.student_id.in_(enrolled))}
    absent = holders - came - recorded
    for student_id in absent:
        db.add(Attendance(tenant_id=tenant_id, student_id=student_id, date=day, status="ABSENT",
                          reason=AUTO_ABSENCE_REASON, subject_id=slot.subject_id, classroom_id=slot.class_id))
    if absent:
        log_audit(db, user_id=SYSTEM_ACTOR, tenant_id=str(tenant_id), action="AUTO_ABSENCE",
                  resource_type="ATTENDANCE", resource_id=str(slot.id),
                  details={"date": day.isoformat(), "class_id": str(slot.class_id),
                           "subject_id": str(slot.subject_id), "count": len(absent)})
    return len(absent)


def mark_absences_for_tenant(db: Session, tenant_id, now: datetime) -> int:
    """Cours terminés depuis 30 min à 6 h. Heures en UTC, comme la borne et l'emploi du temps."""
    newest, oldest = now - GRACE_AFTER_END, now - LOOKBACK
    marked = 0
    for day in sorted({oldest.date(), newest.date()}):
        slots = [s for s in db.query(ScheduleSlot).filter(
            ScheduleSlot.tenant_id == tenant_id, ScheduleSlot.room_id.isnot(None),
            ScheduleSlot.day_of_week == day.isoweekday()).order_by(ScheduleSlot.start_time, ScheduleSlot.id)
            if oldest <= datetime.combine(day, s.end_time) <= newest]
        if not slots or _is_holiday(db, tenant_id, day):
            continue
        for slot in slots:
            marked += _mark_slot(db, tenant_id, slot, day)
            db.flush()   # pas d'autoflush : le cours suivant de la même matière doit voir ces lignes
    return marked


def mark_absences(now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    schools = marked = failed = 0
    with platform_db_session() as db:
        targets = [tid for tid, settings in db.query(Tenant.id, Tenant.settings).filter(Tenant.is_active.is_(True))
                   if enabled(settings)]
        for tenant_id in targets:
            switch_tenant_context(db, str(tenant_id))
            try:
                marked += mark_absences_for_tenant(db, tenant_id, now)
                db.commit()
                schools += 1
            except Exception:
                # Un établissement en erreur ne prive pas les autres ; il est repris au passage suivant.
                db.rollback()
                failed += 1
                logger.exception("Absence automatique : échec pour l'établissement %s", tenant_id)
        reset_tenant_context(db)
    return {"schools": schools, "marked": marked, "failed": failed}
