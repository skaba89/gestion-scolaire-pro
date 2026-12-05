"""Codes retour réels de la commande de vérification des empreintes C01-A."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("check_c01a_restore_artifacts.py")
NAMES = ("dump_log", "restore_log", "source_export", "restored_export")


class RestoreArtifactCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = {}
        for name in NAMES:
            filename = name + ".txt"
            contents = ("synthetic-" + name).encode("utf-8")
            (self.root / filename).write_bytes(contents)
            self.manifest[name] = {
                "filename": filename,
                "sha256": hashlib.sha256(contents).hexdigest(),
            }
        self.manifest_path = self.root / "manifest.json"

    def run_cli(self, value=None):
        self.manifest_path.write_text(
            json.dumps(self.manifest) if value is None else value,
            encoding="utf-8",
        )
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--manifest", str(self.manifest_path),
             "--directory", str(self.root)],
            capture_output=True, text=True, timeout=15, check=False,
        )

    def test_synthetic_matches_are_declarative_only(self):
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        output = json.loads(proc.stdout)
        self.assertEqual(output["decision"], "MATCH_DECLARATIVE")
        self.assertEqual(output["checked_files"], 4)
        self.assertIn("ne certifie", output["scope"])

    def test_modified_restore_log_returns_one(self):
        (self.root / "restore_log.txt").write_text("modified", encoding="utf-8")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["decision"], "MISMATCH")

    def test_modified_export_returns_one(self):
        (self.root / "restored_export.txt").write_text("modified", encoding="utf-8")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 1)

    def test_missing_log_returns_two(self):
        (self.root / "dump_log.txt").unlink()
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")

    def test_invalid_manifest_json_returns_two(self):
        proc = self.run_cli("{malformed")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")

    def test_symlink_to_external_file_is_refused(self):
        file = self.root / "restore_log.txt"
        file.unlink()
        file.symlink_to(self.root / "dump_log.txt")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")

    def test_path_traversal_is_refused(self):
        self.manifest["source_export"]["filename"] = "../outside"
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
