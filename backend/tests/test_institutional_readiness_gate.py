"""Intègre la qualification institutionnelle autonome à la suite backend CI.

N'utilise aucun service externe, aucun secret ni base de données.
"""
from pathlib import Path
import subprocess
import sys


def test_institutional_readiness_gate_cli_unit_suite():
    repository = Path(__file__).resolve().parents[2]
    suite = repository / "scripts" / "readiness"
    assert (suite / "evaluate_demo_gate.py").is_file()
    result = subprocess.run(
        [
            sys.executable, "-m", "unittest", "discover",
            "-s", str(suite), "-p", "test_evaluate_demo_gate.py", "-v",
        ],
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, (
        "La suite de readiness institutionnelle a échoué :\n"
        + result.stdout[-4000:] + "\n" + result.stderr[-4000:]
    )
    assert "Ran 10 tests" in result.stderr, (
        "Le nombre de tests attendus a changé : " + result.stderr[-2000:]
    )
