"""Negative/positive URL validation tests. No network access."""
import unittest
from scripts.readiness.measure_rec_recovery import evaluate


def valid():
    return {
    "candidate_commit": "a" * 40,
    "environment": "isolated_rec", "data_kind": "synthetic",
    "backup_completed_at": "2026-12-11T08:00:00Z",
    "incident_at": "2026-12-11T09:00:00Z",
    "restore_started_at": "2026-12-11T09:05:00Z",
    "database_ready_at": "2026-12-11T09:10:00Z",
    "app_ready_at": "2026-12-11T09:11:00Z",
    "source_log_ref": "https://github.com/example/proof/backup",
    "restore_log_ref": "https://github.com/example/proof/restore",
}


class EvidenceURLTests(unittest.TestCase):
    def test_https_remote_accepted(self):
        self.assertEqual(evaluate(valid())["decision"], "MEASURED_DECLARATIVE")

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
                data["restore_log_ref"] = reference
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_falsy_reference_rejected(self):
        data = valid()
        data["restore_log_ref"] = ""
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
