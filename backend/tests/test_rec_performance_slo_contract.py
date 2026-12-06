"""Exercise offline REC SLO precheck via current backend pytest job."""
from pathlib import Path
import subprocess
import sys


def test_rec_performance_slo_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_evaluate_rec_performance.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 10 tests" in result.stderr, result.stderr
