"""Contrat fail-closed : reprise et charge doivent cibler un même commit."""
import copy
import unittest

from check_rec_campaign_consistency import evaluate

SHA = "a" * 40


def recovery():
    return {
        "candidate_commit": SHA, "environment": "isolated_rec", "data_kind": "synthetic",
        "backup_completed_at": "2026-12-06T09:00:00Z",
        "incident_at": "2026-12-06T09:05:00Z",
        "restore_started_at": "2026-12-06T09:06:00Z",
        "database_ready_at": "2026-12-06T09:07:00Z",
        "app_ready_at": "2026-12-06T09:08:00Z",
        "source_log_ref": "https://github.com/example/proof/source",
        "restore_log_ref": "https://github.com/example/proof/restore",
    }


def performance():
    return {
        "environment": "isolated_rec", "data_kind": "synthetic",
        "candidate_commit": SHA, "requests": 1000, "errors": 2,
        "p95_ms": 600, "p99_ms": 1400, "concurrent_users": 20,
        "report_ref": "https://github.com/example/proof/load",
    }


class CampaignConsistencyTests(unittest.TestCase):
    def test_same_candidate_prechecks_are_declarative(self):
        result = evaluate(recovery(), performance())
        self.assertEqual(result["decision"], "CONSISTENT_DECLARATIVE")
        self.assertIn("déclaratif", result["scope"])
        self.assertEqual(result["rpo_seconds"], 300)
        self.assertEqual(result["application_rto_seconds"], 180)

    def test_different_sha_blocks(self):
        p = performance()
        p["candidate_commit"] = "b" * 40
        result = evaluate(recovery(), p)
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertIn("SHA différents", result["issues"][0])

    def test_failed_latency_blocks(self):
        p = performance()
        p["p95_ms"] = 1100
        self.assertEqual(evaluate(recovery(), p)["decision"], "BLOCKED")

    def test_failed_error_rate_blocks(self):
        p = performance()
        p["errors"] = 20
        self.assertEqual(evaluate(recovery(), p)["decision"], "BLOCKED")

    def test_non_isolated_target_invalid(self):
        p = performance()
        p["environment"] = "production"
        with self.assertRaises(ValueError):
            evaluate(recovery(), p)

    def test_missing_recovery_log_invalid(self):
        r = recovery()
        r["restore_log_ref"] = ""
        with self.assertRaises(ValueError):
            evaluate(r, performance())

    def test_recovery_chronology_invalid(self):
        r = recovery()
        r["app_ready_at"] = "2026-12-06T09:04:00Z"
        with self.assertRaises(ValueError):
            evaluate(r, performance())


if __name__ == "__main__":
    unittest.main()
