"""Kiosk mode — unattended QR check-in/check-out (Phase 6 PWA backlog).

Device management (POST/GET/DELETE /kiosk/devices/) requires a normal
TENANT_ADMIN/DIRECTOR JWT. The scan endpoint (POST /kiosk/scan/) has no
JWT — the device authenticates via X-Kiosk-Token, verified against the
stored SHA-256 hash. TenantMiddleware must not reject it with 401 before
the handler runs (same class of bug as the payment webhooks — see
test_payment_webhook_events.py).
"""
import uuid

import pytest
from sqlalchemy import text
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.academic_year import AcademicYear  # noqa: E402
from app.models.attendance import Attendance  # noqa: E402
from app.models.classroom import Classroom  # noqa: E402
from app.models.enrollment import Enrollment  # noqa: E402
from app.models.kiosk_device import KioskDevice  # noqa: E402
from app.models.room import Room  # noqa: E402
from app.models.schedule import ScheduleSlot  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.student_check_in import StudentCheckIn  # noqa: E402
from app.models.notification import Notification  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.services import scan_notifications  # noqa: E402
from app.models.subject import Subject  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from datetime import date, datetime, time, timedelta, timezone  # noqa: E402

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="kiosk_devices uses RLS, exercised against Postgres in this suite.",
)

DEVICES_URL = "/api/v1/kiosk/devices/"
SCAN_URL = "/api/v1/kiosk/scan/"


def _make_tenant(name: str = "École Kiosque", is_active: bool = True) -> str:
    tenant_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Tenant(
            id=tenant_id, name=name, slug=f"kiosk-{uuid.uuid4().hex[:8]}",
            type="primary", country="GN", is_active=is_active, settings={},
        ))
        db.commit()
    return tenant_id


def _make_student(tenant_id: str, *, reg: str = "REG") -> tuple:
    """Élève fictif avec une carte émise. Renvoie (student_id, card_uid) :
    la borne n'accepte que le code de carte (P15-C)."""
    student_id = str(uuid.uuid4())
    unique_reg = f"{reg}-{uuid.uuid4().hex[:6]}"
    card = f"SF-{uuid.uuid4().hex[:20].upper()}"
    with SessionLocal() as db:
        db.add(Student(
            id=student_id, tenant_id=tenant_id, registration_number=unique_reg,
            card_uid=card,
            first_name="Enfant", last_name="Test", date_of_birth="2012-01-01",
            gender=Gender.MALE, status=StudentStatus.ACTIVE,
        ))
        db.commit()
    return student_id, card


def _card_of(student_id: str) -> str:
    with SessionLocal() as db:
        return db.query(Student).filter(Student.id == student_id).one().card_uid


def _as(user: dict) -> dict:
    user = {**user, "_cycle_ids": user.get("_cycle_ids")}  # compte non restreint par défaut
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": user.get("tenant_id"), "roles": user.get("roles", [])})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _admin_headers(tenant_id: str) -> dict:
    return _as({"id": str(uuid.uuid4()), "roles": ["TENANT_ADMIN"], "tenant_id": tenant_id})


def _teacher_headers(tenant_id: str) -> dict:
    return _as({"id": str(uuid.uuid4()), "roles": ["TEACHER"], "tenant_id": tenant_id})


def _create_device(tenant_id: str, label: str = "Tablette Entrée") -> str:
    resp = client.post(DEVICES_URL, json={"label": label}, headers=_admin_headers(tenant_id))
    assert resp.status_code == 201, resp.text
    return resp.json()["token"]


class TestDeviceManagementAccessControl:
    def test_requires_auth(self):
        resp = client.post(DEVICES_URL, json={"label": "x"})
        assert resp.status_code == 401

    def test_teacher_forbidden(self):
        tenant_id = _make_tenant()
        resp = client.post(DEVICES_URL, json={"label": "x"}, headers=_teacher_headers(tenant_id))
        assert resp.status_code == 403, resp.text

    def test_admin_can_create(self):
        tenant_id = _make_tenant()
        resp = client.post(DEVICES_URL, json={"label": "Tablette Entrée"}, headers=_admin_headers(tenant_id))
        assert resp.status_code == 201, resp.text
        assert resp.json()["label"] == "Tablette Entrée"
        assert resp.json()["is_active"] is True


class TestDeviceTokenSecrecy:
    def test_token_only_returned_once_at_creation(self):
        tenant_id = _make_tenant()
        create_resp = client.post(DEVICES_URL, json={"label": "x"}, headers=_admin_headers(tenant_id))
        assert "token" in create_resp.json()

        list_resp = client.get(DEVICES_URL, headers=_admin_headers(tenant_id))
        assert list_resp.status_code == 200
        for device in list_resp.json():
            assert "token" not in device
            assert "token_hash" not in device

    def test_only_hash_persisted_never_plaintext(self):
        tenant_id = _make_tenant()
        create_resp = client.post(DEVICES_URL, json={"label": "x"}, headers=_admin_headers(tenant_id))
        token = create_resp.json()["token"]

        with SessionLocal() as db:
            device = db.query(KioskDevice).filter(KioskDevice.tenant_id == tenant_id).first()
            assert device.token_hash != token
            assert len(device.token_hash) == 64  # sha256 hex digest


class TestDeviceRevocation:
    def test_revoke_sets_inactive_and_scan_then_fails(self):
        tenant_id = _make_tenant()
        create_resp = client.post(DEVICES_URL, json={"label": "x"}, headers=_admin_headers(tenant_id))
        device_id = create_resp.json()["id"]
        token = create_resp.json()["token"]

        revoke_resp = client.delete(f"{DEVICES_URL}{device_id}/", headers=_admin_headers(tenant_id))
        assert revoke_resp.status_code == 204

        scan_resp = client.post(SCAN_URL, json={"qr_payload": "whatever"}, headers={"X-Kiosk-Token": token})
        assert scan_resp.status_code == 401

    def test_cannot_revoke_another_tenants_device(self):
        tenant_a = _make_tenant("École A")
        tenant_b = _make_tenant("École B")
        create_resp = client.post(DEVICES_URL, json={"label": "x"}, headers=_admin_headers(tenant_a))
        device_id = create_resp.json()["id"]

        resp = client.delete(f"{DEVICES_URL}{device_id}/", headers=_admin_headers(tenant_b))
        assert resp.status_code == 404


class TestScanReachableWithoutAuth:
    """Régression potentielle : TenantMiddleware pourrait rejeter ce chemin
    en 401 avant même d'atteindre le handler (même classe de bug que les
    webhooks de paiement)."""

    def test_scan_endpoint_not_rejected_by_tenant_middleware(self):
        resp = client.post(SCAN_URL, json={"qr_payload": "x"}, headers={"X-Kiosk-Token": "bogus"})
        # 401 here must come from the handler's own token check, not from
        # the middleware short-circuiting before it runs.
        assert resp.status_code == 401
        assert resp.json()["detail"] != "Not authenticated"  # would indicate middleware/JWT rejection


class TestScan:
    def test_missing_token_rejected(self):
        resp = client.post(SCAN_URL, json={"qr_payload": "x"})
        assert resp.status_code == 401

    def test_valid_scan_by_card_creates_check_in(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["direction"] == "IN"
        assert body["student_first_name"] == "Enfant"

        with SessionLocal() as db:
            check_in = db.query(StudentCheckIn).filter(StudentCheckIn.student_id == student_id).first()
            assert check_in is not None
            assert check_in.source == "KIOSK"
            assert check_in.direction == "IN"

    def test_valid_scan_by_card_records_direction_out(self):
        tenant_id = _make_tenant()
        _, card = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "OUT"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["direction"] == "OUT"

    # P15-C — identifiants permanents refusés : la révocation d'une carte
    # perdue doit suffire à fermer la borne à son porteur.
    def test_scan_by_student_uuid_is_refused(self):
        tenant_id = _make_tenant()
        student_id, _ = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": student_id, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 404, resp.text
        with SessionLocal() as db:
            assert db.query(StudentCheckIn).filter(StudentCheckIn.student_id == student_id).count() == 0

    def test_scan_by_registration_number_is_refused(self):
        tenant_id = _make_tenant()
        student_id, _ = _make_student(tenant_id)
        with SessionLocal() as db:
            reg = db.query(Student).filter(Student.id == student_id).one().registration_number
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": reg, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 404, resp.text
        with SessionLocal() as db:
            assert db.query(StudentCheckIn).filter(StudentCheckIn.student_id == student_id).count() == 0

    def test_revoked_card_is_refused_even_though_the_student_still_exists(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        token = _create_device(tenant_id)
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == student_id).update({"card_uid": None})
            db.commit()

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 404, resp.text

    def test_refused_scan_is_audited_without_storing_the_payload(self):
        from app.models import AuditLog
        tenant_id = _make_tenant()
        token = _create_device(tenant_id)
        payload = "SF-TENTATIVE-CARTE-PERDUE"

        resp = client.post(SCAN_URL, json={"qr_payload": payload}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 404
        with SessionLocal() as db:
            rows = db.query(AuditLog).filter(
                AuditLog.tenant_id == tenant_id, AuditLog.action == "KIOSK_SCAN_REFUSED",
            ).all()
            assert len(rows) == 1
            assert payload not in str(rows[0].details)

    def test_unknown_qr_payload_returns_404_not_a_crash(self):
        tenant_id = _make_tenant()
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": "does-not-exist"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 404

    def test_scan_isolated_per_tenant(self):
        """A device from tenant A must never be able to check in a student
        belonging to tenant B, even if it somehow guessed their registration
        number."""
        tenant_a = _make_tenant("École A")
        tenant_b = _make_tenant("École B")
        _, card_b = _make_student(tenant_b, reg="ONLY-IN-B")
        token_a = _create_device(tenant_a)

        resp = client.post(SCAN_URL, json={"qr_payload": card_b}, headers={"X-Kiosk-Token": token_a})
        assert resp.status_code == 404

    def test_inactive_tenant_rejected(self):
        tenant_id = _make_tenant("École Désactivée", is_active=True)
        token = _create_device(tenant_id)

        with SessionLocal() as db:
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"is_active": False})
            db.commit()

        resp = client.post(SCAN_URL, json={"qr_payload": "x"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 403

    def test_invalid_direction_defaults_to_in(self):
        tenant_id = _make_tenant()
        _, card = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "SIDEWAYS"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["direction"] == "IN"

    def test_scan_updates_last_used_at(self):
        tenant_id = _make_tenant()
        _, card = _make_student(tenant_id)
        token = _create_device(tenant_id)

        with SessionLocal() as db:
            device = db.query(KioskDevice).filter(KioskDevice.tenant_id == tenant_id).first()
            assert device.last_used_at is None

        client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})

        with SessionLocal() as db:
            device = db.query(KioskDevice).filter(KioskDevice.tenant_id == tenant_id).first()
            assert device.last_used_at is not None


class TestClassroomBadgeIn:
    """Feature (institutional-readiness audit, 2026-09): a kiosk device
    bound to a room (a badge sensor at a classroom door) auto-marks the
    scanning student PRESENT for the course currently in session there,
    if they're actually enrolled in that class — never overwriting an
    already-recorded attendance entry."""

    def _make_room(self, tenant_id: str) -> str:
        room_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Room(id=room_id, tenant_id=tenant_id, name="Salle 101"))
            db.commit()
        return room_id

    def _make_classroom(self, tenant_id: str) -> str:
        class_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Classroom(id=class_id, tenant_id=tenant_id, name="6eme A"))
            db.commit()
        return class_id

    def _make_subject(self, tenant_id: str, name: str = "Mathématiques") -> str:
        subject_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Subject(id=subject_id, tenant_id=tenant_id, name=name))
            db.commit()
        return subject_id

    def _make_teacher(self, tenant_id: str) -> str:
        teacher_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(
                User(
                    id=teacher_id,
                    tenant_id=tenant_id,
                    email=f"{teacher_id[:8]}@example.com",
                    username=f"teacher-{teacher_id[:8]}",
                    is_active=True,
                )
            )
            db.commit()
        return teacher_id

    def _make_current_slot(self, tenant_id: str, *, room_id: str, class_id: str, subject_id: str) -> str:
        """A schedule slot covering the whole current day, so the test is
        never flaky about the wall-clock time it happens to run at."""
        slot_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(ScheduleSlot(
                id=slot_id, tenant_id=tenant_id, class_id=class_id, subject_id=subject_id, room_id=room_id,
                day_of_week=datetime.now().isoweekday(), start_time=time(0, 0), end_time=time(23, 59),
            ))
            db.commit()
        return slot_id

    def _make_academic_year(self, tenant_id: str) -> str:
        year_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(AcademicYear(
                id=year_id, tenant_id=tenant_id, name="2026-2027", code="2026-2027",
                start_date=date(2026, 9, 1), end_date=date(2027, 7, 1),
            ))
            db.commit()
        return year_id

    def _enroll(self, tenant_id: str, *, student_id: str, class_id: str, year_id: str) -> None:
        with SessionLocal() as db:
            db.add(Enrollment(
                id=str(uuid.uuid4()), tenant_id=tenant_id, student_id=student_id,
                class_id=class_id, academic_year_id=year_id, status="ACTIVE",
            ))
            db.commit()

    def _create_room_bound_device(self, tenant_id: str, room_id: str) -> str:
        resp = client.post(DEVICES_URL, json={"label": "Capteur Salle 101", "room_id": room_id}, headers=_admin_headers(tenant_id))
        assert resp.status_code == 201, resp.text
        return resp.json()["token"]

    def _make_active_session(
        self, tenant_id: str, *, class_id: str, subject_id: str, teacher_id: str
    ) -> str:
        session_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.execute(
                text("""
                    INSERT INTO check_in_sessions
                        (id, tenant_id, teacher_id, classroom_id, subject_id,
                         session_date, start_time, status)
                    VALUES
                        (:id, :tenant_id, :teacher_id, :class_id, :subject_id,
                         CURRENT_DATE, CURRENT_TIME, 'ACTIVE')
                """),
                {
                    "id": session_id,
                    "tenant_id": tenant_id,
                    "teacher_id": teacher_id,
                    "class_id": class_id,
                    "subject_id": subject_id,
                },
            )
            db.commit()
        return session_id

    def test_room_kiosk_scan_is_linked_to_the_matching_active_teacher_session(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        self._make_current_slot(
            tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id
        )
        year_id = self._make_academic_year(tenant_id)
        self._enroll(
            tenant_id, student_id=student_id, class_id=class_id, year_id=year_id
        )
        session_id = self._make_active_session(
            tenant_id,
            class_id=class_id,
            subject_id=subject_id,
            teacher_id=teacher_id,
        )
        token = self._create_room_bound_device(tenant_id, room_id)

        response = client.post(
            SCAN_URL,
            json={"qr_payload": card, "direction": "IN"},
            headers={"X-Kiosk-Token": token},
        )

        assert response.status_code == 200, response.text
        teacher_headers = _as(
            {
                "id": teacher_id,
                "roles": ["TEACHER"],
                "tenant_id": tenant_id,
                "_cycle_ids": None,
            }
        )
        teacher_view = client.get(
            "/api/v1/school-life/check-ins/",
            params={"session_id": session_id},
            headers=teacher_headers,
        )
        assert teacher_view.status_code == 200, teacher_view.text
        assert [row["student_id"] for row in teacher_view.json()] == [student_id]

        with SessionLocal() as db:
            check_in = (
                db.query(StudentCheckIn)
                .filter(
                    StudentCheckIn.tenant_id == tenant_id,
                    StudentCheckIn.student_id == student_id,
                )
                .one()
            )
            assert str(check_in.session_id) == session_id

    def test_room_kiosk_never_links_an_active_session_from_another_class(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        other_class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        self._make_current_slot(
            tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id
        )
        year_id = self._make_academic_year(tenant_id)
        self._enroll(
            tenant_id, student_id=student_id, class_id=class_id, year_id=year_id
        )
        self._make_active_session(
            tenant_id,
            class_id=other_class_id,
            subject_id=subject_id,
            teacher_id=teacher_id,
        )
        token = self._create_room_bound_device(tenant_id, room_id)

        response = client.post(
            SCAN_URL,
            json={"qr_payload": card, "direction": "IN"},
            headers={"X-Kiosk-Token": token},
        )

        assert response.status_code == 200, response.text
        with SessionLocal() as db:
            check_in = (
                db.query(StudentCheckIn)
                .filter(
                    StudentCheckIn.tenant_id == tenant_id,
                    StudentCheckIn.student_id == student_id,
                )
                .one()
            )
            assert check_in.session_id is None

    def test_retried_kiosk_event_creates_one_movement_and_one_attendance(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        self._make_current_slot(
            tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id
        )
        year_id = self._make_academic_year(tenant_id)
        self._enroll(
            tenant_id, student_id=student_id, class_id=class_id, year_id=year_id
        )
        token = self._create_room_bound_device(tenant_id, room_id)
        event_id = str(uuid.uuid4())
        headers = {
            "X-Kiosk-Token": token,
            "X-Idempotency-Key": event_id,
        }

        first = client.post(
            SCAN_URL,
            json={"qr_payload": card, "direction": "IN"},
            headers=headers,
        )
        replay = client.post(
            SCAN_URL,
            json={"qr_payload": card, "direction": "IN"},
            headers=headers,
        )

        assert first.status_code == 200, first.text
        assert replay.status_code == 200, replay.text
        assert replay.json()["checked_at"] == first.json()["checked_at"]
        with SessionLocal() as db:
            assert db.query(StudentCheckIn).filter(
                StudentCheckIn.tenant_id == tenant_id,
                StudentCheckIn.student_id == student_id,
            ).count() == 1
            assert db.query(Attendance).filter(
                Attendance.tenant_id == tenant_id,
                Attendance.student_id == student_id,
            ).count() == 1

    def test_same_event_key_with_a_different_direction_is_rejected(self):
        tenant_id = _make_tenant()
        _, card = _make_student(tenant_id)
        token = _create_device(tenant_id)
        headers = {
            "X-Kiosk-Token": token,
            "X-Idempotency-Key": str(uuid.uuid4()),
        }

        assert client.post(
            SCAN_URL, json={"qr_payload": card, "direction": "IN"}, headers=headers
        ).status_code == 200
        conflict = client.post(
            SCAN_URL, json={"qr_payload": card, "direction": "OUT"}, headers=headers
        )

        assert conflict.status_code == 409, conflict.text

    def test_same_client_key_is_isolated_between_two_kiosk_devices(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        token_a = _create_device(tenant_id, "Tablette A")
        token_b = _create_device(tenant_id, "Tablette B")
        event_id = str(uuid.uuid4())

        for token in (token_a, token_b):
            response = client.post(
                SCAN_URL,
                json={"qr_payload": card, "direction": "IN"},
                headers={
                    "X-Kiosk-Token": token,
                    "X-Idempotency-Key": event_id,
                },
            )
            assert response.status_code == 200, response.text

        with SessionLocal() as db:
            rows = db.query(StudentCheckIn).filter(
                StudentCheckIn.tenant_id == tenant_id,
                StudentCheckIn.student_id == student_id,
            ).all()
            assert len(rows) == 2
            assert len({str(row.kiosk_device_id) for row in rows}) == 2

    def _setup(self, *, start: time, end: time, settings: dict | None = None):
        """Élève inscrit, cours du jour dans une salle équipée d'une borne."""
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id, class_id = self._make_room(tenant_id), self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        slot_id = self._make_current_slot(tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id)
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=self._make_academic_year(tenant_id))
        with SessionLocal() as db:
            db.query(ScheduleSlot).filter(ScheduleSlot.id == slot_id).update({"start_time": start, "end_time": end})
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": settings or {}})
            db.commit()
        return tenant_id, student_id, card, self._create_room_bound_device(tenant_id, room_id)

    def test_badge_after_the_threshold_is_marked_late(self):
        # Cours commencé à minuit, seuil 0 : en retard à toute heure, sauf à minuit pile.
        _, student_id, card, token = self._setup(start=time(0, 0), end=time(23, 59, 59), settings={"lateThresholdMinutes": 0})
        body = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token}).json()
        assert (body["attendance_marked"], body["attendance_status"]) == (True, "LATE")
        with SessionLocal() as db:
            record = db.query(Attendance).filter(Attendance.student_id == student_id).one()
            assert record.status == "LATE" and "après le début du cours" in record.reason

    def test_enrolled_student_badging_in_is_marked_present(self):
        tenant_id = _make_tenant()
        # Le cours de ce test couvre toute la journée : seuil de retard porté à 24 h.
        with SessionLocal() as db:
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": {"lateThresholdMinutes": 1440}})
            db.commit()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        self._make_current_slot(tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id)
        year_id = self._make_academic_year(tenant_id)
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=year_id)
        token = self._create_room_bound_device(tenant_id, room_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["attendance_marked"] is True
        assert body["course_name"] == "Mathématiques"

        with SessionLocal() as db:
            record = db.query(Attendance).filter(Attendance.student_id == student_id).first()
            assert record is not None
            assert record.status == "PRESENT"
            assert str(record.classroom_id) == class_id
            assert "Badge automatique" in record.reason

    def test_student_not_enrolled_in_class_is_not_marked_present(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        self._make_current_slot(tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id)
        # deliberately no enrollment for this student
        token = self._create_room_bound_device(tenant_id, room_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["attendance_marked"] is False

        with SessionLocal() as db:
            assert db.query(Attendance).filter(Attendance.student_id == student_id).first() is None

    def test_second_badge_same_day_does_not_duplicate_or_overwrite(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        self._make_current_slot(tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id)
        year_id = self._make_academic_year(tenant_id)
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=year_id)
        token = self._create_room_bound_device(tenant_id, room_id)

        first = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})
        assert first.json()["attendance_marked"] is True

        second = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})
        assert second.status_code == 200, second.text
        assert second.json()["attendance_marked"] is False

        with SessionLocal() as db:
            records = db.query(Attendance).filter(Attendance.student_id == student_id).all()
            assert len(records) == 1

    def test_out_direction_never_marks_attendance(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        self._make_current_slot(tenant_id, room_id=room_id, class_id=class_id, subject_id=subject_id)
        year_id = self._make_academic_year(tenant_id)
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=year_id)
        token = self._create_room_bound_device(tenant_id, room_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card, "direction": "OUT"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["attendance_marked"] is False

    def test_device_not_bound_to_a_room_never_marks_attendance(self):
        """Regression: a plain campus-entrance device (the original
        design, room_id=None) must behave exactly as before."""
        tenant_id = _make_tenant()
        _, card = _make_student(tenant_id)
        token = _create_device(tenant_id)  # no room_id

        resp = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["attendance_marked"] is False
        assert resp.json()["course_name"] is None

    def test_no_course_in_session_in_the_room_right_now(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        room_id = self._make_room(tenant_id)
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        year_id = self._make_academic_year(tenant_id)
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=year_id)
        # No schedule slot at all for this room.
        token = self._create_room_bound_device(tenant_id, room_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["attendance_marked"] is False

    def test_create_device_rejects_room_from_another_tenant(self):
        tenant_a = _make_tenant("École A")
        tenant_b = _make_tenant("École B")
        foreign_room_id = self._make_room(tenant_b)

        resp = client.post(DEVICES_URL, json={"label": "x", "room_id": foreign_room_id}, headers=_admin_headers(tenant_a))
        assert resp.status_code == 404, resp.text


class TestScanRules:
    """P15-L6 : anti-double scan, heure réelle des scans hors connexion, photo."""

    def _scan(self, token, card, direction="IN", **body):
        return client.post(SCAN_URL, json={"qr_payload": card, "direction": direction, **body},
                           headers={"X-Kiosk-Token": token, "X-Idempotency-Key": str(uuid.uuid4())})

    def _count(self, student_id) -> int:
        with SessionLocal() as db:
            return db.query(StudentCheckIn).filter(StudentCheckIn.student_id == student_id).count()

    def test_double_scan_is_recorded_once_but_exit_and_other_devices_are_kept(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        gate, room = _create_device(tenant_id, "Portail"), _create_device(tenant_id, "Salle")
        first, second = self._scan(gate, card), self._scan(gate, card)
        assert first.json()["duplicate"] is False
        assert second.status_code == 200 and second.json()["duplicate"] is True
        assert second.json()["checked_at"] == first.json()["checked_at"]
        assert self._count(student_id) == 1
        assert self._scan(gate, card, "OUT").json()["duplicate"] is False
        assert self._scan(room, card).json()["duplicate"] is False
        assert self._count(student_id) == 3

    def test_debounce_can_be_disabled(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        with SessionLocal() as db:
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": {"scanDebounceSeconds": 0}})
            db.commit()
        token = _create_device(tenant_id)
        self._scan(token, card)
        self._scan(token, card)
        assert self._count(student_id) == 2

    def test_offline_scan_keeps_its_real_time(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        token = _create_device(tenant_id)
        before = datetime.now(timezone.utc).replace(tzinfo=None)
        assert self._scan(token, card, delay_seconds=7200).status_code == 200
        with SessionLocal() as db:
            checked_at = db.query(StudentCheckIn.checked_at).filter(StudentCheckIn.student_id == student_id).scalar()
        assert 7190 <= (before - checked_at).total_seconds() <= 7200

    def test_offline_delay_is_bounded(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        token = _create_device(tenant_id)
        assert self._scan(token, card, delay_seconds=-60).status_code == 422
        assert self._scan(token, card, delay_seconds=86401).status_code == 422
        assert self._count(student_id) == 0

    def test_photo_is_shown_unless_disabled(self):
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == student_id).update({"photo_url": "/uploads/fictif.png"})
            db.commit()
        token = _create_device(tenant_id)
        assert self._scan(token, card).json()["student_photo_url"] == "/uploads/fictif.png"
        with SessionLocal() as db:
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": {"kioskShowPhoto": False}})
            db.commit()
        assert self._scan(token, card, "OUT").json()["student_photo_url"] is None


class TestParentNotifications:
    """P15-L6b : facultatives, désactivées par défaut, une seule par pointage."""

    def _family(self, settings: dict) -> tuple[str, str, str]:
        tenant_id = _make_tenant()
        student_id, card = _make_student(tenant_id)
        with SessionLocal() as db:
            db.query(Tenant).filter(Tenant.id == tenant_id).update({"settings": settings, "timezone": "Africa/Conakry"})
            for active in (True, False):
                pid = str(uuid.uuid4())
                db.add(User(id=pid, tenant_id=tenant_id, email=f"{pid[:8]}@example.com", username=f"parent-{pid[:8]}",
                            is_active=active))
                db.flush()
                db.add(ParentStudent(tenant_id=tenant_id, parent_id=pid, student_id=student_id))
            db.commit()
        return tenant_id, student_id, card

    def _sent(self, tenant_id: str) -> list:
        with SessionLocal() as db:
            return [n.title for n in db.query(Notification).filter(Notification.tenant_id == tenant_id)]

    def _scan(self, token, card, direction="IN", key=None):
        response = client.post(SCAN_URL, json={"qr_payload": card, "direction": direction},
                               headers={"X-Kiosk-Token": token, "X-Idempotency-Key": key or str(uuid.uuid4())})
        assert response.status_code == 200, response.text
        return response.json()

    @pytest.mark.parametrize("settings", [{}, {"notifyParentsOnScan": False}, {"notifyParentsOnScan": "true"}])
    def test_nothing_is_sent_by_default(self, settings):
        tenant_id, _, card = self._family(settings)
        self._scan(_create_device(tenant_id), card)
        assert self._sent(tenant_id) == []

    def test_active_parent_gets_one_notification_per_movement(self):
        tenant_id, _, card = self._family({"notifyParentsOnScan": True})
        other_tenant, _, _ = self._family({"notifyParentsOnScan": True})
        token, key = _create_device(tenant_id), str(uuid.uuid4())
        self._scan(token, card, key=key)
        assert self._scan(token, card, key=key)["replayed"] is True
        assert self._scan(token, card)["duplicate"] is True
        assert self._sent(tenant_id) == ["Entrée dans l'établissement"]   # parent désactivé : rien
        self._scan(token, card, "OUT")
        assert sorted(self._sent(tenant_id)) == ["Entrée dans l'établissement", "Sortie de l'établissement"]
        assert self._sent(other_tenant) == []

    @pytest.mark.parametrize("threshold,expected", [(1440, []), (0, ["Retard"])])
    def test_classroom_scan_only_reports_lateness(self, threshold, expected):
        room = TestClassroomBadgeIn()
        tenant_id, student_id, card, token = room._setup(
            start=time(0, 0), end=time(23, 59, 59),
            settings={"notifyParentsOnScan": True, "lateThresholdMinutes": threshold})
        parent = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(User(id=parent, tenant_id=tenant_id, email=f"{parent[:8]}@example.com",
                        username=f"parent-{parent[:8]}", is_active=True))
            db.flush()
            db.add(ParentStudent(tenant_id=tenant_id, parent_id=parent, student_id=student_id))
            db.commit()
        self._scan(token, card)
        assert self._sent(tenant_id) == expected

    def test_time_is_given_in_the_school_timezone(self):
        moment = datetime(2026, 12, 1, 7, 50)
        assert scan_notifications.local_time(moment, "Africa/Conakry") == "01/12 à 07:50"
        assert scan_notifications.local_time(moment, "Europe/Paris") == "01/12 à 08:50"
        assert scan_notifications.local_time(moment, "Nulle/Part") == "01/12 à 07:50 UTC"


class TestScheduleSlotRoster:
    """Feature (institutional-readiness audit, 2026-09): GET /schedule/
    {slot_id}/roster/ — the list of every student enrolled in a course,
    with their attendance status for the day, so a teacher can see who's
    expected and who has actually shown up (including via classroom
    badge-in)."""

    ROSTER_URL = "/api/v1/schedule/{slot_id}/roster/"

    def _make_room(self, tenant_id: str) -> str:
        room_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Room(id=room_id, tenant_id=tenant_id, name="Salle 101"))
            db.commit()
        return room_id

    def _make_classroom(self, tenant_id: str) -> str:
        class_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Classroom(id=class_id, tenant_id=tenant_id, name="6eme A"))
            db.commit()
        return class_id

    def _make_subject(self, tenant_id: str) -> str:
        subject_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(Subject(id=subject_id, tenant_id=tenant_id, name="Mathématiques"))
            db.commit()
        return subject_id

    def _make_teacher(self, tenant_id: str) -> str:
        teacher_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(User(
                id=teacher_id, tenant_id=tenant_id, email=f"{teacher_id[:8]}@example.com",
                username=f"teacher-{teacher_id[:8]}", is_active=True,
            ))
            db.commit()
        return teacher_id

    def _make_slot(self, tenant_id: str, *, class_id: str, subject_id: str, teacher_id: str) -> str:
        slot_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(ScheduleSlot(
                id=slot_id, tenant_id=tenant_id, class_id=class_id, subject_id=subject_id,
                teacher_id=teacher_id, day_of_week=1, start_time=time(8, 0), end_time=time(9, 0),
            ))
            db.commit()
        return slot_id

    def _make_academic_year(self, tenant_id: str) -> str:
        year_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(AcademicYear(
                id=year_id, tenant_id=tenant_id, name="2026-2027", code="2026-2027",
                start_date=date(2026, 9, 1), end_date=date(2027, 7, 1),
            ))
            db.commit()
        return year_id

    def _enroll(self, tenant_id: str, *, student_id: str, class_id: str, year_id: str) -> None:
        with SessionLocal() as db:
            db.add(Enrollment(
                id=str(uuid.uuid4()), tenant_id=tenant_id, student_id=student_id,
                class_id=class_id, academic_year_id=year_id, status="ACTIVE",
            ))
            db.commit()

    def test_teacher_sees_own_class_roster_all_pending(self):
        tenant_id = _make_tenant()
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        slot_id = self._make_slot(tenant_id, class_id=class_id, subject_id=subject_id, teacher_id=teacher_id)
        year_id = self._make_academic_year(tenant_id)
        s1, _ = _make_student(tenant_id, reg="ROSTER-1")
        s2, _ = _make_student(tenant_id, reg="ROSTER-2")
        self._enroll(tenant_id, student_id=s1, class_id=class_id, year_id=year_id)
        self._enroll(tenant_id, student_id=s2, class_id=class_id, year_id=year_id)

        headers = _as({"id": teacher_id, "roles": ["TEACHER"], "tenant_id": tenant_id})
        resp = client.get(self.ROSTER_URL.format(slot_id=slot_id), headers=headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body["students"]) == 2
        assert all(s["status"] == "PENDING" for s in body["students"])

    def test_teacher_who_does_not_own_the_slot_is_forbidden(self):
        tenant_id = _make_tenant()
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        other_teacher_id = self._make_teacher(tenant_id)
        slot_id = self._make_slot(tenant_id, class_id=class_id, subject_id=subject_id, teacher_id=teacher_id)

        headers = _as({"id": other_teacher_id, "roles": ["TEACHER"], "tenant_id": tenant_id})
        resp = client.get(self.ROSTER_URL.format(slot_id=slot_id), headers=headers)
        assert resp.status_code == 403, resp.text

    def test_student_role_is_forbidden(self):
        tenant_id = _make_tenant()
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        slot_id = self._make_slot(tenant_id, class_id=class_id, subject_id=subject_id, teacher_id=teacher_id)

        headers = _as({"id": str(uuid.uuid4()), "roles": ["STUDENT"], "tenant_id": tenant_id})
        resp = client.get(self.ROSTER_URL.format(slot_id=slot_id), headers=headers)
        assert resp.status_code == 403, resp.text

    def test_admin_can_view_any_slots_roster(self):
        tenant_id = _make_tenant()
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        slot_id = self._make_slot(tenant_id, class_id=class_id, subject_id=subject_id, teacher_id=teacher_id)

        headers = _admin_headers(tenant_id)
        resp = client.get(self.ROSTER_URL.format(slot_id=slot_id), headers=headers)
        assert resp.status_code == 200, resp.text

    def test_recorded_attendance_status_is_reflected(self):
        tenant_id = _make_tenant()
        class_id = self._make_classroom(tenant_id)
        subject_id = self._make_subject(tenant_id)
        teacher_id = self._make_teacher(tenant_id)
        slot_id = self._make_slot(tenant_id, class_id=class_id, subject_id=subject_id, teacher_id=teacher_id)
        year_id = self._make_academic_year(tenant_id)
        student_id, _ = _make_student(tenant_id, reg="ROSTER-3")
        self._enroll(tenant_id, student_id=student_id, class_id=class_id, year_id=year_id)

        today = date.today().isoformat()
        with SessionLocal() as db:
            db.add(Attendance(
                id=str(uuid.uuid4()), tenant_id=tenant_id, student_id=student_id,
                subject_id=subject_id, classroom_id=class_id, date=today, status="ABSENT",
            ))
            db.commit()

        headers = _as({"id": teacher_id, "roles": ["TEACHER"], "tenant_id": tenant_id})
        resp = client.get(self.ROSTER_URL.format(slot_id=slot_id), headers=headers)
        assert resp.status_code == 200, resp.text
        student_row = next(s for s in resp.json()["students"] if s["student_id"] == student_id)
        assert student_row["status"] == "ABSENT"


class TestScanByCardUid:
    """Une carte NFC/RFID sert de badge physique — le lecteur envoie l'UID
    de la carte dans qr_payload plutôt qu'un QR décodé (audit institutionnel
    2026-09, voir kiosk.py::kiosk_scan)."""

    def test_scan_matches_student_by_card_uid(self):
        tenant_id = _make_tenant()
        student_id, _ = _make_student(tenant_id)
        card_uid = f"04{uuid.uuid4().hex[:12]}"
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == student_id).update({"card_uid": card_uid})
            db.commit()
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": card_uid, "direction": "IN"}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["student_first_name"] == "Enfant"

    def test_card_uid_isolated_per_tenant(self):
        tenant_a = _make_tenant("École A")
        tenant_b = _make_tenant("École B")
        student_b, _ = _make_student(tenant_b, reg="CARD-B")
        card_uid = f"04{uuid.uuid4().hex[:12]}"
        with SessionLocal() as db:
            db.query(Student).filter(Student.id == student_b).update({"card_uid": card_uid})
            db.commit()
        token_a = _create_device(tenant_a)

        resp = client.post(SCAN_URL, json={"qr_payload": card_uid}, headers={"X-Kiosk-Token": token_a})
        assert resp.status_code == 404


class TestScanLibraryOverdueNotice:
    """La même carte identifie l'élève au comptoir de la bibliothèque — un
    scan doit signaler tout emprunt en retard, quel que soit l'endroit où
    le badge a lieu (audit institutionnel 2026-09)."""

    def _make_student_with_user(self, tenant_id: str) -> tuple:
        from app.models.user import User
        user_id = str(uuid.uuid4())
        student_id = str(uuid.uuid4())
        with SessionLocal() as db:
            db.add(User(
                id=user_id, tenant_id=tenant_id, email=f"{user_id[:8]}@example.com",
                username=f"user-{user_id[:8]}", password_hash="x",
                first_name="Enfant", last_name="Test", is_active=True,
            ))
            db.add(Student(
                id=student_id, tenant_id=tenant_id, user_id=user_id,
                registration_number=f"REG-{student_id[:8]}", card_uid=f"SF-LIB-{student_id[:8]}",
                first_name="Enfant", last_name="Test", date_of_birth="2012-01-01",
                gender=Gender.MALE, status=StudentStatus.ACTIVE,
            ))
            db.commit()
        return student_id, user_id

    def _borrow_overdue(self, tenant_id: str, user_id: str, title: str = "Livre en retard"):
        from datetime import timedelta
        from app.models.library import LibraryBorrowRecord, LibraryResource
        with SessionLocal() as db:
            resource = LibraryResource(id=str(uuid.uuid4()), tenant_id=tenant_id, title=title)
            db.add(resource)
            db.flush()
            db.add(LibraryBorrowRecord(
                id=str(uuid.uuid4()), tenant_id=tenant_id, resource_id=resource.id,
                borrowed_by=user_id, due_date=date.today() - timedelta(days=5), status="BORROWED",
            ))
            db.commit()

    def test_scan_reports_overdue_loan(self):
        tenant_id = _make_tenant()
        student_id, user_id = self._make_student_with_user(tenant_id)
        self._borrow_overdue(tenant_id, user_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": _card_of(student_id)}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["library_overdue"] is True
        assert "Livre en retard" in body["library_overdue_titles"]

    def test_scan_reports_no_overdue_when_none(self):
        tenant_id = _make_tenant()
        student_id, _ = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": _card_of(student_id)}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["library_overdue"] is False
        assert resp.json()["library_overdue_titles"] == []

    def test_student_without_linked_user_has_no_overdue_crash(self):
        """A student not yet converted to a portal account has no borrow
        history — must resolve to an empty result, not an error."""
        tenant_id = _make_tenant()
        student_id, _ = _make_student(tenant_id)
        token = _create_device(tenant_id)

        resp = client.post(SCAN_URL, json={"qr_payload": _card_of(student_id)}, headers={"X-Kiosk-Token": token})
        assert resp.status_code == 200, resp.text
        assert resp.json()["library_overdue"] is False
