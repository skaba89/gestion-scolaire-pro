"""Déclenche les tests des garde-fous de l'export C01-A depuis la CI backend."""
from pathlib import Path
import subprocess
import sys


def test_c01a_readonly_export_safety_contract():
    repository = Path(__file__).resolve().parents[2]
    suite = repository / "scripts" / "readiness"
    result = subprocess.run(
        [
            sys.executable, "-m", "unittest", "discover",
            "-s", str(suite), "-p", "test_export_c01a_postgres.py", "-v",
        ],
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "Ran 10 tests" in result.stderr, result.stderr[-2000:]
