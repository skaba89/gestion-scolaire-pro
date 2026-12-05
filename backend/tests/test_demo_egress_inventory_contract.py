"""Inclure l'inventaire de démonstration hors ligne dans les tests backend."""
from pathlib import Path
import subprocess
import sys


def test_demo_egress_inventory_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_demo_egress_inventory.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 8 tests" in result.stderr, result.stderr
