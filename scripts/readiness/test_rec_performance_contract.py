"""Regression tests for the fail-closed synthetic REC performance report evaluator.

These are contract tests, not performance measurements. Real p95/p99 and
failure rates still have to be collected on isolated REC before release.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_rec_performance import evaluate

SHA = "a" * 40


def report():
    return {
        "environment": "isolated_rec",
        "data_kind": "synthetic",
        "candidate_commit": SHA,
        "requests": 500,
        "errors": 2,
        "p95_ms": 400,
        "p99_ms": 1000,
        "concurrent_users": 25,
        "report_ref": "https://github.com/example/proof/123",
    }


class PerformanceContractTests(unittest.TestCase):
    def test_synthetic_measured_report_is_only_declarative_pass(self):
        result = evaluate(report())
        self.assertEqual(result["decision"], "SLO_PRECHECK_PASS_DECLARATIVE")
        self.assertIn("non authentifiées", result["scope"])

    def test_reject_production_and_personal_data(self):
        for field, value in (("environment", "production"), ("data_kind", "personal")):
            with self.subTest(field=field):
                data = report()
                data[field] = value
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_insufficient_concurrency_and_requests_block(self):
        data = report()
        data["requests"] = 20
        data["concurrent_users"] = 2
        result = evaluate(data)
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertEqual(result["reasons"], [
            "moins de 100 requêtes observées",
            "moins de 10 utilisateurs concurrents",
            "taux d\u0027erreur > 1%",
        ])

    def test_slo_breach_blocks(self):
        data = report()
        data.update(errors=25, p95_ms=1500, p99_ms=3000)
        self.assertEqual(len(evaluate(data)["reasons"]), 3)

    def test_reject_unsupported_numbers(self):
        for key, value in (("requests", True), ("errors", -1),
                           ("p95_ms", float("nan")), ("p99_ms", float("inf")),
                           ("concurrent_users", 10.1)):
            with self.subTest(key=key):
                data = report()
                data[key] = value
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_reject_inconsistent_counts(self):
        data = report()
        data["errors"] = data["requests"] + 1
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_reject_inverted_percentiles(self):
        data = report()
        data["p99_ms"] = data["p95_ms"] - 1
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_zero_requests_never_passes(self):
        data = report()
        data.update(requests=0, errors=0)
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
