"""Un modèle d'environnement copié tel quel doit donner une configuration lisible (#677 : reprise sur un serveur neuf)."""
from pathlib import Path

import pytest

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", [".env.docker.example", ".env.production.template", ".env.example"])
def test_template_values_are_accepted_as_written(name):
    template = ROOT / name
    if not template.exists():
        pytest.skip("modèles absents (image du conteneur)")
    lines = (line.split("=", 1) for line in template.read_text(encoding="utf-8").splitlines() if "=" in line and not line.startswith("#"))
    typed = {k: v.strip() for k, v in lines if k in Settings.model_fields and Settings.model_fields[k].annotation in (bool, int, float)}
    assert "DSIG_AI_SYNTHETIC_DATA" in typed
    assert Settings(**typed).DSIG_AI_SYNTHETIC_DATA is False


def test_an_empty_declaration_never_opens_the_gateway():
    with pytest.raises(ValueError, match="DSIG_AI_SYNTHETIC_DATA"):
        Settings(AI_PROVIDER_MODE="dsig_only", DSIG_AI_GATEWAY_URL="https://ia.example", DSIG_AI_GATEWAY_KEY="k" * 40, DSIG_AI_SYNTHETIC_DATA="")
