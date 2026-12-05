"""Contrat de sécurité déclaratif de la démo : pas de réseau ni secrets."""
import copy
import unittest
from check_demo_egress_inventory import assess


def sample():
    return {
        "environment": "isolated_demo", "data_kind": "synthetic",
        "network_egress_blocked": True,
        "smtp_mode": "mock", "sms_mode": "mock",
        "whatsapp_mode": "mock", "mobile_money_mode": "mock",
        "tenant_keys": ["school-a", "school-b"],
        "test_sentinel_evidence": "https://example.invalid/sentinel-proof",
    }


class DemoEgressInventoryTests(unittest.TestCase):
    def test_synthetic_inventory_is_only_declarative(self):
        result = assess(sample())
        self.assertEqual(result["decision"], "PASS_DECLARATIVE")
        self.assertIn("ne vérifie", result["scope"])

    def test_each_outbound_provider_must_be_mocked(self):
        for field in ("smtp_mode", "sms_mode", "whatsapp_mode", "mobile_money_mode"):
            with self.subTest(field=field):
                data = sample()
                data[field] = "real"
                self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_network_egress_is_explicitly_required(self):
        data = sample()
        data["network_egress_blocked"] = False
        self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_real_data_cannot_pass(self):
        data = sample()
        data["data_kind"] = "production"
        self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_one_school_cannot_pass(self):
        data = sample()
        data["tenant_keys"] = ["school-a"]
        self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_duplicate_school_cannot_pass(self):
        data = sample()
        data["tenant_keys"] = ["school-a", "school-a"]
        self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_missing_sentinel_cannot_pass(self):
        data = sample()
        data["test_sentinel_evidence"] = ""
        self.assertEqual(assess(data)["decision"], "BLOCKED")

    def test_unknown_fields_refused_to_avoid_accidental_secrets(self):
        data = copy.deepcopy(sample())
        data["api_key"] = "not-a-secret"
        with self.assertRaises(ValueError):
            assess(data)


if __name__ == "__main__":
    unittest.main()
