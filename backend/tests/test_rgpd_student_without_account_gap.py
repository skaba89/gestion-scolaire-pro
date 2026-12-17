"""F16 (gouvernance des données) — lacune RGPD « élève sans compte ».

Constat (lecture de app/api/v1/endpoints/core/rgpd.py et
app/crud/student.py, confirmé par exécution réelle sur PostgreSQL 16) : la
seule voie d'anonymisation existante (``_anonymize_user``, utilisée par
``/rgpd/direct-delete/{user_id}/`` et par le traitement d'une demande de
suppression) part toujours d'un ``User``. Elle n'atteint la ligne
``students`` que si celle-ci a un ``user_id`` renseigné, ou un ``email``
qui correspond à un compte existant (voir ``_related_student_ids``).

Or beaucoup d'élèves — en particulier des mineurs — sont créés par le
secrétariat SANS compte portail (pas de ``user_id``, souvent pas
d'``email``). Pour un tel élève qui quitte l'établissement :

- ``DELETE /students/{id}/`` (``crud.student.delete_student``) refuse tout
  élève ayant un historique scolaire ou financier
  (``StudentHasProtectedHistory``) — volontaire et correct ;
- aucune route ni aucun service n'anonymise l'élève à partir de son
  ``student_id``.

Ce fichier :

1. prouve que le refus de suppression physique protège bien l'historique
   financier (test qui passe) ;
2. prouve que l'anonymisation existante (élève AVEC compte) conserve
   factures et paiements intacts tout en effaçant l'identité (test qui
   passe — garantie d'intégrité financière à ne pas régresser) ;
3. décrit le comportement attendu pour l'élève SANS compte, marqué
   ``xfail(strict=True)`` : la lacune n'est PAS corrigée. Dès qu'un service
   ``crud.student.anonymize_student(db, student_id, tenant_id)`` existera et
   satisfera ce contrat, le test passera, ``strict`` le fera échouer
   (XPASS) et obligera à retirer le marqueur. Le correctif touche des
   données de mineurs, la finance et un nouvel endpoint : il attend l'accord
   du propriétaire (plan dans DATA_QUALITY_REPORT.md).
"""
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.api.v1.endpoints.core.rgpd import _anonymize_user
from app.core.database import SessionLocal, engine
from app.crud import student as crud_student
from app.models.user import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="Requires real PostgreSQL tables"
)

GAP_REASON = (
    "Lacune RGPD F16 non corrigée : aucun service ni aucune route n'anonymise "
    "un élève sans compte utilisateur (user_id NULL) à partir de son "
    "student_id ; correctif soumis à l'accord du propriétaire "
    "(données de mineurs, finance, nouvel endpoint) — voir DATA_QUALITY_REPORT.md"
)


def _uuid():
    return str(uuid4())


def _insert_student_with_history(conn, tenant_id, *, user_id=None, suffix="01"):
    """Insert a student who left the school, with an invoice and a payment."""
    student_id, invoice_id, payment_id = _uuid(), _uuid(), _uuid()
    conn.execute(text("""
        INSERT INTO students (id, tenant_id, user_id, registration_number, first_name, last_name,
                               date_of_birth, gender, status, email, phone, address, city,
                               parent_name, parent_phone, parent_email,
                               created_at, updated_at)
        VALUES (:sid, :tid, :uid, :reg, 'Ibrahima', 'Camara', '2010-05-02', 'MALE',
                'DROPPED_OUT', :email, '+224611112222', 'Rue 12', 'Conakry',
                'Aissatou Camara', '+224622223333', 'aissatou.camara@example.gn',
                now(), now())
    """), {
        "sid": student_id, "tid": tenant_id, "uid": user_id,
        "reg": f"REG-DEPARTED-{suffix}",
        "email": f"ibrahima.camara.{suffix}.{student_id[:8]}@example.gn",
    })
    conn.execute(text("""
        INSERT INTO invoices (id, tenant_id, student_id, invoice_number, total_amount,
                               subtotal, paid_amount, status, issue_date, due_date,
                               created_at, updated_at)
        VALUES (:iid, :tid, :sid, :num, 500, 500, 200, 'PARTIAL', now(), now(), now(), now())
    """), {"iid": invoice_id, "tid": tenant_id, "sid": student_id,
           "num": f"INV-DEPARTED-{suffix}-{invoice_id[:8]}"})
    conn.execute(text("""
        INSERT INTO payments (id, tenant_id, student_id, invoice_id, amount, currency,
                               payment_date, payment_method, status, reference,
                               created_at, updated_at)
        VALUES (:pid, :tid, :sid, :iid, 200, 'GNF', now(), 'MOBILE_MONEY', 'COMPLETED',
                :ref, now(), now())
    """), {"pid": payment_id, "tid": tenant_id, "sid": student_id, "iid": invoice_id,
           "ref": f"PAY-DEPARTED-{suffix}-{payment_id[:8]}"})
    return student_id, invoice_id, payment_id


def _financial_snapshot(student_id):
    with engine.begin() as conn:
        invoices = conn.execute(text("""
            SELECT id, invoice_number, total_amount, subtotal, paid_amount, status, student_id
            FROM invoices WHERE student_id = :sid ORDER BY id
        """), {"sid": student_id}).mappings().all()
        payments = conn.execute(text("""
            SELECT id, invoice_id, amount, currency, status, reference, student_id
            FROM payments WHERE student_id = :sid ORDER BY id
        """), {"sid": student_id}).mappings().all()
    return [dict(r) for r in invoices], [dict(r) for r in payments]


def _student_pii(student_id):
    with engine.begin() as conn:
        return dict(conn.execute(text("""
            SELECT first_name, last_name, email, phone, address, city,
                   parent_name, parent_phone, parent_email, user_id
            FROM students WHERE id = :sid
        """), {"sid": student_id}).mappings().first())


@pytest.fixture
def tenant():
    tenant_id = _uuid()
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO tenants (id, name, slug, type, country, is_active, settings, created_at, updated_at)
            VALUES (:tid, 'École F16 Test', :slug, 'school', 'GN', true, '{}', now(), now())
        """), {"tid": tenant_id, "slug": f"f16-{tenant_id[:8]}"})
    yield tenant_id
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM payments WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM invoices WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM students WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM profiles WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM users WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


@pytest.fixture
def departing_student_with_history(tenant):
    """A student who left the school, never had a portal account, and has
    real financial history (so the hard-delete path must refuse them)."""
    with engine.begin() as conn:
        student_id, _, _ = _insert_student_with_history(conn, tenant)
    return tenant, student_id


class TestHardDeleteProtectsFinancialHistory:
    def test_hard_delete_refuses_student_with_financial_history(self, departing_student_with_history):
        tenant_id, student_id = departing_student_with_history
        invoices_before, payments_before = _financial_snapshot(student_id)

        with SessionLocal() as db:
            with pytest.raises(crud_student.StudentHasProtectedHistory):
                crud_student.delete_student(db, student_id, tenant_id)

        assert _financial_snapshot(student_id) == (invoices_before, payments_before)
        assert len(invoices_before) == 1 and len(payments_before) == 1


class TestExistingAnonymizationKeepsFinancialRecords:
    def test_anonymizing_student_account_keeps_invoices_and_payments_intact(self, tenant):
        """Élève AVEC compte : l'anonymisation existante efface l'identité de la
        ligne students mais ne supprime ni ne modifie aucune facture ni aucun
        paiement (obligation légale de conservation comptable)."""
        user_id = _uuid()
        with SessionLocal() as db:
            db.add(User(
                id=user_id, tenant_id=tenant,
                email=f"eleve.{user_id[:8]}@example.gn", username=f"eleve.{user_id[:8]}",
                first_name="Ibrahima", last_name="Camara", password_hash="x", is_active=True,
            ))
            db.commit()
        with engine.begin() as conn:
            student_id, invoice_id, payment_id = _insert_student_with_history(
                conn, tenant, user_id=user_id, suffix="ACC",
            )
        invoices_before, payments_before = _financial_snapshot(student_id)

        with SessionLocal() as db:
            user = db.query(User).filter(User.id == user_id).one()
            _anonymize_user(db, user)
            db.commit()

        pii = _student_pii(student_id)
        assert pii["first_name"] == "Élève"
        assert pii["last_name"] == "Anonymisé"
        for column in ("email", "phone", "address", "city",
                       "parent_name", "parent_phone", "parent_email"):
            assert pii[column] is None, column

        invoices_after, payments_after = _financial_snapshot(student_id)
        assert invoices_after == invoices_before
        assert payments_after == payments_before
        assert [str(i["id"]) for i in invoices_after] == [invoice_id]
        assert [str(p["id"]) for p in payments_after] == [payment_id]
        assert invoices_after[0]["total_amount"] == Decimal("500")
        assert invoices_after[0]["paid_amount"] == Decimal("200")
        assert payments_after[0]["amount"] == Decimal("200")


class TestAccountlessStudentAnonymizationGap:
    @pytest.mark.xfail(strict=True, raises=AttributeError, reason=GAP_REASON)
    def test_accountless_student_can_be_anonymized_keeping_financial_records(
        self, departing_student_with_history
    ):
        """Contrat attendu (non implémenté) : un élève sans compte, avec
        historique financier, peut être anonymisé à partir de son student_id ;
        son identité et celle de ses parents sont effacées, ses factures et
        paiements restent intacts et rattachés."""
        tenant_id, student_id = departing_student_with_history
        assert _student_pii(student_id)["user_id"] is None
        invoices_before, payments_before = _financial_snapshot(student_id)

        # AttributeError tant que le service n'existe pas : c'est la lacune.
        anonymize_student = getattr(crud_student, "anonymize_student")
        with SessionLocal() as db:
            anonymize_student(db, student_id, tenant_id)
            db.commit()

        pii = _student_pii(student_id)
        assert pii["first_name"] != "Ibrahima"
        assert pii["last_name"] != "Camara"
        for column in ("email", "phone", "address", "city",
                       "parent_name", "parent_phone", "parent_email"):
            assert pii[column] is None, column
        assert _financial_snapshot(student_id) == (invoices_before, payments_before)
