"""Exécute le contrat CLI anti-envoi réel dans le job backend."""
from pathlib import Path
import subprocess
import sys


def test_demo_egress_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_demo_egress_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 7 tests" in result.stderr, result.stderr
