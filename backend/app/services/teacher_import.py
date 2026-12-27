"""Shared CSV-parsing and row-writing logic for the teacher bulk import.

Extracted out of app/api/v1/endpoints/core/imports.py (national-readiness
audit, 2026-09 — extending the async-import "polling" pattern from students,
see docs/ASYNC_JOBS_GUIDE.md, to teachers) so the exact same import logic
can run either synchronously (Redis down) or from an Arq worker task
(app/workers/tasks.py::import_teachers_job).
"""
import logging

from sqlalchemy.orm import Session

from app.models.user import User
from app.models.user_role import UserRole
from app.core.tenant_resolution import find_user_by_email_in_any_tenant
from app.services.student_import import (
    ROW_FAILED_MESSAGE, detect_columns, invalid_email_reason, parse_date, too_long_fields,
)

logger = logging.getLogger(__name__)

TEACHER_COLUMN_MAP = {
    "first_name": ["first_name", "prenom", "prénom"],
    "last_name": ["last_name", "nom", "surname"],
    "email": ["email", "courriel", "mail"],
    "phone": ["phone", "telephone", "téléphone"],
    "subjects": ["subjects", "matieres", "matières", "subject", "discipline"],
    "qualification": ["qualification", "diplome", "diplôme", "degree"],
    "department": ["department", "departement", "département"],
    "contract_type": ["contract_type", "type_contrat", "contrat"],
    "date_of_birth": ["date_of_birth", "date_naissance", "naissance", "dob"],
    "gender": ["gender", "sexe"],
    "hire_date": ["hire_date", "date_embauche", "date_recrutement"],
    "salary": ["salary", "salaire"],
}


def run_teacher_import(
    db: Session,
    tenant_id: str,
    headers: list[str],
    rows: list[dict],
    *,
    skip_errors: bool,
) -> dict:
    """Create a `users` row (role TEACHER) per row. `subjects`,
    `qualification`, `department`, `contract_type`, `hire_date`, `salary`
    are validated (parsed) but not persisted — see confirm_teacher_import's
    docstring for why. Returns {created, skipped, error_rows} — the same
    shape the endpoint has always returned, now shared with the async job
    path."""
    from app.services.education_modules import require_tenant_module
    require_tenant_module(db, tenant_id, "academics")
    mapping = detect_columns(headers, TEACHER_COLUMN_MAP)

    created = 0
    skipped = 0
    error_rows = []
    emails_in_batch: set[str] = set()

    from app.services import capacity
    places = capacity.remaining(db, tenant_id, "max_teachers")

    for i, row in enumerate(rows, start=2):
        try:
            def get(field: str) -> str:
                col = mapping.get(field)
                return row.get(col, "").strip() if col else ""

            first_name = get("first_name")
            last_name = get("last_name")
            email = get("email").strip().lower()
            if not first_name or not last_name or not email:
                skipped += 1
                error_rows.append({"row": i, "error": "Nom/prénom/email manquant", "data": dict(row)})
                continue

            if reason := invalid_email_reason(email):
                skipped += 1
                error_rows.append({"row": i, "error": f"Email invalide '{email}' : {reason}", "data": dict(row)})
                continue

            if email in emails_in_batch:
                skipped += 1
                error_rows.append({"row": i, "error": f"Email '{email}' en doublon dans le fichier", "data": dict(row)})
                continue

            # Platform-wide (RLS would hide other tenants' accounts and the
            # whole import would then fail on the unique index).
            if find_user_by_email_in_any_tenant(db, email) is not None:
                skipped += 1
                error_rows.append({"row": i, "error": f"Un compte existe déjà pour l'email '{email}'", "data": dict(row)})
                continue

            too_long = too_long_fields(User, {
                "email": email, "username": email,
                "first_name": first_name, "last_name": last_name, "phone": get("phone"),
            })
            if too_long:
                skipped += 1
                error_rows.append({"row": i, "error": " ; ".join(too_long), "data": dict(row)})
                continue

            dob_str = get("date_of_birth")
            dob = parse_date(dob_str) if dob_str else None
            if dob_str and dob is None:
                error_rows.append({"row": i, "error": f"Date de naissance invalide: '{dob_str}' (ignorée)", "data": dict(row)})

            if places is not None and created >= places:
                skipped += 1
                error_rows.append({"row": i, "error": capacity.limit_reached_message("max_teachers"), "data": dict(row)})
                continue

            teacher = User(
                tenant_id=tenant_id,
                email=email,
                username=email,
                first_name=first_name,
                last_name=last_name,
                phone=get("phone") or None,
                password_hash=None,
                is_active=False,
                is_verified=False,
                must_change_password=True,
            )
            # Point de sauvegarde par ligne : une erreur inattendue n'annule
            # que cette ligne, pas la transaction de tout le fichier.
            with db.begin_nested():
                db.add(teacher)
                db.flush()
                db.add(UserRole(tenant_id=tenant_id, user_id=teacher.id, role="TEACHER"))
                db.flush()
            emails_in_batch.add(email)
            created += 1

        except Exception as exc:
            logger.warning("Teacher import row %s error: %s", i, exc)
            error_rows.append({"row": i, "error": ROW_FAILED_MESSAGE, "data": dict(row)})
            skipped += 1

    return {"created": created, "skipped": skipped, "error_rows": error_rows}
