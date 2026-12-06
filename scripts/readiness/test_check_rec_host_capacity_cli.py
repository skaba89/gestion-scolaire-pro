"""Tests CLI du prévol REC : processus réel, aucune modification système."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("check_rec_host_capacity.py")


def run_cli(mount):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--mount", str(mount)],
        capture_output=True, text=True, timeout=15, check=False,
    )


class RecCapacityCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_existing_directory_returns_json_without_exposing_secrets(self):
        # The host can have limited resources; both valid decisions are tested.
        result = run_cli(self.root)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        output = json.loads(result.stdout)
        self.assertIn(output["decision"], ("CAPACITY_PRECHECK_PASS", "BLOCKED"))
        self.assertIn("ne certifie", output["scope"])
        self.assertNotIn("DATABASE_URL", result.stdout)

    def test_symlink_mount_is_rejected(self):
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        result = run_cli(link)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID")

    def test_missing_mount_is_rejected(self):
        result = run_cli(self.root / "missing")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID")

    def test_regular_file_mount_is_rejected(self):
        path = self.root / "file.txt"
        path.write_text("synthetic", encoding="utf-8")
        result = run_cli(path)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
