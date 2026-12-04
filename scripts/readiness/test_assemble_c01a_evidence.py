"""Tests déterministes des garde-fous de l'assemblage C01-A, sans service."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from assemble_c01a_evidence import assemble, bounded_number, load_export

SHA = "a" * 40


def sample():
    def tenant(key):
        return {
            "key": key, "students": 3, "enrollments": 3,
            "parents": 2, "teachers": 2,
            "invoices": [{"key": "INV-001", "amount_minor": 100, "paid_minor": 60}],
            "payments": [{"invoice_key": "INV-001", "amount_minor": 60}],
            "rls_role": "schoolflow_app", "foreign_tenant_rows_visible": 0,
        }
    return {"tenants": [tenant("ECOLE-A"), tenant("ECOLE-B")]}


class EvidenceAssemblerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.source = root / "source.json"
        self.restored = root / "restored.json"
        self.output = root / "evidence.json"
        for path in (self.source, self.restored):
            path.write_text(json.dumps(sample()), encoding="utf-8")

    def build(self, **kw):
        params = dict(commit=SHA, revision="20261130_0002", rto=25, rpo=300)
        params.update(kw)
        return assemble(self.source, self.restored, self.output, **params)

    def test_valid_independent_files_produce_matching_manifest(self):
        payload, info = self.build()
        self.assertEqual(info["decision"], "PASS")
        self.assertEqual(payload["source"], payload["restored"])
        self.assertEqual(len(info["source_sha256"]), 64)

    def test_same_file_rejected(self):
        with self.assertRaises(ValueError):
            assemble(self.source, self.source, self.output,
                     commit=SHA, revision="rev", rto=1, rpo=1)

    def test_hardlinked_file_rejected(self):
        self.restored.unlink()
        self.restored.hardlink_to(self.source)
        with self.assertRaises(ValueError):
            self.build()

    def test_output_same_as_input_rejected(self):
        with self.assertRaises(ValueError):
            assemble(self.source, self.restored, self.source,
                     commit=SHA, revision="rev", rto=1, rpo=1)

    def test_existing_output_rejected(self):
        self.output.write_text("KEEP", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.build()
        self.assertEqual(self.output.read_text(), "KEEP")

    def test_mismatch_refused_without_fake_pass(self):
        restored = copy.deepcopy(sample())
        restored["tenants"][0]["students"] += 1
        restored["tenants"][0]["enrollments"] += 1
        self.restored.write_text(json.dumps(restored), encoding="utf-8")
        _, info = self.build()
        self.assertEqual(info["decision"], "FAIL")

    def test_non_json_or_extra_fields_rejected(self):
        self.restored.write_text('{"tenants":[],"secret":"no"}')
        with self.assertRaises(ValueError):
            self.build()

    def test_symlink_refused(self):
        self.restored.unlink()
        self.restored.symlink_to(self.source)
        with self.assertRaises(ValueError):
            self.build()

    def test_bad_commit_rejected(self):
        with self.assertRaises(ValueError):
            self.build(commit="HEAD")

    def test_negative_or_fractional_rto_rejected(self):
        for value in ("-1", "3.5", "nan"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                bounded_number(value)

    def test_inputs_never_overwritten_by_assembler(self):
        original = self.source.read_bytes()
        self.build()
        self.assertEqual(self.source.read_bytes(), original)
        self.assertFalse(self.output.exists(), "assemble() est sans écriture sur disque")


if __name__ == "__main__":
    unittest.main()
