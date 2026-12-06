"""Intégration des contrôles CLI Linux REC à la CI backend."""
from pathlib import Path
import subprocess
import sys


def test_rec_host_capacity_cli():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_rec_host_capacity_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 4 tests" in result.stderr, result.stderr
