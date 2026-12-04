"""Vérifie que la qualification C01-A reste exécutée par la CI."""
from pathlib import Path
import subprocess
import sys


def test_business_restore_contract_unit_suite():
    repository = Path(__file__).resolve().parents[2]
    suite = repository / "scripts" / "readiness"
    result = subprocess.run(
        [
            sys.executable, "-m", "unittest", "discover",
            "-s", str(suite), "-p", "test_verify_business_restore.py", "-v",
        ],
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "Ran 14 tests" in result.stderr, result.stderr[-2000:]
