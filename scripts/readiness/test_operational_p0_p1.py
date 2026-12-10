"""Negative/positive tests for the operational P0/P1 evidence gate (no network)."""
from datetime import datetime, timedelta, timezone
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_operational_p0_p1 import REQUIRED, evaluate

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
SHA = "a" * 40


def manifest():
    return {
        "candidate_commit": SHA,
        "checks": {
            name: {
                "status": "PASS",
                "commit": SHA,
                "checked_at": (NOW - timedelta(hours=2)).isoformat(),
                "evidence": "https://github.com/example/proof/123",
                "reviewed_by": "independent-qa",
            } for name in REQUIRED
        },
    }


class GateTests(unittest.TestCase):
    def test_complete_reviewer_ready_not_deployment(self):
        result = evaluate(manifest(), now=NOW)
        self.assertEqual(result["decision"], "READY_FOR_HUMAN_REVIEW")
        self.assertEqual(result["passed"], 9)
        self.assertIn("not a deployment authorization", result["scope"])

    def test_missing_check_blocks(self):
        data = manifest()
        del data["checks"]["restore"]
        self.assertIn("restore", evaluate(data, now=NOW)["blocked"])

    def test_stale_evidence_blocks(self):
        data = manifest()
        data["checks"]["mobile_money"]["checked_at"] = (
            NOW - timedelta(hours=73)).isoformat()
        self.assertIn("mobile_money", evaluate(data, now=NOW)["blocked"])

    def test_wrong_sha_blocks(self):
        data = manifest()
        data["checks"]["tenant_isolation"]["commit"] = "b" * 40
        self.assertIn("tenant_isolation", evaluate(data, now=NOW)["blocked"])

    def test_missing_independent_reviewer_blocks(self):
        data = manifest()
        data["checks"]["security"]["reviewed_by"] = ""
        self.assertIn("security", evaluate(data, now=NOW)["blocked"])

    def test_future_timestamp_blocks(self):
        data = manifest()
        data["checks"]["ci"]["checked_at"] = (
            NOW + timedelta(hours=1)).isoformat()
        self.assertIn("ci", evaluate(data, now=NOW)["blocked"])

    def test_unknown_gate_invalid(self):
        data = manifest()
        data["checks"]["demo"] = {}
        with self.assertRaises(ValueError):
            evaluate(data, now=NOW)

    def test_http_and_local_evidence_rejected(self):
        for reference in ("http://github.com/proof/123", "file:///tmp/evidence.json",
                          "https://user:password@example.com/proof",
                          "https://localhost/proof/123"):
            with self.subTest(reference=reference):
                data = manifest()
                data["checks"]["ci"]["evidence"] = reference
                self.assertIn("ci", evaluate(data, now=NOW)["blocked"])

    def test_valid_https_evidence_is_accepted_for_review(self):
        data = manifest()
        data["checks"]["ci"]["evidence"] = "https://github.com/example/proof/123"
        self.assertNotIn("ci", evaluate(data, now=NOW)["blocked"])

    def test_approval_is_not_inferred(self):
        data = manifest()
        data["checks"]["rollback"]["status"] = "PENDING"
        self.assertEqual(evaluate(data, now=NOW)["decision"], "NO_GO")


if __name__ == "__main__":
    unittest.main()
