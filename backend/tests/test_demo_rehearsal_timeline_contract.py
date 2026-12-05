"""Exécute le contrat de répétition de démonstration dans la CI backend."""
from pathlib import Path
import subprocess
import sys


def test_demo_rehearsal_timeline_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_validate_demo_rehearsal.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 10 tests" in result.stderr, result.stderr
