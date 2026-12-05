"""Exécute le contrat CLI d'empreintes C01-A dans le job backend."""
from pathlib import Path
import subprocess
import sys


def test_c01a_restore_artifacts_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_c01a_restore_artifacts_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 7 tests" in result.stderr, result.stderr
