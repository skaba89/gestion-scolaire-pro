"""Contrat CLI réel : cohérence de preuve REC sur fichiers JSON jetables.

Ne lance ni pg_restore ni charge réseau. Les données sont synthétiques.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("check_rec_campaign_consistency.py")
SHA = "a" * 40


def recovery():
    return {
        "candidate_commit": SHA, "environment": "isolated_rec", "data_kind": "synthetic",
        "backup_completed_at": "2026-12-06T09:00:00Z",
        "incident_at": "2026-12-06T09:05:00Z",
        "restore_started_at": "2026-12-06T09:06:00Z",
        "database_ready_at": "2026-12-06T09:07:00Z",
        "app_ready_at": "2026-12-06T09:08:00Z",
        "source_log_ref": "https://github.com/example/proof/source",
        "restore_log_ref": "https://github.com/example/proof/restore",
    }


def performance():
    return {
        "environment": "isolated_rec", "data_kind": "synthetic",
        "candidate_commit": SHA, "requests": 1000, "errors": 2,
        "p95_ms": 650, "p99_ms": 1250, "concurrent_users": 20,
        "report_ref": "https://github.com/example/proof/load",
    }


class CampaignCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def invoke(self, rec=None, perf=None):
        a = self.directory / "recovery.json"
        b = self.directory / "performance.json"
        a.write_text(json.dumps(recovery() if rec is None else rec), encoding="utf-8")
        b.write_text(json.dumps(performance() if perf is None else perf), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--recovery-timeline", str(a),
             "--performance-report", str(b)],
            text=True, capture_output=True, timeout=15, check=False,
        )

    def test_consistent_synthetic_files_are_declarative_only(self):
        p = self.invoke()
        self.assertEqual(p.returncode, 0, p.stderr)
        output = json.loads(p.stdout)
        self.assertEqual(output["decision"], "CONSISTENT_DECLARATIVE")
        self.assertIn("déclaratif", output["scope"])

    def test_mismatched_sha_is_blocked(self):
        report = performance()
        report["candidate_commit"] = "b" * 40
        p = self.invoke(perf=report)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_violated_slo_is_blocked(self):
        report = performance()
        report["p99_ms"] = 3000
        p = self.invoke(perf=report)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)["decision"], "BLOCKED")

    def test_non_isolated_rec_is_invalid(self):
        rec = recovery()
        rec["environment"] = "production"
        p = self.invoke(rec=rec)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stderr)["decision"], "INVALID")

    def test_oversized_file_is_invalid(self):
        rec = recovery()
        rec["source_log_ref"] = "x" * 66000
        p = self.invoke(rec=rec)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
