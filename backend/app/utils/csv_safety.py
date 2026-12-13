"""Neutralisation des formules dans les exports CSV (PAGES-CSV-01, CSV-EXPORTS-01)."""
import re

# Début de cellule, ou après un séparateur qu'un tableur peut interpréter (« ; », « , », tabulation,
# saut de ligne), éventuellement suivi d'espaces ou de guillemets.
_FORMULA = re.compile(r'(^|[;,\t\r\n])([\s"]*)(?=[=+\-@＝＋－＠])')

# Filtre rapide : sans séparateur dans le texte, _FORMULA ne peut s'appliquer qu'en début de cellule.
# Une valeur ordinaire (« REC-2026-00001 », « Awa Bah-Diallo ») est donc écartée en deux tests, sans
# que la substitution soit tentée à chaque position (PERF-CSV-01).
_SEPARATOR = re.compile(r"[;,\t\r\n]")
_LEADING_FORMULA = re.compile(r'[\s"]*[=+\-@＝＋－＠]')


def csv_safe(value: object) -> str:
    """Texte sûr pour un tableur : une apostrophe précède tout caractère qui ouvrirait une formule."""
    if value is None:
        return ""
    text = str(value)
    if _SEPARATOR.search(text) is None and _LEADING_FORMULA.match(text) is None:
        return text
    return _FORMULA.sub(r"\1\2'", text)
