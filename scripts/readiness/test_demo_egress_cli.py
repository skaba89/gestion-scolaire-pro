"""Contrat du programme CLI d'inventaire de démo sans accès réseau."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("check_demo_egress_inventory.py")


def inventory():
    return {
        "environment": "isolated_demo",
        "data_kind": "synthetic",
        "network_egress_blocked": True,
        "smtp_mode": "mock",
        "sms_mode": "mock",
        "whatsapp_mode": "mock",
        "mobile_money_mode": "mock",
        "tenant_keys": ["school-a", "school-b"],
        "test_sentinel_evidence": "https://example.invalid/sentinel",
    }


class DemoEgressCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "inventory.json"

    def run_cli(self, value):
        self.path.write_text(value, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--inventory", str(self.path)],
            capture_output=True, text=True, timeout=15, check=False,
        )

    def test_synthetic_declaration_returns_zero_not_operational_proof(self):
        proc = self.run_cli(json.dumps(inventory()))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["decision"], "PASS_DECLARATIVE")
        self.assertIn("ne vérifie", result["scope"])

    def test_real_message_provider_causes_exit_one(self):
        data = inventory()
        data["whatsapp_mode"] = "real"
        proc = self.run_cli(json.dumps(data))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["decision"], "BLOCKED")

    def test_real_money_provider_causes_exit_one(self):
        data = inventory()
        data["mobile_money_mode"] = "real"
        proc = self.run_cli(json.dumps(data))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["decision"], "BLOCKED")

    def test_no_network_is_not_accepted_without_explicit_declaration(self):
        data = inventory()
        data["network_egress_blocked"] = False
        proc = self.run_cli(json.dumps(data))
        self.assertEqual(proc.returncode, 1)

    def test_invalid_json_returns_two(self):
        proc = self.run_cli("{malformed")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")

    def test_unknown_secret_field_returns_two(self):
        data = inventory()
        data["secret_token"] = "fake"
        proc = self.run_cli(json.dumps(data))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")

    def test_missing_inventory_returns_two(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--inventory", str(self.path)],
            capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
