"""Chemins transmis à l'API par docker/nginx.conf.

Constat en production (2026-12-08, revérifié le 2026-12-13) : https://<domaine>/api/v1/... répondait
401 même sur les routes publiques. nginx retirait « /api » et l'API recevait « /v1/... », inconnu d'elle.
Aucune route n'est ouverte par la correction : /api-proxy/api/v1/... menait déjà aux mêmes points
d'entrée, et l'API reste seule à décider de l'accès.
"""
import re
from pathlib import Path

import pytest

NGINX_CONF = Path(__file__).resolve().parents[2] / "docker" / "nginx.conf"

pytestmark = pytest.mark.skipif(not NGINX_CONF.exists(), reason="dépôt complet requis (docker/nginx.conf)")


def _upstream_path(path: str) -> str:
    """Applique les `rewrite ... break` du bloc location préfixe retenu par nginx (le plus long)."""
    conf = NGINX_CONF.read_text()
    blocks = re.findall(r"^    location (/[\w/-]*) \{\n(.*?)^    \}", conf, flags=re.MULTILINE | re.DOTALL)
    _, body = max(((p, b) for p, b in blocks if path.startswith(p)), key=lambda item: len(item[0]))
    assert "proxy_pass $api_upstream;" in body, f"{path} n'est pas transmis à l'API"
    for pattern, target in re.findall(r"^\s*rewrite (\S+) (\S+) break;", body, flags=re.MULTILINE):
        match = re.search(pattern, path)
        if match:
            return target.replace("$1", match.group(1))
    return path


@pytest.mark.parametrize("public, upstream", [
    ("/api/v1/tenants/public/", "/api/v1/tenants/public/"),           # URL canonique, corrigée
    ("/api/api/v1/tenants/public/", "/api/v1/tenants/public/"),       # VITE_API_URL=/api
    ("/api-proxy/api/v1/tenants/public/", "/api/v1/tenants/public/"),  # production actuelle
    ("/api/health/ready", "/health/ready"),                           # deploy.sh et surveillance.py
    ("/api/v10/x", "/v10/x"),                                         # seul le segment exact « v1 »
])
def test_path_received_by_the_api(public, upstream):
    assert _upstream_path(public) == upstream
