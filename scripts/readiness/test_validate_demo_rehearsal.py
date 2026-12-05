"""Tests déterministes du contrat de répétition chronométrée."""
import copy
import unittest
from validate_demo_rehearsal import STAGES, evaluate


def valid():
    result = {
        "candidate_commit": "a" * 40,
        "environment": "isolated_demo",
        "data_kind": "synthetic",
        "external_providers": "mock",
        "total_seconds": 1200,
        "steps": [],
    }
    for i, stage in enumerate(STAGES):
        result["steps"].append({
            "stage": stage, "status": "PASS", "start_second": i * 120,
            "end_second": (i + 1) * 120,
            "evidence": "https://example.invalid/rehearsal/" + stage,
        })
    return result


class RehearsalContractTests(unittest.TestCase):
    def test_synthetic_timeline_only_declarative(self):
        result = evaluate(valid())
        self.assertEqual(result["decision"], "PASS_DECLARATIVE")
        self.assertIn("non vérifiées", result["scope"])

    def test_overshoot_is_no_go(self):
        data = valid()
        data["total_seconds"] = 1210
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_missing_step_is_invalid(self):
        data = valid()
        data["steps"].pop()
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_failed_isolation_is_no_go(self):
        data = valid()
        data["steps"][7]["status"] = "FAIL"
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_live_payment_is_no_go(self):
        data = valid()
        data["external_providers"] = "real"
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_out_of_order_stages_are_no_go(self):
        data = valid()
        data["steps"][0]["stage"] = "tenant_a"
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_missing_evidence_is_no_go(self):
        data = valid()
        data["steps"][2]["evidence"] = ""
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_invalid_sha_is_invalid(self):
        data = valid()
        data["candidate_commit"] = "main"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_no_real_data(self):
        data = valid()
        data["data_kind"] = "production"
        self.assertEqual(evaluate(data)["decision"], "NO_GO")

    def test_non_integer_duration_is_invalid(self):
        data = valid()
        data["total_seconds"] = True
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
