"""Contrat CLI du GO/NO-GO institutionnel avec preuves fictives.

Vérifie les codes retour et l'absence de faux GO sur des entrées invalides.
Ne modifie aucun contrôle de sécurité ni aucune règle métier.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from evaluate_demo_gate import GATES


SCRIPT = Path(__file__).with_name("evaluate_demo_gate.py")
SHA = "b" * 40


def valid_manifest():
    timestamp = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    return {
        "candidate_commit": SHA,
        "checks": {
            name: {"status": "PASS", "evidence": "https://example.invalid/proof/123",
                   "commit": SHA, "checked_at": timestamp}
            for name in GATES
        },
    }


class GateCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "manifest.json"

    def run_cli(self, text):
        self.path.write_text(text, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--evidence", str(self.path)],
            capture_output=True, text=True, timeout=15, check=False,
        )

    def test_synthetic_complete_manifest_go_is_limited_to_demo(self):
        result = self.run_cli(json.dumps(valid_manifest()))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["decision"], "GO_DEMO")
        self.assertIn("jamais homologation", output["scope"])

    def test_missing_check_returns_no_go_one(self):
        data = valid_manifest()
        del data["checks"]["business_restore"]
        result = self.run_cli(json.dumps(data))
        self.assertEqual(result.returncode, 1)
        self.assertIn("business_restore", json.loads(result.stdout)["blocked"])

    def test_failed_security_check_returns_no_go_one(self):
        data = valid_manifest()
        data["checks"]["p0_security"]["status"] = "FAIL"
        result = self.run_cli(json.dumps(data))
        self.assertEqual(result.returncode, 1)
        self.assertIn("p0_security", json.loads(result.stdout)["blocked"])

    def test_other_commit_returns_no_go_one(self):
        data = valid_manifest()
        data["checks"]["tenant_isolation"]["commit"] = "c" * 40
        result = self.run_cli(json.dumps(data))
        self.assertEqual(result.returncode, 1)
        self.assertIn("tenant_isolation", json.loads(result.stdout)["blocked"])

    def test_invalid_json_returns_two_and_never_go(self):
        result = self.run_cli("{not valid json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID_INPUT")

    def test_invalid_candidate_commit_returns_two(self):
        data = valid_manifest()
        data["candidate_commit"] = "main"
        result = self.run_cli(json.dumps(data))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID_INPUT")

    def test_unknown_check_returns_two(self):
        data = valid_manifest()
        data["checks"]["not_a_gate"] = data["checks"]["ci"]
        result = self.run_cli(json.dumps(data))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID_INPUT")

    def test_missing_file_returns_two(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--evidence", str(self.path)],
            capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID_INPUT")


if __name__ == "__main__":
    unittest.main()
