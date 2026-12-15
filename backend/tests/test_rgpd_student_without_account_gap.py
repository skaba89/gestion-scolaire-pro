"""F16 (gouvernance des données) — preuve réelle d'une lacune RGPD.

Constat (lecture de app/api/v1/endpoints/core/rgpd.py et
app/crud/student.py, confirmé ici par une exécution réelle sur PostgreSQL
16) : la seule voie d'anonymisation existante (``_anonymize_user``,
utilisée par ``/rgpd/direct-delete/{user_id}/`` et le traitement d'une
demande de suppression) part toujours d'un ``User``. Elle n'atteint la
ligne ``students`` que si celle-ci a un ``user_id`` renseigné, ou un
``email`` qui correspond à un compte existant (voir
``_related_student_ids``).

Or un très grand nombre d'élèves — en particulier des mineurs — sont créés
par le secrétariat SANS jamais avoir de compte portail (pas de
``user_id``, pas d'``email``). Pour un élève qui quitte l'établissement
dans ce cas (le plus courant), il n'existe AUCUNE route qui anonymise ses
données personnelles :

- ``DELETE /students/{id}/`` (``crud.student.delete_student``) refuse tout
  élève ayant un historique scolaire ou financier (``StudentHasProtectedHistory``)
  — ce qui est volontaire et correct pour ne jamais perdre les notes/
  factures, mais ne laisse alors aucune alternative d'anonymisation.
- ``/rgpd/direct-delete/{user_id}/`` exige un ``user_id`` : il n'y a pas de
  route équivalente prenant un ``student_id``.

Ce test le prouve avec une vraie base PostgreSQL 16 migrée (pas de mock) :
un élève avec historique financier, sans compte, reste avec son
nom/email/téléphone/adresse intacts après la seule tentative de
suppression disponible, et aucune route d'anonymisation ciblée n'existe.
"""
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.database import SessionLocal, engine
from app.crud import student as crud_student

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="Requires real PostgreSQL tables"
)


def _uuid():
    return str(uuid4())


@pytest.fixture
def departing_student_with_history():
    """A student who left the school, never had a portal account, and has
    real financial history (so the hard-delete path must refuse them)."""
    tenant_id, student_id, invoice_id = _uuid(), _uuid(), _uuid()
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO tenants (id, name, slug, type, country, is_active, settings, created_at, updated_at)
            VALUES (:tid, 'École F16 Test', :slug, 'school', 'GN', true, '{}', now(), now())
        """), {"tid": tenant_id, "slug": f"f16-{tenant_id[:8]}"})
        conn.execute(text("""
            INSERT INTO students (id, tenant_id, registration_number, first_name, last_name,
                                   date_of_birth, gender, status, email, phone, address, city,
                                   created_at, updated_at)
            VALUES (:sid, :tid, 'REG-DEPARTED-01', 'Ibrahima', 'Camara', '2007-05-02', 'MALE',
                    'DROPPED_OUT', 'ibrahima.camara@example.gn', '+224611112222', 'Rue 12',
                    'Conakry', now(), now())
        """), {"sid": student_id, "tid": tenant_id})
        conn.execute(text("""
            INSERT INTO invoices (id, tenant_id, student_id, invoice_number, total_amount,
                                   subtotal, paid_amount, status, issue_date, due_date,
                                   created_at, updated_at)
            VALUES (:iid, :tid, :sid, 'INV-DEPARTED-01', 500, 500, 200, 'PARTIAL', now(), now(), now(), now())
        """), {"iid": invoice_id, "tid": tenant_id, "sid": student_id})
    yield tenant_id, student_id
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM invoices WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM students WHERE tenant_id = :tid"), {"tid": tenant_id})
        conn.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


class TestNoAnonymizationRouteForAccountlessStudent:
    def test_hard_delete_refuses_student_with_financial_history(self, departing_student_with_history):
        tenant_id, student_id = departing_student_with_history
        with SessionLocal() as db:
            with pytest.raises(crud_student.StudentHasProtectedHistory):
                crud_student.delete_student(db, student_id, tenant_id)

    def test_pii_is_still_fully_readable_after_the_only_available_attempt(
        self, departing_student_with_history
    ):
        """This is the gap: after the one deletion path refuses (correctly,
        to protect financial history), the student's own PII is left
        completely untouched — no anonymization route exists to call
        instead, because every RGPD anonymization endpoint keys off a
        User.id that this (realistic, accountless) student never had."""
        tenant_id, student_id = departing_student_with_history
        with SessionLocal() as db:
            with pytest.raises(crud_student.StudentHasProtectedHistory):
                crud_student.delete_student(db, student_id, tenant_id)

        with engine.begin() as conn:
            row = conn.execute(text("""
                SELECT first_name, last_name, email, phone, address, city, user_id
                FROM students WHERE id = :sid
            """), {"sid": student_id}).mappings().first()

        assert row["first_name"] == "Ibrahima"
        assert row["last_name"] == "Camara"
        assert row["email"] == "ibrahima.camara@example.gn"
        assert row["phone"] == "+224611112222"
        assert row["address"] == "Rue 12"
        # Confirms this is exactly the realistic case the RGPD anonymization
        # code cannot reach: no linked portal account at all.
        assert row["user_id"] is None
