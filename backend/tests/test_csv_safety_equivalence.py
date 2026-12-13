"""PERF-CSV-01 : le filtre rapide de csv_safe ne change aucun résultat de la neutralisation."""
import itertools
import random
import re

import pytest

from app.utils.csv_safety import csv_safe

# Règle de référence, figée ici : celle de CSV-EXPORTS-01, sans filtre rapide.
_REFERENCE = re.compile(r'(^|[;,\t\r\n])([\s"]*)(?=[=+\-@＝＋－＠])')
ALPHABET = ['a', '1', ' ', '"', "'", ';', ',', '\t', '\r', '\n', '\x0b', ' ', ' ',
            '=', '+', '-', '@', '＝', '＋', '－', '＠']


def _reference(value):
    return "" if value is None else _REFERENCE.sub(r"\1\2'", str(value))


def test_every_short_string_gives_the_reference_result():
    for size in range(5):
        for chars in itertools.product(ALPHABET, repeat=size):
            text = "".join(chars)
            assert csv_safe(text) == _reference(text), repr(text)


def test_random_long_strings_give_the_reference_result():
    rng = random.Random(20261213)
    for _ in range(20_000):
        text = "".join(rng.choices(ALPHABET, k=rng.randint(5, 40)))
        assert csv_safe(text) == _reference(text), repr(text)


@pytest.mark.parametrize("value, expected", [
    (None, ""), (0, "0"), (-5, "'-5"), ("REC-2026-00001-ab12cd", "REC-2026-00001-ab12cd"),
    ("=1+1", "'=1+1"), (' "=1', ' "\'=1'), ("Awa;=1", "Awa;'=1"),
])
def test_known_values(value, expected):
    assert csv_safe(value) == expected
