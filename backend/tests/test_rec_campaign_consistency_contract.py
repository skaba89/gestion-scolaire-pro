"""Exécute le garde-fou de cohérence REC dans la suite CI backend."""
from pathlib import Path
import subprocess
import sys


def test_rec_campaign_same_sha_gate():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_rec_campaign_consistency.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 7 tests" in result.stderr, result.stderr
