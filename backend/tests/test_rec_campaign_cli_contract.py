"""Intègre les tests CLI du gate REC à la suite backend de CI."""
from pathlib import Path
import subprocess
import sys


def test_rec_campaign_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_rec_campaign_consistency_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 5 tests" in result.stderr, result.stderr
