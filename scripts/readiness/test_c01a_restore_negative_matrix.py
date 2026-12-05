"""Matrice de cas négatifs du validateur de restauration métier C01-A.

Aucune base, aucun secret, aucun dump réel. N'ajoute aucune preuve de reprise.
"""
import copy
import unittest

from verify_business_restore import evaluate


def valid_manifest():
    def tenant(key):
        return {
            "key": key, "students": 3, "enrollments": 3, "parents": 2, "teachers": 2,
            "invoices": [{"key": "INV-A", "amount_minor": 1000, "paid_minor": 400}],
            "payments": [{"invoice_key": "INV-A", "amount_minor": 400}],
            "rls_role": "schoolflow_app", "foreign_tenant_rows_visible": 0,
        }
    tenants = [tenant("school-a"), tenant("school-b")]
    return {
        "restore": {"source_kind": "synthetic", "isolated": True, "network_disabled": True,
                    "candidate_commit": "a" * 40, "alembic_revision": "20261130_0002",
                    "rto_seconds": 50, "rpo_seconds": 100},
        "source": {"tenants": tenants},
        "restored": {"tenants": copy.deepcopy(tenants)},
    }


class RestoreNegativeMatrix(unittest.TestCase):
    def test_baseline_manifest_is_consistent_not_evidence_of_restore(self):
        outcome = evaluate(valid_manifest())
        self.assertEqual(outcome["decision"], "PASS")
        self.assertIn("non exécutée", outcome["scope"])

    def test_missing_critical_metadata_refused(self):
        for key in ("candidate_commit", "alembic_revision", "rto_seconds", "rpo_seconds"):
            with self.subTest(key=key):
                data = valid_manifest()
                data["restore"].pop(key)
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_untrusted_restore_origin_refused(self):
        for key, value in (("source_kind", "production"),
                           ("isolated", False), ("network_disabled", False)):
            with self.subTest(key=key):
                data = valid_manifest()
                data["restore"][key] = value
                with self.assertRaises(ValueError):
                    evaluate(data)

    def test_foreign_tenant_rows_refused(self):
        data = valid_manifest()
        data["restored"]["tenants"][1]["foreign_tenant_rows_visible"] = 1
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_privileged_role_refused(self):
        data = valid_manifest()
        data["source"]["tenants"][0]["rls_role"] = "postgres"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_orphan_payment_refused(self):
        data = valid_manifest()
        data["restored"]["tenants"][0]["payments"][0]["invoice_key"] = "OTHER"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_payment_reconciliation_refused(self):
        data = valid_manifest()
        data["restored"]["tenants"][0]["payments"][0]["amount_minor"] = 399
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_overpaid_invoice_refused(self):
        data = valid_manifest()
        data["source"]["tenants"][0]["invoices"][0]["paid_minor"] = 1001
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_changed_student_counts_fail_not_pass(self):
        data = valid_manifest()
        data["restored"]["tenants"][0]["students"] = 4
        data["restored"]["tenants"][0]["enrollments"] = 4
        out = evaluate(data)
        self.assertEqual(out["decision"], "FAIL")
        self.assertIn("school-a", out["errors"][0])

    def test_tenant_missing_from_restore_fails(self):
        data = valid_manifest()
        data["restored"]["tenants"][1]["key"] = "school-c"
        self.assertEqual(evaluate(data)["decision"], "FAIL")

    def test_duplicate_invoice_key_refused(self):
        data = valid_manifest()
        data["source"]["tenants"][0]["invoices"].append(
            copy.deepcopy(data["source"]["tenants"][0]["invoices"][0]))
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_fewer_enrollments_than_students_refused(self):
        data = valid_manifest()
        data["source"]["tenants"][0]["enrollments"] = 2
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
