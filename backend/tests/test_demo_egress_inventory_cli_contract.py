"""Exécute le garde-fou anti-egress de démo dans pytest backend CI."""
from pathlib import Path
import subprocess
import sys


def test_demo_egress_inventory_cli_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_check_demo_egress_inventory_cli.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Ran 7 tests" in result.stderr, result.stderr
