"""Exécute le contrat CLI de décision GO/NO-GO dans la CI backend."""
from pathlib import Path
import subprocess
import sys


def test_institutional_gate_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_institutional_gate_cli_contract.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 8 tests" in result.stderr, result.stderr
