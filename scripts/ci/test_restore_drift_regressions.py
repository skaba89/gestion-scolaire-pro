"""Fail-closed restore comparator regressions: no database is modified.

The real restore test is still performed separately in the PostgreSQL CI job.
"""
import json
import unittest
from scripts.ci.assert_restore_equivalence import compare, canonical_definition, QUERIES


def baseline():
    snap = {key: "[]" for key in QUERIES}
    snap.update({
        "tables_rls": json.dumps([{"schema": "public", "table": "payments", "rls": True, "force": True}]),
        "policies": json.dumps([{"table": "payments", "name": "tenant_access"}]),
        "migrations": json.dumps(["20261211_0001"]),
        "row_counts": json.dumps([{"table": "payments", "rows": 2}]),
        "indexes": json.dumps([{"table": "payments", "index": "unique_invoice",
                                 "definition": "CREATE UNIQUE INDEX unique_invoice ON public.payments USING btree (tenant_id, invoice_id)"}]),
        "constraints": json.dumps([{"table": "payments", "name": "check_status",
                                    "type": "c", "definition": "CHECK (status IN ('PAID', 'PENDING'))"}]),
    })
    return snap


class RestoreComparatorTests(unittest.TestCase):
    def test_equal_snapshots(self):
        snap = baseline()
        self.assertEqual(compare(snap, snap)["decision"], "PASS_SCHEMA_RESTORE")

    def test_real_row_loss_fails(self):
        src, dst = baseline(), baseline()
        dst["row_counts"] = json.dumps([{"table": "payments", "rows": 1}])
        self.assertIn("row_counts", compare(src, dst)["different_sections"])

    def test_removed_rls_policy_fails(self):
        src, dst = baseline(), baseline()
        dst["policies"] = "[]"
        self.assertIn("policies", compare(src, dst)["different_sections"])

    def test_removed_unique_index_fails(self):
        src, dst = baseline(), baseline()
        dst["indexes"] = "[]"
        self.assertIn("indexes", compare(src, dst)["different_sections"])

    def test_changed_check_fails(self):
        src, dst = baseline(), baseline()
        dst["constraints"] = dst["constraints"].replace("PENDING", "REVERSED")
        self.assertIn("constraints", compare(src, dst)["different_sections"])

    def test_equivalent_array_deparse(self):
        original = "CHECK (((status)::text = ANY ((ARRAY['RESERVED'::character varying, 'INITIATED'::character varying])::text[])))"
        restored = "CHECK (((status)::text = ANY (ARRAY[('RESERVED'::character varying)::text, ('INITIATED'::character varying)::text])))"
        self.assertEqual(canonical_definition(original), canonical_definition(restored))
        self.assertNotEqual(canonical_definition(original),
                            canonical_definition(restored.replace("INITIATED", "UNCERTAIN")))

    def test_index_predicate_change_fails(self):
        src, dst = baseline(), baseline()
        dst["indexes"] = dst["indexes"].replace("invoice_id", "student_id")
        self.assertIn("indexes", compare(src, dst)["different_sections"])


if __name__ == "__main__":
    unittest.main()
