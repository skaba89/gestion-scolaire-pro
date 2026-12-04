"""Tests de régression adversariaux de la décision GO/NO-GO.

Ne crée jamais de preuve PASS réelle. Les références et commits sont fictifs.
"""
import copy
from datetime import datetime, timedelta, timezone
import unittest

from evaluate_demo_gate import GATES, evaluate


NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
COMMIT = "b" * 40


def valid():
    return {
        "candidate_commit": COMMIT,
        "checks": {
            name: {"status": "PASS", "commit": COMMIT,
                   "checked_at": (NOW - timedelta(hours=1)).isoformat(),
                   "evidence": "https://example.invalid/evidence/123"}
            for name in GATES
        },
    }


class GateAdversarialTests(unittest.TestCase):
    def test_baseline_synthetic_go_is_only_demo(self):
        outcome = evaluate(valid(), now=NOW)
        self.assertEqual(outcome["decision"], "GO_DEMO")
        self.assertIn("jamais", outcome["scope"])

    def test_every_gate_is_independently_blocking(self):
        for name in GATES:
            with self.subTest(gate=name):
                manifest = valid()
                manifest["checks"][name]["status"] = "FAIL"
                outcome = evaluate(manifest, now=NOW)
                self.assertEqual(outcome["decision"], "NO_GO")
                self.assertIn(name, outcome["blocked"])

    def test_each_gate_missing_is_blocking(self):
        for name in GATES:
            with self.subTest(gate=name):
                manifest = valid()
                del manifest["checks"][name]
                self.assertIn(name, evaluate(manifest, now=NOW)["blocked"])

    def test_status_not_exactly_pass_is_blocked(self):
        for candidate in ("pass", "PASS ", "PENDING", True, None, 1):
            with self.subTest(status=candidate):
                manifest = valid()
                manifest["checks"]["ci"]["status"] = candidate
                self.assertIn("ci", evaluate(manifest, now=NOW)["blocked"])

    def test_empty_or_short_evidence_fails_closed(self):
        for candidate in (" ", "1234567", None, "", 42):
            with self.subTest(evidence=candidate):
                manifest = valid()
                manifest["checks"]["rollback"]["evidence"] = candidate
                self.assertIn("rollback", evaluate(manifest, now=NOW)["blocked"])

    def test_other_commit_blocks_every_check(self):
        manifest = valid()
        manifest["candidate_commit"] = "a" * 40
        result = evaluate(manifest, now=NOW)
        self.assertEqual(result["passed"], 0)
        self.assertEqual(set(result["blocked"]), set(GATES))

    def test_exact_freshness_boundary_is_valid(self):
        manifest = valid()
        manifest["checks"]["ci"]["checked_at"] = (NOW - timedelta(hours=72)).isoformat()
        self.assertNotIn("ci", evaluate(manifest, now=NOW)["blocked"])

    def test_just_past_72_hours_blocks(self):
        manifest = valid()
        manifest["checks"]["ci"]["checked_at"] = (
            NOW - timedelta(hours=72, seconds=1)
        ).isoformat()
        self.assertIn("ci", evaluate(manifest, now=NOW)["blocked"])

    def test_timezone_conversion_preserves_age(self):
        manifest = valid()
        manifest["checks"]["ci"]["checked_at"] = (
            NOW.astimezone(timezone(timedelta(hours=1))) -
            timedelta(hours=1)
        ).isoformat()
        self.assertNotIn("ci", evaluate(manifest, now=NOW)["blocked"])

    def test_missing_checks_object_fails_closed(self):
        manifest = valid()
        manifest.pop("checks")
        with self.assertRaises(ValueError):
            evaluate(manifest, now=NOW)

    def test_malformed_datetime_blocks(self):
        manifest = valid()
        manifest["checks"]["ci"]["checked_at"] = "2026-99-99"
        self.assertIn("ci", evaluate(manifest, now=NOW)["blocked"])


if __name__ == "__main__":
    unittest.main()
