"""Tests hors ligne de la provenance déclarative des fichiers C01-A."""
import copy
import hashlib
import tempfile
from pathlib import Path
import unittest

from check_c01a_restore_artifacts import evaluate_files

NAMES = ("dump_log", "restore_log", "source_export", "restored_export")


class RestoreArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.items = {}
        for name in NAMES:
            filename = name + ".txt"
            content = (name + "-synthetic-only").encode()
            (self.directory / filename).write_bytes(content)
            self.items[name] = {
                "filename": filename, "sha256": hashlib.sha256(content).hexdigest(),
            }

    def test_hashes_matching_only_declarative(self):
        result = evaluate_files(self.items, self.directory)
        self.assertEqual(result["decision"], "MATCH_DECLARATIVE")
        self.assertIn("ne certifie", result["scope"])

    def test_changed_log_is_detected(self):
        (self.directory / "restore_log.txt").write_text("tampered")
        result = evaluate_files(self.items, self.directory)
        self.assertEqual(result["decision"], "MISMATCH")
        self.assertEqual(result["reasons"], ["restore_log: empreinte différente"])

    def test_missing_file_is_invalid(self):
        (self.directory / "dump_log.txt").unlink()
        with self.assertRaises(ValueError):
            evaluate_files(self.items, self.directory)

    def test_duplicate_hardlinks_are_invalid(self):
        (self.directory / "restore_log.txt").unlink()
        (self.directory / "restore_log.txt").hardlink_to(self.directory / "dump_log.txt")
        with self.assertRaises(ValueError):
            evaluate_files(self.items, self.directory)

    def test_untrusted_path_is_invalid(self):
        data = copy.deepcopy(self.items)
        data["dump_log"]["filename"] = "../secret"
        with self.assertRaises(ValueError):
            evaluate_files(data, self.directory)

    def test_invalid_hash_is_invalid(self):
        data = copy.deepcopy(self.items)
        data["dump_log"]["sha256"] = "1234"
        with self.assertRaises(ValueError):
            evaluate_files(data, self.directory)

    def test_unknown_key_is_invalid(self):
        data = copy.deepcopy(self.items)
        data["extra"] = "should-not-be-here"
        with self.assertRaises(ValueError):
            evaluate_files(data, self.directory)

    def test_empty_files_are_invalid(self):
        (self.directory / "source_export.txt").write_bytes(b"")
        with self.assertRaises(ValueError):
            evaluate_files(self.items, self.directory)


if __name__ == "__main__":
    unittest.main()
