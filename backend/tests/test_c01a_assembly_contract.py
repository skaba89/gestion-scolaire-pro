"""Tests du contrat d'assemblage des preuves de restauration dans la CI."""
from pathlib import Path
import subprocess
import sys


def test_c01a_assembly_contract():
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover",
         "-s", str(repo / "scripts" / "readiness"),
         "-p", "test_assemble_c01a_evidence.py", "-v"],
        cwd=repo, capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    assert "Ran 11 tests" in result.stderr, result.stderr[-2000:]
