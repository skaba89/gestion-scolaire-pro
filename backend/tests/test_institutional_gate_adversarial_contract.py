"""Déclenche les tests adversariaux du gate institutionnel dans la CI."""
from pathlib import Path
import subprocess
import sys


def test_institutional_gate_adversarial_suite():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_demo_gate_adversarial.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 11 tests" in result.stderr, result.stderr
