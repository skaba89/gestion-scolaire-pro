"""Tests unitaires autonomes, sans dépendance de production."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from evaluate_demo_gate import GATES, evaluate

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
SHA = "a" * 40


def valid_payload():
    return {
        "candidate_commit": SHA,
        "checks": {
            name: {
                "status": "PASS",
                "commit": SHA,
                "checked_at": (NOW - timedelta(hours=1)).isoformat(),
                "evidence": "https://github.com/example/project/actions/runs/123",
            }
            for name in GATES
        },
    }


class ReadinessGateTests(unittest.TestCase):
    def test_complete_valid_manifest_is_go_demo_only(self):
        result = evaluate(valid_payload(), now=NOW)
        self.assertEqual(result["decision"], "GO_DEMO")
        self.assertIn("jamais homologation", result["scope"])

    def test_missing_check_fails_closed(self):
        data = valid_payload()
        del data["checks"]["business_restore"]
        result = evaluate(data, now=NOW)
        self.assertEqual(result["decision"], "NO_GO")
        self.assertIn("business_restore", result["blocked"])

    def test_failed_p0_blocks(self):
        data = valid_payload()
        data["checks"]["p0_security"]["status"] = "FAIL"
        self.assertIn("p0_security", evaluate(data, now=NOW)["blocked"])

    def test_stale_evidence_blocks(self):
        data = valid_payload()
        data["checks"]["ci"]["checked_at"] = (NOW - timedelta(hours=73)).isoformat()
        self.assertIn("ci", evaluate(data, now=NOW)["blocked"])

    def test_other_commit_blocks(self):
        data = valid_payload()
        data["checks"]["demo_e2e"]["commit"] = "b" * 40
        self.assertIn("demo_e2e", evaluate(data, now=NOW)["blocked"])

    def test_future_or_naive_dates_block(self):
        for value in ["2026-12-20T12:00:00", (NOW + timedelta(hours=4)).isoformat()]:
            with self.subTest(value=value):
                data = valid_payload()
                data["checks"]["ci"]["checked_at"] = value
                self.assertIn("ci", evaluate(data, now=NOW)["blocked"])

    def test_empty_reference_blocks(self):
        data = valid_payload()
        data["checks"]["rollback"]["evidence"] = ""
        self.assertIn("rollback", evaluate(data, now=NOW)["blocked"])

    def test_bad_commit_is_invalid(self):
        data = valid_payload()
        data["candidate_commit"] = "HEAD"
        with self.assertRaises(ValueError):
            evaluate(data, now=NOW)

    def test_unknown_check_is_invalid(self):
        data = valid_payload()
        data["checks"]["security_override"] = {"status": "PASS"}
        with self.assertRaises(ValueError):
            evaluate(data, now=NOW)

    def test_cli_no_go_returns_one_without_network(self):
        data = valid_payload()
        data["checks"]["ci"]["status"] = "PENDING"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "evidence.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            cmd = [sys.executable, str(Path(__file__).with_name("evaluate_demo_gate.py")), "--evidence", str(path)]
            result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["decision"], "NO_GO")


if __name__ == "__main__":
    unittest.main()
