"""Exercise read-only REC capacity decision in the backend CI."""
from pathlib import Path
import subprocess
import sys


def test_rec_host_capacity_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_rec_host_capacity.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 8 tests" in result.stderr, result.stderr
