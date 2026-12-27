"""Anonymisation d'un élève sans compte : route, refus, périmètre des données (plan du 2026-12-27)."""
import io
import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
from conftest import get_test_client

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.core.storage import storage_client  # noqa: E402
from app.main import app  # noqa: E402
from app.models.admission import AdmissionApplication, AdmissionStatus  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.id_badge import IdBadge  # noqa: E402
from app.models.notification_event import NotificationEvent  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402

BASE = "/api/v1/rgpd/students/"


@pytest.fixture(autouse=True)
def _isolate():
    from app.api.v1.endpoints.core import rgpd
    was_enabled = rgpd.limiter.enabled
    rgpd.limiter.enabled = False  # la limite de débit n'est pas l'objet de ces tests
    yield
    rgpd.limiter.enabled = was_enabled
    app.dependency_overrides.pop(get_current_user, None)


def _call(method, path, tenant_id, role="DIRECTOR", **kwargs):
    user = {"id": str(uuid.uuid4()), "tenant_id": tenant_id, "roles": [role]}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": [role]})
    return client.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)


def _add(*rows):
    with SessionLocal() as db:
        for row in rows:
            db.add(row)
            db.flush()
        db.commit()


def _tenant() -> str:
    tenant_id = str(uuid.uuid4())
    _add(Tenant(id=tenant_id, name="École Anonymisation", slug=f"anon-{tenant_id[:8]}",
                type="school", country="GN", is_active=True, settings={}))
    return tenant_id


def _user(tenant_id) -> str:
    user_id = str(uuid.uuid4())
    _add(User(id=user_id, tenant_id=tenant_id, email=f"u.{user_id[:8]}@ecole.gn", username=f"u.{user_id[:8]}",
              first_name="Mariama", last_name="Sylla", password_hash="x", is_active=True))
    return user_id


def _student(tenant_id, **overrides) -> str:
    student_id = str(uuid.uuid4())
    values = {
        "registration_number": f"REG-{student_id[:8]}", "first_name": "Fatoumata", "last_name": "Diallo",
        "date_of_birth": date(2010, 5, 2), "gender": Gender.FEMALE, "status": StudentStatus.DROPPED_OUT,
        "email": f"f.{student_id[:8]}@example.gn", "phone": "+224611111111", "address": "Kaloum", "city": "Conakry",
        "parent_name": "Mariama Diallo", "parent_phone": "+224622222222", "parent_email": "mariama@example.gn",
        **overrides,
    }
    _add(Student(id=student_id, tenant_id=tenant_id, **values))
    return student_id


def _invoice(tenant_id, student_id, *, paid, status) -> str:
    invoice_id = str(uuid.uuid4())
    _add(Invoice(id=invoice_id, tenant_id=tenant_id, student_id=student_id, invoice_number=f"INV-{invoice_id[:8]}",
                 issue_date=date(2026, 1, 5), due_date=date(2026, 2, 5), subtotal=500, total_amount=500,
                 paid_amount=paid, status=status))
    return invoice_id


def _get(model, row_id):
    with SessionLocal() as db:
        return db.query(model).filter(model.id == row_id).first()


def _body(student_id, **overrides):
    return {"reason": "Demande écrite du représentant légal", "request_origin": "LEGAL_GUARDIAN",
            "registration_number": f"REG-{student_id[:8]}", **overrides}


def _anonymize(tenant_id, student_id, role="DIRECTOR", **body):
    return _call("POST", f"{BASE}{student_id}/anonymize/", tenant_id, role, json=_body(student_id, **body))


class TestNominal:
    def test_erases_identity_everywhere_and_keeps_finance(self):
        tenant_id = _tenant()
        parent_id = _user(tenant_id)
        card = f"SF-{uuid.uuid4().hex[:12]}"
        student_id = _student(tenant_id, card_uid=card)
        invoice_id = _invoice(tenant_id, student_id, paid=500, status=InvoiceStatus.PAID)
        payment_id, application_id, badge_id, event_id = (str(uuid.uuid4()) for _ in range(4))
        _add(
            Payment(id=payment_id, tenant_id=tenant_id, student_id=student_id, invoice_id=invoice_id, amount=500,
                    payment_date=date(2026, 1, 6), payment_method=PaymentMethod.CASH,
                    status=PaymentStatus.COMPLETED, reference=f"PAY-{payment_id[:8]}"),
            ParentStudent(id=str(uuid.uuid4()), tenant_id=tenant_id, parent_id=parent_id, student_id=student_id),
            IdBadge(id=badge_id, tenant_id=tenant_id, student_id=student_id, card_uid=card, status="ACTIVE"),
            NotificationEvent(id=event_id, tenant_id=tenant_id, student_id=student_id, event_type="absence_alert",
                              channel="whatsapp", recipient_phone="+2246*****22",
                              payload_json={"student": "Fatoumata Diallo"}, status="SENT"),
            AdmissionApplication(
                id=application_id, tenant_id=tenant_id, student_first_name="Fatoumata", student_last_name="Diallo",
                student_date_of_birth=datetime(2010, 5, 2), student_address="Kaloum", parent_first_name="Mariama",
                parent_last_name="Diallo", parent_email="mariama@example.gn", parent_phone="+224622222222",
                notes="Sœur de Binta", status=AdmissionStatus.CONVERTED_TO_STUDENT, converted_student_id=student_id),
        )

        preview = _call("GET", f"{BASE}{student_id}/anonymization-preview/", tenant_id)
        assert preview.status_code == 200, preview.text
        assert preview.json()["can_anonymize"] is True
        assert preview.json()["erased"] == {
            "photo": False, "admission_applications": 1, "badges": 1, "notification_events": 1, "parent_links": 1}
        assert preview.json()["kept"]["invoices"] == 1
        assert _get(Student, student_id).first_name == "Fatoumata"  # l'aperçu ne modifie rien

        resp = _anonymize(tenant_id, student_id)
        assert resp.status_code == 200, resp.text

        student = _get(Student, student_id)
        assert (student.first_name, student.last_name) == ("Élève", "Anonymisé")
        assert student.date_of_birth == date(2010, 1, 1)
        assert student.registration_number == f"REG-{student_id[:8]}"
        for column in ("email", "phone", "address", "city", "photo_url", "card_uid",
                       "parent_name", "parent_phone", "parent_email"):
            assert getattr(student, column) is None, column

        application = _get(AdmissionApplication, application_id)
        stored = " ".join(str(getattr(application, c.name)) for c in AdmissionApplication.__table__.columns)
        for secret in ("Fatoumata", "Diallo", "Mariama", "mariama@", "+224622222222", "Kaloum", "Binta", "2010"):
            assert secret not in stored, secret

        badge = _get(IdBadge, badge_id)
        assert badge.status == "REVOKED" and badge.card_uid != card
        event = _get(NotificationEvent, event_id)
        assert event.recipient_phone is None and event.payload_json is None and event.status == "SENT"
        with SessionLocal() as db:
            assert db.query(ParentStudent).filter(ParentStudent.student_id == student_id).count() == 0
            audit = db.query(AuditLog).filter(
                AuditLog.action == "RGPD_STUDENT_ANONYMIZE", AuditLog.resource_id == student_id).one()
            assert audit.details["request_origin"] == "LEGAL_GUARDIAN"
            assert "Diallo" not in str(audit.details) and "REG-" not in str(audit.details)
        parent = _get(User, parent_id)
        assert parent.first_name == "Mariama" and parent.is_active is True

        invoice, payment = _get(Invoice, invoice_id), _get(Payment, payment_id)
        assert (invoice.total_amount, invoice.paid_amount, invoice.status) == (
            Decimal("500"), Decimal("500"), InvoiceStatus.PAID)
        assert payment.amount == Decimal("500") and str(payment.student_id) == student_id

        again = _anonymize(tenant_id, student_id)
        assert again.status_code == 409

    def test_pending_reenrollment_request_is_covered(self):
        tenant_id = _tenant()
        student_id, application_id = _student(tenant_id), str(uuid.uuid4())
        _add(AdmissionApplication(
            id=application_id, tenant_id=tenant_id, student_first_name="Fatoumata", student_last_name="Diallo",
            parent_first_name="Mariama", parent_last_name="Diallo", parent_email="m@example.gn", parent_phone="+224",
            status=AdmissionStatus.SUBMITTED, documents={"type": "REINSCRIPTION", "student_id": student_id}))
        assert _anonymize(tenant_id, student_id).status_code == 200
        application = _get(AdmissionApplication, application_id)
        assert application.student_last_name == "Anonymisé"
        assert application.documents == {"type": "REINSCRIPTION"}


class TestRefusals:
    @pytest.mark.parametrize("status", [StudentStatus.ACTIVE, StudentStatus.SUSPENDED])
    def test_student_still_enrolled(self, status):
        tenant_id = _tenant()
        student_id = _student(tenant_id, status=status)
        assert _anonymize(tenant_id, student_id).status_code == 409
        assert _get(Student, student_id).first_name == "Fatoumata"

    def test_student_with_account(self):
        tenant_id = _tenant()
        student_id = _student(tenant_id, user_id=_user(tenant_id))
        assert _anonymize(tenant_id, student_id).status_code == 409
        assert _get(Student, student_id).first_name == "Fatoumata"

    def test_unpaid_balance_blocks_but_cancelled_invoice_does_not(self):
        tenant_id = _tenant()
        student_id = _student(tenant_id)
        _invoice(tenant_id, student_id, paid=0, status=InvoiceStatus.CANCELLED)
        invoice_id = _invoice(tenant_id, student_id, paid=200, status=InvoiceStatus.PARTIAL)
        resp = _anonymize(tenant_id, student_id)
        assert resp.status_code == 409 and "solde" in resp.text
        assert _get(Student, student_id).first_name == "Fatoumata"
        with SessionLocal() as db:
            db.query(Invoice).filter(Invoice.id == invoice_id).update({"status": InvoiceStatus.CANCELLED})
            db.commit()
        assert _anonymize(tenant_id, student_id).status_code == 200

    @pytest.mark.parametrize("body", [
        {"registration_number": "AUTRE"},
        {"reason": "Demande de la famille diallo"},
        {"reason": "x"},
        {"request_origin": "INCONNU"},
    ])
    def test_invalid_confirmation(self, body):
        tenant_id = _tenant()
        student_id = _student(tenant_id)
        assert _anonymize(tenant_id, student_id, **body).status_code == 422
        assert _get(Student, student_id).first_name == "Fatoumata"


class TestAccess:
    def _paths(self, student_id):
        return [("GET", f"{BASE}?q=Diallo", None), ("GET", f"{BASE}{student_id}/anonymization-preview/", None),
                ("POST", f"{BASE}{student_id}/anonymize/", _body(student_id))]

    def test_requires_authentication(self):
        for method, path, body in self._paths(str(uuid.uuid4())):
            assert client.request(method, path, json=body).status_code == 401, path

    @pytest.mark.parametrize("role", ["SCHOOL_ADMIN", "SECRETARY", "TEACHER", "PARENT", "STUDENT", "ACCOUNTANT"])
    def test_forbidden_without_rgpd_write(self, role):
        tenant_id = _tenant()
        student_id = _student(tenant_id)
        for method, path, body in self._paths(student_id):
            assert _call(method, path, tenant_id, role, json=body).status_code == 403, path
        assert _get(Student, student_id).first_name == "Fatoumata"

    def test_other_tenant_is_invisible(self):
        owner, stranger = _tenant(), _tenant()
        student_id = _student(owner)
        assert _call("GET", f"{BASE}?q=Diallo", stranger).json() == []
        assert _call("GET", f"{BASE}{student_id}/anonymization-preview/", stranger).status_code == 404
        assert _anonymize(stranger, student_id).status_code == 404
        assert _get(Student, student_id).first_name == "Fatoumata"

    def test_search_returns_only_accountless_students(self):
        tenant_id = _tenant()
        expected = _student(tenant_id)
        _student(tenant_id, user_id=_user(tenant_id))
        rows = _call("GET", f"{BASE}?q=diallo fatou", tenant_id).json()
        assert [r["id"] for r in rows] == [expected]
        assert "phone" not in rows[0] and "email" not in rows[0]
        assert _call("GET", f"{BASE}?q=%25%25", tenant_id).json() == []  # « % » n'est pas un joker


class TestFiles:
    @staticmethod
    def _stored(owner_prefix) -> str:
        key = f"{owner_prefix}/{uuid.uuid4()}.png"
        storage_client.upload_file(io.BytesIO(b"photo"), key, "image/png")
        return key

    def test_photo_and_admission_documents_are_deleted(self):
        tenant_id = _tenant()
        photo = self._stored(_user(tenant_id))
        document = self._stored(f"admissions/{tenant_id}")
        student_id = _student(tenant_id, photo_url=storage_client.get_presigned_url(photo))
        _add(AdmissionApplication(
            id=str(uuid.uuid4()), tenant_id=tenant_id, student_first_name="F", student_last_name="D",
            parent_first_name="M", parent_last_name="D", parent_email="m@example.gn", parent_phone="1",
            status=AdmissionStatus.CONVERTED_TO_STUDENT, converted_student_id=student_id,
            documents=[{"key": document, "filename": "acte-diallo.png"}]))
        resp = _anonymize(tenant_id, student_id)
        assert resp.status_code == 200 and resp.json()["files_to_check"] == 0, resp.text
        assert not storage_client.exists(photo) and not storage_client.exists(document)

    def test_forged_references_never_delete_foreign_files(self):
        """photo_url et documents sont saisis librement : ils ne doivent pas désigner le fichier d'une autre école."""
        tenant_id, other = _tenant(), _tenant()
        photo = self._stored(_user(other))
        document = self._stored(f"admissions/{other}")
        student_id = _student(tenant_id, photo_url=storage_client.get_presigned_url(photo))
        _add(AdmissionApplication(
            id=str(uuid.uuid4()), tenant_id=tenant_id, student_first_name="F", student_last_name="D",
            parent_first_name="M", parent_last_name="D", parent_email="m@example.gn", parent_phone="1",
            status=AdmissionStatus.CONVERTED_TO_STUDENT, converted_student_id=student_id,
            documents=[{"key": document}, {"key": f"admissions/{tenant_id}/../{other}/x.png"}]))
        resp = _anonymize(tenant_id, student_id)
        assert resp.status_code == 200 and resp.json()["files_to_check"] == 3, resp.text
        assert storage_client.exists(photo) and storage_client.exists(document)
        assert _get(Student, student_id).photo_url is None

    def test_photo_shared_with_another_student_is_kept(self):
        tenant_id = _tenant()
        photo = self._stored(_user(tenant_id))
        url = storage_client.get_presigned_url(photo)
        student_id = _student(tenant_id, photo_url=url)
        _student(tenant_id, photo_url=url)
        assert _anonymize(tenant_id, student_id).json()["files_to_check"] == 1
        assert storage_client.exists(photo)

    def test_storage_failure_cancels_everything(self, monkeypatch):
        tenant_id = _tenant()
        photo = self._stored(_user(tenant_id))
        student_id = _student(tenant_id, photo_url=storage_client.get_presigned_url(photo))

        def _down(_key):
            raise ConnectionError("stockage arrêté")

        monkeypatch.setattr(storage_client, "delete_file", _down)
        assert _anonymize(tenant_id, student_id).status_code == 503
        student = _get(Student, student_id)
        assert student.first_name == "Fatoumata" and student.photo_url and student.parent_name == "Mariama Diallo"
        with SessionLocal() as db:
            assert db.query(AuditLog).filter(AuditLog.resource_id == student_id).count() == 0


class TestStudentWithAccount:
    def test_photo_card_and_birth_date_are_erased_too(self):
        """Avant ce correctif, le parcours « compte » laissait la photo, la carte et la date de naissance."""
        tenant_id = _tenant()
        user_id = _user(tenant_id)
        photo = TestFiles._stored(user_id)
        student_id = _student(tenant_id, user_id=user_id, card_uid=f"SF-{uuid.uuid4().hex[:12]}",
                              photo_url=storage_client.get_presigned_url(photo))
        resp = _call("POST", f"/api/v1/rgpd/direct-delete/{user_id}/", tenant_id)
        assert resp.status_code == 200, resp.text
        student = _get(Student, student_id)
        assert student.photo_url is None and student.card_uid is None
        assert student.date_of_birth == date(2010, 1, 1)
        assert not storage_client.exists(photo)
