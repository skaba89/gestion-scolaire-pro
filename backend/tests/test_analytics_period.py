"""FINAL99 V2, LOT 16 : filtre de période des indicateurs (relevé sur la démo le 2026-12-21).

- Période sans aucune présence saisie : « taux de présence 0 % » (faux zéro) ; attendu null.
- Période inversée : 200 avec des zéros ; date mal formée : 503 « indisponible ». Attendu 422.
- financial-kpis comparait created_at (horodatage) à la date de fin : le dernier jour de la
  période était exclu dès minuit passé.
"""
from datetime import date, timedelta

import pytest

from test_cycle_scope_analytics import analytics, get, needs_postgres  # noqa: F401
from test_cycle_scope_gate import school, structure  # noqa: F401
from test_cycle_scope_students import call, world  # noqa: F401

TODAY = date.today()


@needs_postgres
def test_period_without_attendance_is_no_data_not_zero(school, analytics):
    body = get(school, "secretary_free", "/analytics/operational-kpis/",
               start_date="2000-01-01", end_date="2000-01-31")
    assert body["studentAttendanceRate"] is None


@needs_postgres
def test_period_with_attendance_keeps_its_rate(school, analytics):
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    body = get(school, "secretary_free", "/analytics/operational-kpis/", start_date=yesterday, end_date=yesterday)
    assert body["studentAttendanceRate"] == 33.33


@needs_postgres
def test_last_day_of_the_period_is_included(school, analytics):
    # Factures du jeu créées aujourd'hui (created_at = maintenant) : la période qui finit aujourd'hui les compte.
    # Date lue ici et non à l'import : une suite lancée avant minuit crée ces factures le lendemain de TODAY.
    body = get(school, "secretary_free", "/analytics/financial-kpis/", end_date=date.today().isoformat())
    assert body["totalRevenue"] == 150000


@pytest.mark.parametrize("route", ["/analytics/financial-kpis/", "/analytics/operational-kpis/"])
@pytest.mark.parametrize("params", [
    {"start_date": "2026-12-31", "end_date": "2026-09-01"},
    {"start_date": "pas-une-date"},
    {"end_date": "2026-13-45"},
])
def test_invalid_period_is_a_422_not_zeros_or_unavailable(school, route, params):
    response = call(school, "secretary_free", "GET", route, params=params)
    assert response.status_code == 422, response.text
