"""Shared CSV-parsing and row-writing logic for the student bulk import.

Extracted out of app/api/v1/endpoints/core/imports.py (national-readiness
audit, 2026-09, priority 5 — "finish migrating BackgroundTasks to Arq")
so the exact same import logic can run either synchronously (Redis down,
or a caller that doesn't need async) or from an Arq worker task
(app/workers/tasks.py::import_students_job) — never two divergent copies
of "how a row becomes a Student row".
"""
import csv
import io
import logging
import random
import string
from datetime import datetime, date
from typing import Optional

from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.schemas.student import StudentCreate

logger = logging.getLogger(__name__)

# Messages renvoyés au client à la place du texte de l'exception : celui-ci
# peut contenir la requête SQL (tables, colonnes, valeurs). Le détail reste
# dans les journaux serveur.
IMPORT_FAILED_MESSAGE = (
    "Erreur interne pendant l'import : aucune ligne n'a été enregistrée. "
    "Réessayez ou contactez le support."
)
ROW_FAILED_MESSAGE = "Erreur d'enregistrement de cette ligne (détail dans les journaux serveur)"

STUDENT_COLUMN_MAP = {
    # Identification
    "first_name": ["first_name", "prenom", "prénom", "firstname", "given_name"],
    "last_name": ["last_name", "nom", "surname", "family_name", "lastname"],
    "date_of_birth": ["date_of_birth", "date_naissance", "naissance", "dob", "birth_date"],
    "gender": ["gender", "sexe", "genre"],
    "registration_number": ["registration_number", "matricule", "numero", "numéro", "reg_number"],
    # Academic
    "level": ["level", "niveau", "classe_niveau"],
    "class_name": ["class_name", "classe", "class", "classname"],
    "academic_year": ["academic_year", "annee_scolaire", "année_scolaire", "annee", "year"],
    # Contact
    "email": ["email", "courriel", "mail"],
    "phone": ["phone", "telephone", "téléphone", "tel"],
    "address": ["address", "adresse"],
    "city": ["city", "ville"],
    # Parent/Guardian
    "parent_name": ["parent_name", "nom_parent", "tuteur", "guardian_name", "parent"],
    "parent_phone": ["parent_phone", "tel_parent", "telephone_parent", "phone_parent"],
    "parent_email": ["parent_email", "email_parent", "courriel_parent"],
}


def detect_columns(headers: list[str], column_map: dict) -> dict[str, Optional[str]]:
    """Map CSV headers → canonical field names, case-insensitively."""
    normalized = {h.lower().strip(): h for h in headers}
    result = {}
    for field, aliases in column_map.items():
        result[field] = None
        for alias in aliases:
            if alias.lower() in normalized:
                result[field] = normalized[alias.lower()]
                break
    return result


def parse_date(val: str) -> Optional[date]:
    val = val.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def invalid_email_reason(val: str) -> Optional[str]:
    """Raison du refus d'un e-mail importé, ou None s'il est acceptable.

    Même règle que le schéma de lecture (`EmailStr` de pydantic, sans test
    DNS) : un e-mail que ce schéma refuse, une fois en base, fait échouer
    GET /students/ (HTTP 500) pour tout l'établissement — par exemple un
    domaine réservé comme `.test`. On le refuse donc dès l'import."""
    try:
        validate_email(val, check_deliverability=False)
    except EmailNotValidError as exc:
        return str(exc)
    return None


def too_long_fields(model, values: dict) -> list[str]:
    """Champs dont la valeur dépasse la longueur de sa colonne en base.

    Sans ce contrôle, PostgreSQL refuse l'INSERT et — sans point de
    sauvegarde — fait échouer tout le fichier importé."""
    errors = []
    for column, value in values.items():
        length = getattr(model.__table__.columns[column].type, "length", None)
        if value and length and len(value) > length:
            errors.append(f"{column} trop long ({len(value)} caractères, max {length})")
    return errors


def schema_errors(exc: ValidationError) -> list[str]:
    """Erreurs pydantic lisibles, sans recopier les valeurs en entier."""
    errors = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"])
        if err["type"] == "string_too_long":
            errors.append(
                f"{field} trop long ({len(str(err['input']))} caractères, "
                f"max {err['ctx']['max_length']})"
            )
        else:
            errors.append(f"{field} invalide ({err['msg']})")
    return errors


def parse_gender(val: str) -> str:
    v = val.strip().upper()
    if v in ("M", "MALE", "MASCULIN", "H", "HOMME", "GARCON", "GARÇON"):
        return "MALE"
    if v in ("F", "FEMALE", "FEMININ", "FÉMININ", "FEMME", "FILLE"):
        return "FEMALE"
    return "OTHER"


def generate_registration(existing: set) -> str:
    prefix = "ETU"
    while True:
        suffix = "".join(random.choices(string.digits, k=6))
        reg = f"{prefix}{suffix}"
        if reg not in existing:
            existing.add(reg)
            return reg


def parse_csv_bytes(content: bytes) -> tuple[list[str], list[dict]]:
    """Auto-detect delimiter (;  or ,) and return (headers, rows)."""
    try:
        # Un second BOM peut suivre : les modèles téléchargés avant CSV-BOM-01 en portent deux, et
        # il resterait collé au premier en-tête.
        decoded = content.decode("utf-8-sig").lstrip("\ufeff")
    except UnicodeDecodeError:
        # Fallback: try latin-1 (common for Excel exports from Windows)
        try:
            decoded = content.decode("latin-1")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Encodage du fichier non supporté. Veuillez utiliser UTF-8 ou Latin-1. Détail : {exc}",
            )
    sample = decoded[:2048]
    semicolons = sample.count(";")
    commas = sample.count(",")
    delim = ";" if semicolons > commas else ","
    # restval : une ligne plus courte que l'en-tête donne des champs vides, pas None.
    reader = csv.DictReader(io.StringIO(decoded), delimiter=delim, restval="")
    headers = reader.fieldnames or []
    rows = [dict(r) for r in reader]
    return list(headers), rows


def identity_key(first_name: str, last_name: str, dob) -> tuple[str, str, str]:
    """Identité d'un élève sans matricule (espaces et casse ignorés)."""
    return (
        " ".join(first_name.split()).casefold(),
        " ".join(last_name.split()).casefold(),
        str(dob)[:10],
    )


def run_student_import(
    db: Session,
    tenant_id: str,
    headers: list[str],
    rows: list[dict],
    *,
    skip_errors: bool,
    default_academic_year: str,
) -> dict:
    """Write every row to the students table. Returns
    {created, skipped, error_rows} — the same shape the endpoint has
    always returned, now shared with the async job path.

    Réimporter un fichier ne crée jamais de doublon (IMPORT-DUP-01) : un
    matricule déjà pris est refusé, jamais remplacé ; sans matricule, un
    élève de mêmes nom, prénom et date de naissance est refusé."""
    from app.services.education_modules import require_tenant_module
    require_tenant_module(db, tenant_id, "academics")
    mapping = detect_columns(headers, STUDENT_COLUMN_MAP)

    # Un seul import d'élèves à la fois par établissement : sans ce verrou,
    # deux imports simultanés ne verraient pas leurs lignes respectives.
    # Libéré à la fin de la transaction.
    if not settings.is_sqlite:
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('student_import'), hashtext(:tid))"),
            {"tid": str(tenant_id)},
        )

    existing_regs = set()
    existing_identities = set()
    for reg_number, first, last, birth in db.execute(
        text("SELECT registration_number, first_name, last_name, date_of_birth "
             "FROM students WHERE tenant_id = :tid"),
        {"tid": tenant_id},
    ).fetchall():
        existing_regs.add(reg_number)
        existing_identities.add(identity_key(first or "", last or "", birth))

    created = 0
    skipped = 0
    error_rows = []

    from app.services import capacity
    places = capacity.remaining(db, tenant_id, "max_students")

    for i, row in enumerate(rows, start=2):
        try:
            def get(field: str) -> str:
                col = mapping.get(field)
                return row.get(col, "").strip() if col else ""

            first_name = get("first_name")
            last_name = get("last_name")
            if not first_name or not last_name:
                skipped += 1
                error_rows.append({"row": i, "error": "Nom/prénom manquant", "data": dict(row)})
                continue

            dob_str = get("date_of_birth")
            dob = parse_date(dob_str) if dob_str else None
            if not dob:
                # Jamais de date inventée, même avec skip_errors (IMPORT-DOB-01).
                error_rows.append({"row": i, "error": f"Date naissance invalide: '{dob_str}'", "data": dict(row)})
                skipped += 1
                continue

            gender = parse_gender(get("gender")) if get("gender") else "OTHER"
            reg = get("registration_number")
            identity = identity_key(first_name, last_name, dob)
            if reg and reg in existing_regs:
                skipped += 1
                error_rows.append({"row": i, "error": f"Matricule déjà utilisé : '{reg}'", "data": dict(row)})
                continue
            if not reg:
                if identity in existing_identities:
                    skipped += 1
                    error_rows.append({
                        "row": i,
                        "error": "Élève déjà présent (mêmes nom, prénom et date de naissance) : "
                                 "indiquez un matricule s'il s'agit d'un homonyme",
                        "data": dict(row),
                    })
                    continue
                reg = generate_registration(existing_regs)

            bad_emails = [
                f"{label} invalide '{value}' : {reason}"
                for label, value in (("Email", get("email")), ("Email parent", get("parent_email")))
                if value and (reason := invalid_email_reason(value))
            ]
            if bad_emails:
                skipped += 1
                error_rows.append({"row": i, "error": " ; ".join(bad_emails), "data": dict(row)})
                continue

            academic_year = get("academic_year") or default_academic_year or ""

            # Mêmes contraintes que le schéma de lecture (StudentList) : une
            # valeur qu'il refuse, une fois en base, fait échouer
            # GET /students/ (HTTP 500) pour tout l'établissement.
            values = {
                "registration_number": reg,
                "first_name": first_name,
                "last_name": last_name,
                "date_of_birth": dob,
                "gender": gender,
                "level": get("level") or None,
                "class_name": get("class_name") or None,
                "academic_year": academic_year or None,
                "email": get("email") or None,
                "phone": get("phone") or None,
                "address": get("address") or None,
                "city": get("city") or None,
                "parent_name": get("parent_name") or None,
                "parent_phone": get("parent_phone") or None,
                "parent_email": get("parent_email") or None,
            }
            try:
                StudentCreate(**values)
            except ValidationError as exc:
                skipped += 1
                error_rows.append({"row": i, "error": " ; ".join(schema_errors(exc)), "data": dict(row)})
                continue

            if places is not None and created >= places:
                skipped += 1
                error_rows.append({"row": i, "error": capacity.limit_reached_message("max_students"), "data": dict(row)})
                continue

            # Point de sauvegarde par ligne : une erreur inattendue n'annule
            # que cette ligne, pas la transaction de tout le fichier.
            with db.begin_nested():
                inserted = db.execute(text("""
                    INSERT INTO students (
                        id, tenant_id, registration_number, first_name, last_name,
                        date_of_birth, gender, level, class_name, academic_year,
                        email, phone, address, city,
                        parent_name, parent_phone, parent_email,
                        status, created_at, updated_at
                    ) VALUES (
                        gen_random_uuid(), :tid, :reg, :fn, :ln,
                        :dob, :gender, :level, :class_name, :ay,
                        :email, :phone, :address, :city,
                        :parent_name, :parent_phone, :parent_email,
                        'ACTIVE', NOW(), NOW()
                    )
                    ON CONFLICT (tenant_id, registration_number) DO NOTHING
                """), {
                    "tid": tenant_id,
                    "reg": reg,
                    "fn": first_name,
                    "ln": last_name,
                    "dob": dob.isoformat(),
                    "gender": gender,
                    "level": get("level"),
                    "class_name": get("class_name"),
                    "ay": academic_year,
                    "email": get("email") or None,
                    "phone": get("phone") or None,
                    "address": get("address") or None,
                    "city": get("city") or None,
                    "parent_name": get("parent_name") or None,
                    "parent_phone": get("parent_phone") or None,
                    "parent_email": get("parent_email") or None,
                })
            if inserted.rowcount != 1:
                # Matricule pris entre-temps dans cet établissement (import
                # concurrent) : la ligne n'est pas créée, il faut le dire.
                skipped += 1
                error_rows.append({"row": i, "error": f"Matricule déjà utilisé : '{reg}'", "data": dict(row)})
                continue
            existing_regs.add(reg)
            existing_identities.add(identity)
            created += 1

        except Exception as exc:
            logger.warning("Student import row %s error: %s", i, exc)
            error_rows.append({"row": i, "error": ROW_FAILED_MESSAGE, "data": dict(row)})
            skipped += 1

    return {"created": created, "skipped": skipped, "error_rows": error_rows}
