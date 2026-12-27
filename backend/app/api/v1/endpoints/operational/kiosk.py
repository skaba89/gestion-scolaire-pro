"""QR kiosk mode — unattended check-in/check-out stations.

Two audiences on this router:
  - Device management (POST/GET/DELETE /kiosk/devices/): normal JWT auth,
    require_permission("settings:write") (TENANT_ADMIN/DIRECTOR) — issuing a device credential is an
    admin-level action, not something every school_life:write role
    (e.g. TEACHER) should be able to do.
  - The scan endpoint (POST /kiosk/scan/): no JWT. The device itself
    authenticates via the X-Kiosk-Token header (see TenantMiddleware
    public_paths exemption). This is intentional: a kiosk is a shared,
    unattended tablet — requiring a staff JWT on it would mean either
    leaving a staff session logged in on a public device, or nobody being
    able to use it. A scoped, revocable device token is the standard
    pattern for this (same idea as a POS terminal credential).
"""
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status, Request
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from uuid import UUID

from app.core.database import get_db
from app.core.security import require_permission
from app.core.tenant_resolution import enter_tenant_context_or_404, resolve_current_tenant_id
from app.models import KioskDevice, Room, Student, StudentCheckIn, Tenant
from app.schemas.kiosk import KioskDeviceCreate, KioskDeviceCreated, KioskDeviceInDB, KioskScanRequest
from app.services import badge_absence
from app.services import scan_notifications, scan_rules
from app.utils.audit import log_audit

# A student may badge in up to this many minutes before a course's
# scheduled start_time — otherwise a student arriving a few minutes early
# would find no matching slot yet and get a plain, course-less check-in.
BADGE_IN_GRACE_MINUTES = 15

router = APIRouter()
logger = logging.getLogger(__name__)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ─── Device management (JWT-authenticated) ───────────────────────────────────

@router.post("/devices/", response_model=KioskDeviceCreated, status_code=status.HTTP_201_CREATED)
def create_kiosk_device(
    request: Request,
    device_in: KioskDeviceCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID missing")

    if device_in.room_id:
        room = db.query(Room).filter(Room.id == device_in.room_id, Room.tenant_id == tenant_id).first()
        if not room:
            raise HTTPException(status_code=404, detail="Salle introuvable dans cet établissement")

    token = secrets.token_urlsafe(32)
    db_obj = KioskDevice(
        tenant_id=tenant_id,
        label=device_in.label,
        token_hash=_hash_token(token),
        is_active=True,
        created_by_user_id=current_user.get("id"),
        room_id=device_in.room_id,
    )
    db.add(db_obj)

    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="KIOSK_DEVICE_CREATED", resource_type="kiosk_device",
        details={"label": device_in.label, "room_id": device_in.room_id},
    )

    db.commit()
    db.refresh(db_obj)

    return KioskDeviceCreated(
        id=db_obj.id, label=db_obj.label, is_active=db_obj.is_active, room_id=db_obj.room_id,
        last_used_at=db_obj.last_used_at, created_at=db_obj.created_at,
        token=token,
    )


@router.get("/devices/", response_model=list[KioskDeviceInDB])
def list_kiosk_devices(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    return db.query(KioskDevice).filter(
        KioskDevice.tenant_id == tenant_id
    ).order_by(KioskDevice.created_at.desc()).all()


@router.delete("/devices/{device_id}/", status_code=status.HTTP_204_NO_CONTENT)
def revoke_kiosk_device(
    request: Request,
    device_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("settings:write")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    device = db.query(KioskDevice).filter(
        KioskDevice.id == device_id, KioskDevice.tenant_id == tenant_id
    ).first()
    if not device:
        raise HTTPException(status_code=404, detail="Appareil introuvable")

    device.is_active = False
    log_audit(
        db, user_id=current_user.get("id"), tenant_id=tenant_id,
        action="KIOSK_DEVICE_REVOKED", resource_type="kiosk_device",
        resource_id=str(device_id), details={"label": device.label},
    )
    db.commit()
    return None


# ─── Scan (device-token authenticated, no JWT) ────────────────────────────────

def _find_current_slot_for_room(db: Session, *, tenant_id, room_id, now: datetime) -> Optional[dict]:
    """Classroom badge-in feature (institutional-readiness audit, 2026-09):
    the course, if any, currently in session in this room — day_of_week
    follows the same 1=Lundi..7=Dimanche (ISO weekday) convention the
    frontend's schedule pages use (see e.g. src/pages/admin/Schedule.tsx),
    matching how schedule.py's own create/update endpoints store it.
    A badge scan is accepted from BADGE_IN_GRACE_MINUTES before start_time
    through end_time, so a student arriving a little early still gets
    matched to the class they're walking into. The grace window is
    resolved in Python (as a plain time-of-day bound) rather than via SQL
    interval arithmetic, to avoid a cast/concatenation footgun on the
    integer bind param."""
    now_plus_grace = (now + timedelta(minutes=BADGE_IN_GRACE_MINUTES)).time()
    return db.execute(text("""
        SELECT s.id, s.class_id, s.subject_id, s.teacher_id, s.start_time
        FROM schedule s
        WHERE s.tenant_id = :tenant_id AND s.room_id = :room_id
          AND s.day_of_week = :day_of_week
          AND s.start_time <= :now_plus_grace ::time
          AND s.end_time >= :now_time ::time
        -- Entre deux cours qui se suivent, le badge vaut pour celui qui commence.
        ORDER BY s.start_time DESC
        LIMIT 1
    """), {
        "tenant_id": tenant_id, "room_id": room_id, "day_of_week": now.isoweekday(),
        "now_plus_grace": now_plus_grace.strftime("%H:%M:%S"), "now_time": now.strftime("%H:%M:%S"),
    }).mappings().first()


def _auto_mark_attendance(db: Session, *, tenant_id, student_id, slot: dict, today, late: int = 0,
                          scanned_at: Optional[datetime] = None) -> bool:
    """Marks the student PRESENT (or LATE, when `late` minutes > 0) for the
    course currently in session in the badged room, unless already enrolled elsewhere or already recorded
    for today (never overwrites a teacher's own manual entry — same
    duplicate-guard rule as academic/attendance.py::create_attendance).
    Returns whether a new attendance row was actually created."""
    enrolled = db.execute(text("""
        SELECT 1 FROM enrollments
        WHERE tenant_id = :tenant_id AND student_id = :student_id AND class_id = :class_id
          AND status = 'ACTIVE'
    """), {"tenant_id": tenant_id, "student_id": student_id, "class_id": slot["class_id"]}).first()
    if not enrolled:
        return False
    if scanned_at is not None:   # badge arrivé en différé : il contredit l'absence automatique du même cours
        badge_absence.drop_automatic_absence(db, tenant_id=tenant_id, student_id=student_id, day=today,
                                             subject_id=slot["subject_id"], scanned_at=scanned_at)

    existing = db.execute(text("""
        SELECT id FROM attendance
        WHERE tenant_id = :tenant_id AND student_id = :student_id AND date = :date
          AND subject_id IS NOT DISTINCT FROM :subject_id
    """), {
        "tenant_id": tenant_id, "student_id": student_id, "date": today, "subject_id": slot["subject_id"],
    }).first()
    if existing:
        return False

    db.execute(text("""
        INSERT INTO attendance (id, tenant_id, student_id, date, status, reason, subject_id, classroom_id, created_at, updated_at)
        VALUES (gen_random_uuid(), :tenant_id, :student_id, :date, :status, :reason, :subject_id, :classroom_id, NOW(), NOW())
    """), {
        "tenant_id": tenant_id, "student_id": student_id, "date": today,
        "status": "LATE" if late else "PRESENT",
        "reason": "Badge automatique (capteur salle)" + (f", {late} min après le début du cours" if late else ""),
        "subject_id": slot["subject_id"], "classroom_id": slot["class_id"],
    })
    return True


def _find_active_check_in_session(db: Session, *, tenant_id, slot: dict, today) -> Optional[UUID]:
    """Return the live teacher session matching the course at this room.

    A room kiosk and the teacher portal write the same StudentCheckIn stream.
    Linking the kiosk record to the active session lets the teacher's existing
    session-scoped reader see the scan without exposing another class.
    """
    return db.execute(text("""
        SELECT id
        FROM check_in_sessions
        WHERE tenant_id = :tenant_id
          AND classroom_id = :class_id
          AND subject_id IS NOT DISTINCT FROM :subject_id
          AND session_date = :session_date
          AND UPPER(status) = 'ACTIVE'
          AND (
              CAST(:teacher_id AS uuid) IS NULL
              OR teacher_id = CAST(:teacher_id AS uuid)
          )
        ORDER BY created_at DESC, id DESC
        LIMIT 1
    """), {
        "tenant_id": tenant_id,
        "class_id": slot["class_id"],
        "subject_id": slot["subject_id"],
        "session_date": today,
        "teacher_id": slot["teacher_id"],
    }).scalar()


def _find_overdue_library_loans(db: Session, *, tenant_id, student: Student) -> list:
    """The same card badges into class and identifies the student at the
    library circulation desk (institutional-readiness audit, 2026-09) —
    surface any overdue, unreturned loan on every scan so staff can act on
    it without a separate lookup. library_borrow_records.borrowed_by
    references a User, not a Student (see crud/library.py::borrow_resource)
    — a student with no linked portal account simply has no borrow
    history to check, which is the correct (empty) result, not an error."""
    if not student.user_id:
        return []
    rows = db.execute(text("""
        SELECT r.title
        FROM library_borrow_records b
        JOIN library_resources r ON r.id = b.resource_id
        WHERE b.tenant_id = :tenant_id AND b.borrowed_by = :user_id
          AND b.status = 'BORROWED' AND b.due_date IS NOT NULL AND b.due_date < :today
        ORDER BY b.due_date ASC
        LIMIT 10
    """), {"tenant_id": tenant_id, "user_id": str(student.user_id), "today": datetime.now(timezone.utc).date()}).all()
    return [r[0] for r in rows]


def _replayed_scan_response(*, check_in: StudentCheckIn, student: Student) -> dict:
    """Stable response for a kiosk event already committed earlier.

    Course and library notices are deliberately not recomputed on a retry:
    replaying a network request must not repeat a transient notice or create
    another side effect. The movement identity and original server time are
    the authoritative acknowledgement required by the offline tablet.
    """
    return {
        "status": "ok",
        "student_first_name": student.first_name,
        "student_last_name": student.last_name,
        "direction": check_in.direction,
        "checked_at": check_in.checked_at,
        "session_id": check_in.session_id,
        "attendance_marked": False,
        "attendance_status": None,
        "late_minutes": 0,
        "student_photo_url": None,
        "duplicate": False,
        "course_name": None,
        "library_overdue": False,
        "library_overdue_titles": [],
        "replayed": True,
    }


@router.post("/scan/")
def kiosk_scan(
    body: KioskScanRequest,
    db: Session = Depends(get_db),
    x_kiosk_token: str = Header(None, alias="X-Kiosk-Token"),
    x_idempotency_key: str = Header(None, alias="X-Idempotency-Key"),
):
    if not x_kiosk_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token d'appareil manquant")

    token_hash = _hash_token(x_kiosk_token)
    # Constant-time comparison happens at the DB layer via exact hash match
    # (the hash itself is the lookup key, not compared value-by-value in
    # Python — there is no timing side-channel to mitigate here since a
    # wrong guess simply misses the unique index).
    device = db.query(KioskDevice).filter(KioskDevice.token_hash == token_hash).first()
    if not device or not device.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Appareil inconnu ou désactivé")
    # Primitive identifiers survive a transaction rollback in the rare
    # concurrent-retry path; ORM instances may be expired by that rollback.
    device_id = device.id
    device_tenant_id = device.tenant_id

    tenant = db.query(Tenant).filter(Tenant.id == device.tenant_id).first()
    if not tenant or not tenant.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Établissement inactif")
    # The device token is the authentication: from here on, act strictly as
    # the device's own tenant (middleware-exempt route — no RLS context yet,
    # under which strict RLS would hide every student).
    enter_tenant_context_or_404(db, device.tenant_id)
    from app.services.education_modules import require_enabled_module
    require_enabled_module(db, tenant, "attendance")

    direction = body.direction.upper() if body.direction else "IN"
    if direction not in ("IN", "OUT"):
        direction = "IN"

    client_event_id = None
    if x_idempotency_key:
        try:
            client_event_id = UUID(x_idempotency_key)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="X-Idempotency-Key doit être un UUID",
            )

    # qr_payload doubles as the card body for an NFC/RFID reader (the
    # reader sends the card's UID here instead of a decoded QR string) —
    # same field, matched against one more column.
    #
    # Only the card credential is accepted (P15-C). The student's UUID and
    # registration number are permanent and the latter is guessable: if the
    # kiosk accepted them, revoking or reissuing a lost card would not stop
    # it from opening a check-in. Staff who need a manual lookup by
    # registration number use the authenticated school-life screens.
    qr_payload = body.qr_payload.strip()
    student = db.query(Student).filter(
        Student.tenant_id == device.tenant_id, Student.card_uid == qr_payload,
    ).first()

    device.last_used_at = datetime.now(timezone.utc).replace(tzinfo=None)

    if not student:
        # Refused scans are recorded (device, reason) so a lost/revoked card
        # being tried at a gate is visible; the payload itself is not stored.
        log_audit(
            # No user behind a kiosk: the actor is the device (same convention
            # as user_id="public" for public admissions).
            db, user_id=f"kiosk:{device.id}", tenant_id=str(device.tenant_id),
            action="KIOSK_SCAN_REFUSED", resource_type="kiosk_device",
            resource_id=str(device.id), details={"reason": "unknown_or_revoked_card"},
            severity="WARNING",
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Élève introuvable")
    # Carte expirée (fin de l'année scolaire de son émission, P15-L3) : refusée et journalisée.
    from app.services import id_badges as badges
    # Heure réelle du scan : celle du serveur, moins l'attente hors connexion sur la tablette.
    now = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=body.delay_seconds)
    if badges.is_expired(badges.active_badge(db, str(device.tenant_id), student.id), now.date()):
        log_audit(
            db, user_id=f"kiosk:{device.id}", tenant_id=str(device.tenant_id),
            action="KIOSK_SCAN_REFUSED", resource_type="kiosk_device",
            resource_id=str(device.id), details={"reason": "expired_card"}, severity="WARNING",
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Carte expirée")
    requested_student_id = student.id

    if client_event_id is not None:
        existing_event = db.query(StudentCheckIn).filter(
            StudentCheckIn.tenant_id == device.tenant_id,
            StudentCheckIn.kiosk_device_id == device.id,
            StudentCheckIn.client_event_id == client_event_id,
        ).first()
        if existing_event is not None:
            if str(existing_event.student_id) != str(student.id) or existing_event.direction != direction:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Clé d'événement déjà utilisée avec un autre pointage",
                )
            db.commit()
            return _replayed_scan_response(check_in=existing_event, student=student)

    photo_url = student.photo_url if scan_rules.show_photo(tenant.settings) else None
    # Anti-double scan : même élève, même sens, même borne, à quelques secondes d'écart. Une autre
    # borne (portail puis salle) reste un passage distinct.
    window = scan_rules.debounce_seconds(tenant.settings)
    recent = window and db.query(StudentCheckIn).filter(
        StudentCheckIn.tenant_id == device.tenant_id, StudentCheckIn.kiosk_device_id == device.id,
        StudentCheckIn.student_id == student.id, StudentCheckIn.direction == direction,
        StudentCheckIn.checked_at >= now - timedelta(seconds=window),
        StudentCheckIn.checked_at <= now + timedelta(seconds=window),
    ).order_by(StudentCheckIn.checked_at.desc()).first()
    if recent:
        db.commit()
        return {**_replayed_scan_response(check_in=recent, student=student),
                "replayed": False, "duplicate": True, "student_photo_url": photo_url}

    slot = (
        _find_current_slot_for_room(
            db, tenant_id=device.tenant_id, room_id=device.room_id, now=now
        )
        if device.room_id
        else None
    )
    session_id = (
        _find_active_check_in_session(
            db, tenant_id=device.tenant_id, slot=slot, today=now.date()
        )
        if slot
        else None
    )
    check_in = StudentCheckIn(
        tenant_id=device.tenant_id,
        student_id=student.id,
        checked_at=now,
        direction=direction,
        source="KIOSK",
        session_id=session_id,
        kiosk_device_id=device.id,
        client_event_id=client_event_id,
    )
    db.add(check_in)
    try:
        # Force the kiosk-event uniqueness check before attendance/library
        # side effects. Normal sequential retries are returned above; this
        # path also closes the race between two simultaneous retries.
        db.flush()
    except IntegrityError:
        db.rollback()
        if client_event_id is None:
            raise
        enter_tenant_context_or_404(db, device_tenant_id)
        existing_event = db.query(StudentCheckIn).filter(
            StudentCheckIn.tenant_id == device_tenant_id,
            StudentCheckIn.kiosk_device_id == device_id,
            StudentCheckIn.client_event_id == client_event_id,
        ).first()
        if existing_event is None:
            raise
        replay_student = db.query(Student).filter(
            Student.tenant_id == device_tenant_id,
            Student.id == existing_event.student_id,
        ).first()
        if replay_student is None:
            raise
        if str(existing_event.student_id) != str(requested_student_id) or existing_event.direction != direction:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Clé d'événement déjà utilisée avec un autre pointage",
            )
        return _replayed_scan_response(check_in=existing_event, student=replay_student)

    # Classroom badge-in feature (institutional-readiness audit, 2026-09):
    # only for an "IN" scan at a room-bound device, and only if a course
    # is actually in session in that room right now.
    course_name = None
    attendance_marked = False
    late = 0
    if direction == "IN" and slot:
        late = scan_rules.late_minutes(now, slot["start_time"], scan_rules.late_threshold_minutes(tenant.settings))
        attendance_marked = _auto_mark_attendance(
            db, tenant_id=device.tenant_id, student_id=student.id, slot=slot, today=now.date(), late=late,
            scanned_at=now,
        )
        subject = db.execute(text("SELECT name FROM subjects WHERE id = :id"), {"id": slot["subject_id"]}).scalar()
        course_name = subject

    from app.services.education_modules import current_configuration
    _, active_modules = current_configuration(db, tenant)
    library_overdue_titles = (_find_overdue_library_loans(db, tenant_id=device.tenant_id, student=student)
                              if "library" in active_modules else [])

    # Retard signalé seulement s'il vient d'être inscrit : une présence déjà saisie fait foi.
    scan_notifications.notify_parents(
        db, tenant=tenant, student=student, direction=direction, moment=now, at_gate=device.room_id is None,
        late=late if attendance_marked else 0, course_name=course_name,
    )
    db.commit()

    return {
        "status": "ok",
        "student_first_name": student.first_name,
        "student_last_name": student.last_name,
        "direction": direction,
        "checked_at": check_in.checked_at,
        "session_id": check_in.session_id,
        "attendance_marked": attendance_marked,
        "attendance_status": ("LATE" if late else "PRESENT") if attendance_marked else None,
        "late_minutes": late if attendance_marked else 0,
        "student_photo_url": photo_url,
        "duplicate": False,
        "course_name": course_name,
        "library_overdue": bool(library_overdue_titles),
        "library_overdue_titles": library_overdue_titles,
        "replayed": False,
    }

