"""Le serveur web doit laisser passer tout fichier que l'API accepte (#677 : 413 dès 1 Mo, limite par défaut de nginx)."""
import re
from pathlib import Path

import pytest

from app.api.v1.endpoints.core.storage import MAX_FILE_SIZE
from app.api.v1.endpoints.operational.admissions import ADMISSION_DOC_MAX_SIZE

NGINX = Path(__file__).resolve().parents[2] / "docker" / "nginx.conf"


def test_nginx_accepts_the_largest_file_the_api_accepts():
    if not NGINX.exists():
        pytest.skip("configuration nginx absente (image du conteneur)")
    limits = re.findall(r"^\s*client_max_body_size\s+(\d+)m;", NGINX.read_text(encoding="utf-8"), re.MULTILINE)
    assert limits, "client_max_body_size absent : nginx refuse au-delà de 1 Mo"
    assert min(map(int, limits)) * 1024 * 1024 > max(MAX_FILE_SIZE, ADMISSION_DOC_MAX_SIZE)
