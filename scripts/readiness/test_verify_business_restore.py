"""Tests déterministes sans base de données ni réseau."""
import copy
import unittest

from verify_business_restore import evaluate


def sample():
    def tenant(key):
        return {
            "key": key, "students": 3, "enrollments": 3,
            "parents": 2, "teachers": 2,
            "invoices": [
                {"key": "INV-001", "amount_minor": 100000, "paid_minor": 60000},
                {"key": "INV-002", "amount_minor": 25000, "paid_minor": 25000},
            ],
            "payments": [
                {"invoice_key": "INV-001", "amount_minor": 30000},
                {"invoice_key": "INV-001", "amount_minor": 30000},
                {"invoice_key": "INV-002", "amount_minor": 25000},
            ],
            "rls_role": "schoolflow_app", "foreign_tenant_rows_visible": 0,
        }
    entities = [tenant("ECOLE-A"), tenant("ECOLE-B")]
    return {
        "restore": {"source_kind": "synthetic", "isolated": True, "network_disabled": True,
                    "candidate_commit": "a" * 40, "alembic_revision": "20261130_0002",
                    "rto_seconds": 50, "rpo_seconds": 300},
        "source": {"tenants": copy.deepcopy(entities)},
        "restored": {"tenants": copy.deepcopy(entities)},
    }


class RestoreEvidenceTests(unittest.TestCase):
    def test_two_tenants_and_finance_match(self):
        self.assertEqual(evaluate(sample())["decision"], "PASS")

    def test_student_count_drift(self):
        x = sample()
        x["restored"]["tenants"][0]["students"] += 1
        x["restored"]["tenants"][0]["enrollments"] += 1
        self.assertEqual(evaluate(x)["decision"], "FAIL")

    def test_invoice_amount_drift(self):
        x = sample()
        x["restored"]["tenants"][0]["invoices"][0]["amount_minor"] += 1
        self.assertEqual(evaluate(x)["decision"], "FAIL")

    def test_payment_amount_mismatch_invalid(self):
        x = sample()
        x["restored"]["tenants"][0]["payments"][0]["amount_minor"] += 1
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_foreign_tenant_payment_invalid(self):
        x = sample()
        x["restored"]["tenants"][0]["payments"][0]["invoice_key"] = "FOREIGN-INV"
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_rls_violation_invalid(self):
        x = sample()
        x["restored"]["tenants"][0]["foreign_tenant_rows_visible"] = 1
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_superuser_rls_not_acceptable(self):
        x = sample()
        x["restored"]["tenants"][0]["rls_role"] = "postgres"
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_missing_tenant_fails(self):
        x = sample()
        x["restored"]["tenants"].pop()
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_empty_business_data_invalid(self):
        x = sample()
        x["restored"]["tenants"][0]["students"] = 0
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_non_isolated_restore_invalid(self):
        x = sample()
        x["restore"]["isolated"] = False
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_bad_commit_invalid(self):
        x = sample()
        x["restore"]["candidate_commit"] = "HEAD"
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_boolean_as_money_invalid(self):
        x = sample()
        x["restored"]["tenants"][0]["invoices"][0]["amount_minor"] = True
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_invoices_cannot_be_duplicated(self):
        x = sample()
        x["restored"]["tenants"][0]["invoices"][1]["key"] = "INV-001"
        with self.assertRaises(ValueError):
            evaluate(x)

    def test_reference_invoices_and_payments_required(self):
        x = sample()
        x["restored"]["tenants"][0]["payments"] = []
        with self.assertRaises(ValueError):
            evaluate(x)


if __name__ == "__main__":
    unittest.main()
