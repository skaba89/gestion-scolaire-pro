"""FINAL99 V2 : libellés des attestations (relevés sur la démo le 2026-12-21).

- La date était imprimée « le 21 December 2026 » (``%B`` dépend de la locale du serveur).
- Sans nom de secrétaire ou de directeur saisi, le titre était répété sous la signature
  (« Le/La Secrétaire Général(e) Le/La Secrétaire Général(e) »).
"""
from datetime import date
from unittest.mock import patch

import pytest

from app.api.v1.endpoints.operational import school_life
from app.api.v1.endpoints.operational.school_life import _build_certificate_html, _french_date


@pytest.mark.parametrize(("day", "expected"), [
    (date(2026, 12, 21), "21 décembre 2026"),
    (date(2027, 2, 1), "1 février 2027"),
    (date(2027, 8, 15), "15 août 2027"),
])
def test_french_date(day, expected):
    assert _french_date(day) == expected


@pytest.mark.parametrize("certificate_type", ["enrollment", "attendance", "level"])
def test_certificate_date_is_french(certificate_type):
    class Frozen(school_life.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 21, 10, 0)

    with patch.object(school_life, "datetime", Frozen):
        html = _build_certificate_html(certificate_type=certificate_type, school_name="École", student_name="Élève")
    assert "le 21 décembre 2026" in html
    assert "December" not in html


def test_signature_title_is_not_repeated_without_a_name():
    html = _build_certificate_html(certificate_type="enrollment", school_name="École", student_name="Élève")
    signatures = html[html.index('class="signatures"'):]
    assert signatures.count("Le/La Secrétaire Général(e)") == 1
    assert signatures.count("Le/La Directeur(trice)") == 1


def test_signature_names_are_printed_and_escaped():
    html = _build_certificate_html(certificate_type="enrollment", school_name="École", student_name="Élève",
                                   secretary_name="A <b>B</b>", director_name="C D")
    assert "A &lt;b&gt;B&lt;/b&gt;" in html and "C D" in html
