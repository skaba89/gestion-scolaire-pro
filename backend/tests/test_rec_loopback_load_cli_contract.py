"""Exécute le contrat CLI de la sonde HTTP locale dans la CI Python."""
from pathlib import Path
import subprocess
import sys


def test_rec_loopback_load_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_measure_loopback_http_load_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=100, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 4 tests" in result.stderr, result.stderr
