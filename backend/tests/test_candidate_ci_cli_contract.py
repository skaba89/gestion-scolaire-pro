"""Exécute le garde-fou release CI en vraie CLI dans la suite pytest backend."""
from pathlib import Path
import subprocess
import sys


def test_candidate_ci_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_candidate_ci_manifest_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 5 tests" in result.stderr, result.stderr
