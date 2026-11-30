"""Régression : un import CSV rejoué ne crée jamais de doublon (LOT-01).

- IMPORT-DUP-01 : réimporter un fichier recréait chaque élève sous un nouveau
  matricule.
- IMPORT-DOB-01 : « ignorer les erreurs » inventait la date 2000-01-01.
- IMPORT-LIMIT-01 : les routes de confirmation ne limitaient pas la taille.
- IMPORT-REPLAY-01 : un job rejoué (worker tué après le commit, ou repli en
  ligne alors que la file l'avait reçu) réécrivait le fichier.
- JOB-SCOPE-01 : le suivi d'import exposait d'autres types de jobs.
"""
import asyncio
import io
import threading
import uuid

import pytest
from conftest import get_test_client

from test_import_email_validation import (  # noqa: F401 — fixtures autouse
    STUDENT,
    _admin_headers,
    _clear_overrides,
    _confirm,
    _force_sync_fallback,
    _make_pro_tenant,
    postgres_only,
)

client = get_test_client()

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import create_access_token, get_current_user  # noqa: E402
from app.main import app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.student import Student  # noqa: E402
from app.models.user import User  # noqa: E402
from app.workers.tasks import (  # noqa: E402
    _job_started, import_parents_job, import_students_job, import_teachers_job,
)

JOB_ARGS = {"skip_errors": False, "user_id": "u1", "filename": "x.csv"}


def _students(tenant_id: str) -> list[Student]:
    with SessionLocal() as db:
        return db.query(Student).filter(Student.tenant_id == tenant_id).all()


def _as_role(tenant_id: str, role: str) -> dict:
    user = {"id": str(uuid.uuid4()), "roles": [role], "tenant_id": tenant_id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    token = create_access_token({"sub": user["id"], "tenant_id": tenant_id, "roles": user["roles"]})
    return {"Authorization": f"Bearer {token}"}


@postgres_only
class TestReimportDoesNotDuplicate:
    def test_same_file_twice(self):
        tenant_id = _make_pro_tenant()
        headers = _admin_headers(tenant_id)
        rows = [{**STUDENT, "matricule": "ETU001"}, {**STUDENT, "prenom": "Alpha", "matricule": "ETU002"}]

        assert _confirm("students", rows, headers)["created"] == 2
        again = _confirm("students", rows, headers)

        assert (again["created"], again["skipped"]) == (0, 2)
        assert all("Matricule déjà utilisé" in e["error"] for e in again["errors"])
        assert sorted(s.registration_number for s in _students(tenant_id)) == ["ETU001", "ETU002"]

    def test_same_number_twice_in_one_file(self):
        tenant_id = _make_pro_tenant()
        rows = [{**STUDENT, "matricule": "X1"}, {**STUDENT, "prenom": "Alpha", "matricule": "X1"}]

        result = _confirm("students", rows, _admin_headers(tenant_id))

        assert (result["created"], result["skipped"]) == (1, 1)

    def test_same_file_twice_without_registration_number(self):
        tenant_id = _make_pro_tenant()
        headers = _admin_headers(tenant_id)

        assert _confirm("students", [STUDENT], headers)["created"] == 1
        again = _confirm("students", [{**STUDENT, "prenom": " MARIAMA "}], headers)

        assert (again["created"], again["skipped"]) == (0, 1)
        assert "matricule" in again["errors"][0]["error"]

    def test_homonym_with_its_own_number_is_accepted(self):
        tenant_id = _make_pro_tenant()
        headers = _admin_headers(tenant_id)
        _confirm("students", [STUDENT], headers)

        assert _confirm("students", [{**STUDENT, "matricule": "HOMO-1"}], headers)["created"] == 1

    def test_same_identity_in_another_school_is_accepted(self):
        first, second = _make_pro_tenant(), _make_pro_tenant()
        assert _confirm("students", [STUDENT], _admin_headers(first))["created"] == 1
        assert _confirm("students", [STUDENT], _admin_headers(second))["created"] == 1

    def test_concurrent_imports_of_the_same_file(self):
        """Deux imports simultanés sans matricule : un seul élève."""
        from app.core.database import worker_db_session
        from app.services.student_import import run_student_import

        tenant_id = _make_pro_tenant()
        barrier = threading.Barrier(2)
        created, errors = [], []

        def _run():
            try:
                with worker_db_session(tenant_id) as db:
                    barrier.wait(timeout=10)
                    created.append(run_student_import(
                        db, tenant_id, list(STUDENT), [STUDENT],
                        skip_errors=False, default_academic_year="",
                    )["created"])
            except Exception as exc:  # remonté au test, jamais avalé
                errors.append(exc)

        threads = [threading.Thread(target=_run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not errors
        assert sorted(created) == [0, 1]
        assert len(_students(tenant_id)) == 1


@postgres_only
class TestNoInventedData:
    @pytest.mark.parametrize("value", ["31/02/2005", ""])
    def test_bad_birth_date_is_skipped_never_invented(self, value):
        from app.services.student_import import run_student_import

        tenant_id = _make_pro_tenant()
        rows = [{**STUDENT, "matricule": "D1", "date_naissance": value}, {**STUDENT, "matricule": "D2"}]
        with SessionLocal() as db:
            outcome = run_student_import(
                db, tenant_id, list(STUDENT), rows, skip_errors=True, default_academic_year="",
            )
            db.commit()

        assert (outcome["created"], outcome["skipped"]) == (1, 1)
        assert [s.registration_number for s in _students(tenant_id)] == ["D2"]

    def test_short_row_is_reported_clearly(self):
        tenant_id = _make_pro_tenant()
        resp = client.post(
            "/api/v1/import/students/preview/",
            files={"file": ("s.csv", io.BytesIO(b"prenom;nom;date_naissance\nAwa\n"), "text/csv")},
            headers=_admin_headers(tenant_id),
        )
        assert resp.status_code == 200, resp.text


@postgres_only
class TestFileValidation:
    @pytest.mark.parametrize("kind", ["students", "parents", "teachers"])
    @pytest.mark.parametrize("content", [b"a" * (5 * 1024 * 1024 + 1), b""], ids=["too-big", "empty"])
    def test_confirm_refuses_the_file(self, kind, content):
        tenant_id = _make_pro_tenant()
        resp = client.post(
            f"/api/v1/import/{kind}/confirm/",
            files={"file": ("f.csv", io.BytesIO(content), "text/csv")},
            headers=_admin_headers(tenant_id),
        )
        assert resp.status_code == 400, resp.text
        with SessionLocal() as db:
            assert db.query(Job).filter(Job.tenant_id == tenant_id).count() == 0


JOBS = [
    ("import_students", import_students_job, "app.services.student_import.run_student_import",
     {"created": 1, "skipped": 0, "error_rows": []}, {"default_academic_year": ""}),
    ("import_teachers", import_teachers_job, "app.services.teacher_import.run_teacher_import",
     {"created": 1, "skipped": 0, "error_rows": []}, {}),
    ("import_parents", import_parents_job, "app.services.parent_import.run_parent_import",
     {"created_parents": 1, "reused_parents": 0, "created_links": 0, "skipped_links": 0,
      "skipped_rows": 0, "error_rows": []}, {}),
]


@postgres_only
class TestJobRunsOnce:
    @pytest.mark.parametrize("job_type,task,service,outcome,extra", JOBS, ids=[j[0] for j in JOBS])
    def test_replayed_job_writes_nothing(self, monkeypatch, job_type, task, service, outcome, extra):
        calls = []
        monkeypatch.setattr(service, lambda *a, **k: calls.append(1) or outcome)
        tenant_id = _make_pro_tenant()
        job_id = _job_started(job_type, tenant_id, {})
        args = dict(job_id=job_id, tenant_id=tenant_id, headers=[], rows=[], **JOB_ARGS, **extra)

        asyncio.run(task({}, **args))
        asyncio.run(task({}, **args))

        assert len(calls) == 1
        with SessionLocal() as db:
            assert db.query(Job).filter(Job.id == job_id).one().status == "SUCCESS"
            assert db.query(AuditLog).filter(AuditLog.tenant_id == tenant_id).count() == 1

    def test_status_is_committed_with_the_data(self, monkeypatch):
        """Worker tué avant le commit : ni élèves ni statut, le rejeu repart de zéro."""
        from app.services import student_import

        tenant_id = _make_pro_tenant()
        job_id = _job_started("import_students", tenant_id, {})
        args = dict(job_id=job_id, tenant_id=tenant_id, headers=list(STUDENT), rows=[STUDENT],
                    default_academic_year="", **JOB_ARGS)
        real = student_import.run_student_import

        class Killed(BaseException):
            pass

        def _killed(*a, **k):
            real(*a, **k)
            raise Killed

        monkeypatch.setattr(student_import, "run_student_import", _killed)
        with pytest.raises(Killed):
            asyncio.run(import_students_job({}, **args))
        assert _students(tenant_id) == []

        monkeypatch.setattr(student_import, "run_student_import", real)
        assert asyncio.run(import_students_job({}, **args))["created"] == 1
        assert len(_students(tenant_id)) == 1

    @pytest.mark.parametrize("job_type,task,service,outcome,extra", JOBS, ids=[j[0] for j in JOBS])
    def test_finalisation_shares_the_data_transaction(self, monkeypatch, job_type, task, service, outcome, extra):
        """Le statut SUCCESS ne doit pas dépendre d'une seconde transaction."""
        from app.workers import tasks

        monkeypatch.setattr(service, lambda *a, **k: outcome)

        def _crash(*a, **k):
            raise AssertionError("statut écrit hors de la transaction d'import")

        monkeypatch.setattr(tasks, "_job_finished", _crash)
        tenant_id = _make_pro_tenant()
        job_id = _job_started(job_type, tenant_id, {})
        asyncio.run(task({}, job_id=job_id, tenant_id=tenant_id, headers=[], rows=[], **JOB_ARGS, **extra))
        with SessionLocal() as db:
            assert db.query(Job).filter(Job.id == job_id).one().status == "SUCCESS"

    @pytest.mark.parametrize("kind", ["students", "parents", "teachers"])
    def test_inline_fallback_skips_a_job_the_worker_already_did(self, monkeypatch, kind):
        """Redis a reçu le job, mais l'accusé s'est perdu : pas de 2e exécution."""
        from app.api.v1.endpoints.core import imports as imports_module

        async def _lost_ack(*args, job_id, **kwargs):
            with SessionLocal() as db:
                db.query(Job).filter(Job.id == job_id).update({"status": "SUCCESS", "result": {"created": 7}})
                db.commit()
            return None

        def _boom(*a, **k):
            raise AssertionError("import exécuté deux fois")

        monkeypatch.setattr(imports_module, "enqueue_job", _lost_ack)
        monkeypatch.setattr(imports_module, f"run_{kind[:-1]}_import", _boom)
        tenant_id = _make_pro_tenant()

        assert _confirm(kind, [STUDENT], _admin_headers(tenant_id)) == {"created": 7}

    def test_inline_fallback_does_not_wait_for_a_running_worker(self, monkeypatch):
        from app.api.v1.endpoints.core import imports as imports_module

        tenant_id = _make_pro_tenant()
        holder = SessionLocal()

        async def _lost_ack(*args, job_id, **kwargs):
            holder.query(Job).filter(Job.id == job_id).with_for_update().one()
            return None

        monkeypatch.setattr(imports_module, "enqueue_job", _lost_ack)
        try:
            resp = client.post(
                "/api/v1/import/students/confirm/",
                files={"file": ("s.csv", io.BytesIO(b"prenom;nom;date_naissance\nAwa;Bah;2010-01-01\n"), "text/csv")},
                headers=_admin_headers(tenant_id),
            )
        finally:
            holder.rollback()
            holder.close()
        assert resp.status_code == 200, resp.text
        assert _students(tenant_id) == []


@postgres_only
class TestImportJobScope:
    @pytest.mark.parametrize("job_type", ["send_welcome_email", "generate_report_cards_batch"])
    def test_other_job_types_are_hidden(self, job_type):
        tenant_id = _make_pro_tenant()
        job_id = _job_started(job_type, tenant_id, {})
        assert client.get(f"/api/v1/import/jobs/{job_id}/", headers=_admin_headers(tenant_id)).status_code == 404

    @pytest.mark.parametrize("job_type", ["send_password_reset_email", "import_students"])
    def test_platform_jobs_are_hidden(self, job_type):
        tenant_id = _make_pro_tenant()
        job_id = _job_started(job_type, None, {})
        assert client.get(f"/api/v1/import/jobs/{job_id}/", headers=_admin_headers(tenant_id)).status_code == 404

    @pytest.mark.parametrize("job_type", ["import_parents", "import_teachers"])
    def test_account_imports_need_users_write(self, job_type):
        tenant_id = _make_pro_tenant()
        job_id = _job_started(job_type, tenant_id, {})
        url = f"/api/v1/import/jobs/{job_id}/"
        assert client.get(url, headers=_as_role(tenant_id, "SECRETARY")).status_code == 404
        assert client.get(url, headers=_admin_headers(tenant_id)).status_code == 200

    def test_student_import_is_visible_to_its_school_staff_only(self):
        tenant_id = _make_pro_tenant()
        job_id = _job_started("import_students", tenant_id, {})
        url = f"/api/v1/import/jobs/{job_id}/"
        assert client.get(url, headers=_as_role(tenant_id, "SECRETARY")).status_code == 200
        assert client.get(url, headers=_as_role(tenant_id, "PARENT")).status_code == 403
        assert client.get(url, headers=_admin_headers(_make_pro_tenant())).status_code == 404

    def test_anonymous_caller_is_refused(self):
        assert client.get(f"/api/v1/import/jobs/{uuid.uuid4()}/").status_code == 401

    def test_malformed_id_is_not_found(self):
        tenant_id = _make_pro_tenant()
        assert client.get("/api/v1/import/jobs/abc/", headers=_admin_headers(tenant_id)).status_code == 404


@pytest.fixture
def restricted_db(monkeypatch):
    """Le worker sous un rôle NOBYPASSRLS, comme en production."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker

    from app.core import database as db_module
    from app.core.database import engine

    role, password = "test_import_idempotence_role", "test-only-import-password"  # base jetable uniquement
    with engine.begin() as conn:
        conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        conn.execute(text(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f'GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO "{role}"'))
    restricted = create_engine(make_url(engine.url).set(username=role, password=password))
    monkeypatch.setattr(db_module, "SessionLocal", sessionmaker(bind=restricted, autocommit=False, autoflush=False))
    yield
    restricted.dispose()
    with engine.begin() as conn:
        conn.execute(text(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM "{role}"'))
        conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


@postgres_only
class TestUnderRestrictedRole:
    def test_job_imports_once_and_records_its_status(self, restricted_db):
        tenant_id = _make_pro_tenant()
        job_id = _job_started("import_students", tenant_id, {})
        args = dict(job_id=job_id, tenant_id=tenant_id, headers=list(STUDENT), rows=[STUDENT],
                    default_academic_year="", **JOB_ARGS)
        assert asyncio.run(import_students_job({}, **args))["created"] == 1
        assert asyncio.run(import_students_job({}, **args)).get("already_handled") is True
        assert len(_students(tenant_id)) == 1
        with SessionLocal() as db:
            assert db.query(Job).filter(Job.id == job_id).one().status == "SUCCESS"

    def test_job_of_another_school_cannot_be_claimed(self, restricted_db):
        owner, other = _make_pro_tenant(), _make_pro_tenant()
        job_id = _job_started("import_students", owner, {})
        result = asyncio.run(import_students_job(
            {}, job_id=job_id, tenant_id=other, headers=list(STUDENT), rows=[STUDENT],
            default_academic_year="", **JOB_ARGS))
        assert result.get("already_handled") is True
        assert _students(other) == [] and _students(owner) == []


@postgres_only
class TestAccountImportsReplay:
    def test_teachers_and_parents_reimport_stays_stable(self):
        tenant_id = _make_pro_tenant()
        headers = _admin_headers(tenant_id)
        s = uuid.uuid4().hex[:6]
        _confirm("students", [{**STUDENT, "matricule": "K1"}], headers)
        teachers = [{"prenom": "Awa", "nom": "Bah", "email": f"t.{s}@example.com"}]
        parents = [{"prenom": "Sekou", "nom": "Bah", "email": f"p.{s}@example.com", "matricule_eleve": "K1"}]
        for _ in range(2):
            _confirm("teachers", teachers, headers)
            _confirm("parents", parents, headers)
        with SessionLocal() as db:
            assert db.query(User).filter(User.tenant_id == tenant_id).count() == 2
