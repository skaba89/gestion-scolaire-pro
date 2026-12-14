"""Refus d'une période qui finit avant de commencer."""


def check_date_order(model):
    """Validateur « after » : à poser sur les schémas d'écriture, jamais sur ceux de lecture
    (une ancienne ligne aux dates inversées doit rester lisible, donc corrigeable)."""
    start, end = model.start_date, model.end_date
    if start is None or end is None:
        return model
    if getattr(start, "tzinfo", None) != getattr(end, "tzinfo", None) and None in (start.tzinfo, end.tzinfo):
        start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
    if end < start:
        raise ValueError("La date de fin doit être postérieure à la date de début.")
    return model
