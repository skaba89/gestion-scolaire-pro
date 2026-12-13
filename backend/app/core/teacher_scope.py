"""Périmètre d'un enseignant : « enseigne-t-il cette classe ? »

Règle unique (2026-10-12) pour les présences, les inscriptions et les
évaluations. Avant, les présences s'appuyaient sur l'emploi du temps
(`schedule`) et les notes sur les affectations (`teacher_assignments`) : un
enseignant affecté mais absent de l'emploi du temps pouvait saisir une
présence puis ne plus la corriger (403), et la création de présence ne
vérifiait aucune classe.

Un enseignant enseigne une classe s'il y est affecté OU s'il y a un créneau
d'emploi du temps — deux tables alimentées par l'administration. Quand la
matière compte (évaluations), la ligne doit porter sur cette matière ou
n'en préciser aucune.
"""
from typing import Optional
from uuid import UUID

from fastapi import HTTPException

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

# Rôles qui ne sont jamais restreints à « leurs » classes.
PRIVILEGED_SCOPE_ROLES = frozenset({
    "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD", "SECRETARY", "STAFF",
})


def is_scoped_teacher(user: dict) -> bool:
    """Enseignant non privilégié : son accès se limite à ses classes."""
    roles = set(user.get("roles") or [])
    return "TEACHER" in roles and not (roles & PRIVILEGED_SCOPE_ROLES)


def teacher_teaches_class(db: Session, *, tenant_id: str, user_id: str,
                          class_id: Optional[str], subject_id: Optional[str] = None) -> bool:
    if not class_id or not user_id:
        return False
    row = db.execute(text("""
        SELECT 1 FROM teacher_assignments
        WHERE tenant_id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid)
          AND classroom_id = CAST(:cid AS uuid)
          AND (CAST(:sid AS uuid) IS NULL OR subject_id IS NULL OR subject_id = CAST(:sid AS uuid))
        UNION ALL
        SELECT 1 FROM schedule
        WHERE tenant_id = CAST(:tid AS uuid) AND teacher_id = CAST(:uid AS uuid)
          AND class_id = CAST(:cid AS uuid)
          AND (CAST(:sid AS uuid) IS NULL OR subject_id IS NULL OR subject_id = CAST(:sid AS uuid))
        LIMIT 1
    """), {"tid": str(tenant_id), "uid": str(user_id), "cid": str(class_id),
           "sid": str(subject_id) if subject_id else None}).first()
    return row is not None


def teacher_class_ids(db: Session, *, tenant_id, user_id) -> list:
    """Classes enseignées : affectation OU créneau d'emploi du temps (même règle que
    ``teacher_teaches_class``, toutes matières confondues). Liste vide : aucune classe."""
    from app.models.base import GUID

    if not user_id:
        return []
    rows = db.execute(text("""
        SELECT classroom_id AS class_id FROM teacher_assignments
        WHERE tenant_id = :tid AND user_id = :uid AND classroom_id IS NOT NULL
        UNION
        SELECT class_id FROM schedule
        WHERE tenant_id = :tid AND teacher_id = :uid AND class_id IS NOT NULL
    """).bindparams(
        bindparam("tid", type_=GUID()), bindparam("uid", type_=GUID()),
    ).columns(class_id=GUID()), {"tid": tenant_id, "uid": user_id}).all()
    return [class_id for (class_id,) in rows]


def require_teacher_submission_class(db: Session, tenant_id: str, user: dict, submission_id: str) -> None:
    """Réserve la notation à la classe enseignée quand le compte relève de cette règle."""
    if not is_scoped_teacher(user):
        return

    try:
        submission_uuid = UUID(submission_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Remise introuvable") from None

    # Stabiliser le rendu et la classe du devoir jusqu'à l'enregistrement de la note.
    class_id = db.execute(text("""
        SELECT h.classroom_id
        FROM homework_submissions hs
        JOIN homework h ON h.id = hs.homework_id AND h.tenant_id = hs.tenant_id
        WHERE hs.id = :submission AND hs.tenant_id = :tenant
        FOR UPDATE OF hs FOR SHARE OF h
    """), {"submission": submission_uuid, "tenant": tenant_id}).scalar_one_or_none()
    if not class_id or not teacher_teaches_class(
        db, tenant_id=tenant_id, user_id=user["id"], class_id=class_id,
    ):
        raise HTTPException(status_code=404, detail="Remise introuvable")
