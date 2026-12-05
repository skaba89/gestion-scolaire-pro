"""Pure arithmetic and fail-closed checks for a synthetic REC recovery timeline."""
import copy
import unittest
from measure_rec_recovery import evaluate


def sample():
    return {
        "candidate_commit": "a" * 40,
        "environment": "isolated_rec",
        "data_kind": "synthetic",
        "backup_completed_at": "2026-12-05T08:00:00Z",
        "incident_at": "2026-12-05T08:05:00Z",
        "restore_started_at": "2026-12-05T08:06:00Z",
        "database_ready_at": "2026-12-05T08:06:45Z",
        "app_ready_at": "2026-12-05T08:08:00Z",
        "source_log_ref": "https://example.invalid/backup",
        "restore_log_ref": "https://example.invalid/restore",
    }


class MeasuredRecoveryTests(unittest.TestCase):
    def test_computes_full_application_rto_separately_from_sql(self):
        result = evaluate(sample())
        self.assertEqual(result["rpo_seconds"], 300)
        self.assertEqual(result["sql_restore_seconds"], 45)
        self.assertEqual(result["application_rto_seconds"], 180)
        self.assertEqual(result["decision"], "MEASURED_DECLARATIVE")
        self.assertIn("déclarés", result["scope"])

    def test_future_backup_is_invalid(self):
        data = sample()
        data["backup_completed_at"] = "2026-12-05T08:06:00Z"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_database_after_app_ready_is_invalid(self):
        data = sample()
        data["database_ready_at"] = "2026-12-05T08:10:00Z"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_timezone_offset_is_invalid(self):
        data = sample()
        data["incident_at"] = "2026-12-05T09:05:00+01:00"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_naive_datetime_is_invalid(self):
        data = sample()
        data["incident_at"] = "2026-12-05T08:05:00"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_production_environment_is_invalid(self):
        data = sample()
        data["environment"] = "production"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_real_data_is_invalid(self):
        data = sample()
        data["data_kind"] = "personal"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_missing_log_reference_is_invalid(self):
        data = sample()
        data["restore_log_ref"] = ""
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_boolean_or_other_sha_is_invalid(self):
        data = sample()
        data["candidate_commit"] = "main"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_extra_field_is_invalid(self):
        data = copy.deepcopy(sample())
        data["secret"] = "synthetic"
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
