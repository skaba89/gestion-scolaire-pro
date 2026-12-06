"""Tests de la CLI d'inventaire d'egress d'une démonstration isolée.

Les scénarios sont synthétiques. PASS_DECLARATIVE n'est jamais une preuve
d'application de règles firewall ni de blocage réel des fournisseurs.
"""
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
        "test_sentinel_evidence": "synthetic-local-sentinel",
    }


class DemoEgressCliTests(unittest.TestCase):
    def invoke(self, report):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "inventory.json"
            p.write_text(json.dumps(report), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--inventory", str(p)],
                capture_output=True, text=True, timeout=15, check=False,
            )

    def test_synthetic_mock_inventory_passes_declarative_only(self):
        p = self.invoke(inventory())
        self.assertEqual(p.returncode, 0, p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result["decision"], "PASS_DECLARATIVE")
        self.assertIn("hors ligne", result["scope"])

    def test_external_provider_is_blocked(self):
        for mode in ("real", "production", "live", "sandbox"):
            with self.subTest(mode=mode):
                data = inventory()
                data["mobile_money_mode"] = mode
                p = self.invoke(data)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_any_real_message_provider_is_blocked(self):
        for provider in ("smtp_mode", "sms_mode", "whatsapp_mode"):
            with self.subTest(provider=provider):
                data = inventory()
                data[provider] = "real"
                p = self.invoke(data)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_unblocked_network_is_blocked(self):
        data = inventory()
        data["network_egress_blocked"] = False
        p = self.invoke(data)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_single_or_duplicate_tenant_blocks(self):
        for names in (["school-a"], ["school-a", "school-a"]):
            with self.subTest(names=names):
                data = inventory()
                data["tenant_keys"] = names
                p = self.invoke(data)
                self.assertEqual(p.returncode, 1)
                self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_non_synthetic_data_blocks(self):
        data = inventory()
        data["data_kind"] = "production"
        p = self.invoke(data)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_unknown_field_is_invalid(self):
        data = inventory()
        data["provider_api_key"] = "placeholder-not-a-secret"
        p = self.invoke(data)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
