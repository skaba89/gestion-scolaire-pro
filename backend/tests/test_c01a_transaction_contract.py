"""Le contrat de transaction C01-A doit être exécuté dans la CI."""
from pathlib import Path
import subprocess
import sys


def test_c01a_transaction_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_export_c01a_transaction.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 6 tests" in result.stderr, result.stderr
