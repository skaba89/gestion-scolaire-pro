"""Contrat des preuves locales de restauration, intégré à pytest."""
from pathlib import Path
import subprocess
import sys


def test_restore_artifact_hash_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_c01a_restore_artifacts.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 8 tests" in result.stderr, result.stderr
