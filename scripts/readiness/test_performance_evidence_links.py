"""Negative/positive URL validation tests. No network access."""
import unittest
from scripts.readiness.evaluate_rec_performance import evaluate


def valid():
    return {
    "candidate_commit": "a" * 40,
    "environment": "isolated_rec", "data_kind": "synthetic",
    "requests": 500, "errors": 2, "p95_ms": 400, "p99_ms": 900,
    "concurrent_users": 25,
    "report_ref": "https://github.com/example/proof/performance",
}


class EvidenceURLTests(unittest.TestCase):
    def test_https_remote_accepted(self):
        self.assertEqual(evaluate(valid())["decision"], "SLO_PRECHECK_PASS_DECLARATIVE")

    def test_unsafe_references_rejected(self):
        for reference in (
            "http://example.com/results", "file:///tmp/results.json",
            "https://user:password@example.com/results",
            "https://localhost/results", "https://127.0.0.1/results",
            "https://[::1]/results", "javascript:alert(123)",
            "https://[invalid", "https:///missing-host",
        ):
            with self.subTest(reference=reference):
                data = valid()
                data["report_ref"] = reference
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_falsy_reference_rejected(self):
        data = valid()
        data["report_ref"] = ""
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
