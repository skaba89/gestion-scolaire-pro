"""REC capacity preflight unit tests: no host changes and no Docker calls."""
import unittest
from check_rec_host_capacity import assess, MIN_DISK_FREE_BYTES, MIN_MEMORY_AVAILABLE_BYTES


class RecCapacityTests(unittest.TestCase):
    def test_sufficient_resources_are_not_a_go_production(self):
        result = assess(disk_free_bytes=MIN_DISK_FREE_BYTES, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES)
        self.assertEqual(result["decision"], "CAPACITY_PRECHECK_PASS")
        self.assertIn("ne certifie", result["scope"])

    def test_disk_below_threshold_blocks(self):
        result = assess(disk_free_bytes=MIN_DISK_FREE_BYTES - 1, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES)
        self.assertEqual(result["decision"], "BLOCKED")

    def test_memory_below_threshold_blocks(self):
        result = assess(disk_free_bytes=MIN_DISK_FREE_BYTES, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES - 1)
        self.assertEqual(result["decision"], "BLOCKED")

    def test_both_below_threshold_report_two_reasons(self):
        result = assess(disk_free_bytes=0, memory_available_bytes=0)
        self.assertEqual(len(result["reasons"]), 2)

    def test_negative_disk_is_invalid(self):
        with self.assertRaises(ValueError):
            assess(disk_free_bytes=-1, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES)

    def test_negative_memory_is_invalid(self):
        with self.assertRaises(ValueError):
            assess(disk_free_bytes=MIN_DISK_FREE_BYTES, memory_available_bytes=-1)

    def test_boolean_is_not_a_valid_quantity(self):
        with self.assertRaises(ValueError):
            assess(disk_free_bytes=True, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES)

    def test_fractional_quantity_is_invalid(self):
        with self.assertRaises(ValueError):
            assess(disk_free_bytes=1.5, memory_available_bytes=MIN_MEMORY_AVAILABLE_BYTES)


if __name__ == "__main__":
    unittest.main()
