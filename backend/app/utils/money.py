"""Montants : deux décimales partout, de la requête à la base (NUMERIC(14,2))."""
import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from pydantic import BeforeValidator
from sqlalchemy import Numeric


def MoneyColumn() -> Numeric:
    """Type de colonne d'un montant. Stocké et additionné exactement par la base, lu en ``float`` par
    le code et l'API, comme avant : deux décimales y tiennent sans perte jusqu'à 999 999 999 999,99."""
    return Numeric(14, 2, asdecimal=False)


def to_cents(value: Any) -> Decimal:
    """Valeur exacte au centime. ``str`` d'abord : Decimal(0.1) reprendrait l'erreur du flottant."""
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rounded(value: Any) -> Any:
    if isinstance(value, float) and math.isfinite(value) and abs(value) < 1e15:
        return float(to_cents(value))
    return value


# Arrondi AVANT les contrôles de bornes : 0,001 devient 0 et « gt=0 » le refuse.
Money = Annotated[float, BeforeValidator(_rounded)]
