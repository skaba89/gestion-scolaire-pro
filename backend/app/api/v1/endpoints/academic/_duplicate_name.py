"""Nom déjà pris dans l'établissement (niveaux, matières, départements) : 409, pas 500."""
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


@contextmanager
def duplicate_name_guard(db: Session, constraint: str, message: str):
    """Traduit la violation de `constraint`, et d'elle seule ; toute autre erreur remonte telle quelle."""
    try:
        yield
    except IntegrityError as exc:
        db.rollback()
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) != constraint:
            raise
        raise HTTPException(status_code=409, detail=message) from exc
