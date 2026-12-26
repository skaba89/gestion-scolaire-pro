"""Règles de pointage par badge réglables par établissement (P15-L6).

Lues dans `tenant.settings` (écran « Présences »). Une valeur absente ou aberrante retombe sur la
valeur par défaut : un réglage mal saisi ne doit jamais bloquer la borne.
"""
from datetime import datetime, time, timedelta
from typing import Any, Optional

DEFAULT_LATE_MINUTES = 15
DEFAULT_DEBOUNCE_SECONDS = 30
MAX_OFFLINE_DELAY_SECONDS = 24 * 3600


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value) if low <= value <= high else default


def late_threshold_minutes(settings: Optional[dict]) -> int:
    return _bounded_int((settings or {}).get("lateThresholdMinutes"), DEFAULT_LATE_MINUTES, 0, 1440)


def debounce_seconds(settings: Optional[dict]) -> int:
    """0 = anti-double scan désactivé."""
    return _bounded_int((settings or {}).get("scanDebounceSeconds"), DEFAULT_DEBOUNCE_SECONDS, 0, 600)


def show_photo(settings: Optional[dict]) -> bool:
    return (settings or {}).get("kioskShowPhoto", True) is not False


def late_minutes(scanned_at: datetime, start: time, threshold: int) -> int:
    """Minutes écoulées depuis le début du cours si le seuil est dépassé, sinon 0."""
    delay = scanned_at - datetime.combine(scanned_at.date(), start)
    return int(delay.total_seconds() // 60) if delay > timedelta(minutes=threshold) else 0
