"""Neutralisation des formules dans les exports CSV (PAGES-CSV-01, CSV-EXPORTS-01)."""
import re

# Début de cellule, ou après un séparateur qu'un tableur peut interpréter (« ; », « , », tabulation,
# saut de ligne), éventuellement suivi d'espaces ou de guillemets.
_FORMULA = re.compile(r'(^|[;,\t\r\n])([\s"]*)(?=[=+\-@＝＋－＠])')


def csv_safe(value: object) -> str:
    """Texte sûr pour un tableur : une apostrophe précède tout caractère qui ouvrirait une formule."""
    return "" if value is None else _FORMULA.sub(r"\1\2'", str(value))
