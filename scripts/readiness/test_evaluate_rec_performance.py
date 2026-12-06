"""Offline REC performance acceptance tests with synthetic aggregates."""
import unittest
from evaluate_rec_performance import evaluate


def valid():
    return {
        "environment": "isolated_rec", "data_kind": "synthetic",
        "candidate_commit": "a" * 40, "requests": 1000, "errors": 5,
        "p95_ms": 600, "p99_ms": 1400, "concurrent_users": 20,
        "report_ref": "https://example.invalid/perf-run",
    }


class RecPerformanceTests(unittest.TestCase):
    def test_precheck_pass_is_declarative_only(self):
        result = evaluate(valid())
        self.assertEqual(result["decision"], "SLO_PRECHECK_PASS_DECLARATIVE")
        self.assertEqual(result["error_rate_percent"], 0.5)
        self.assertIn("non authentifiées", result["scope"])

    def test_p95_exceeded_blocks(self):
        d = valid(); d["p95_ms"] = 1001
        self.assertEqual(evaluate(d)["decision"], "BLOCKED")

    def test_p99_exceeded_blocks(self):
        d = valid(); d["p99_ms"] = 2501
        self.assertEqual(evaluate(d)["decision"], "BLOCKED")

    def test_error_rate_exceeded_blocks(self):
        d = valid(); d["errors"] = 11
        self.assertEqual(evaluate(d)["decision"], "BLOCKED")

    def test_small_sample_blocks(self):
        d = valid(); d["requests"] = 99
        self.assertEqual(evaluate(d)["decision"], "BLOCKED")

    def test_missing_concurrency_blocks(self):
        d = valid(); d["concurrent_users"] = 9
        self.assertEqual(evaluate(d)["decision"], "BLOCKED")

    def test_percentile_order_invalid(self):
        d = valid(); d["p99_ms"] = 100
        with self.assertRaises(ValueError):
            evaluate(d)

    def test_negative_or_boolean_metrics_invalid(self):
        for key, value in (("errors", -1), ("p95_ms", True), ("requests", False)):
            with self.subTest(key=key):
                d = valid(); d[key] = value
                with self.assertRaises(ValueError):
                    evaluate(d)

    def test_more_errors_than_requests_invalid(self):
        d = valid(); d["errors"] = 1001
        with self.assertRaises(ValueError):
            evaluate(d)

    def test_prod_or_real_data_invalid(self):
        for key, value in (("environment", "production"), ("data_kind", "personal")):
            with self.subTest(key=key):
                d = valid(); d[key] = value
                with self.assertRaises(ValueError):
                    evaluate(d)


if __name__ == "__main__":
    unittest.main()
