"""Contract de la CLI des six jobs d'une release : entrée JSON sans réseau."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from check_candidate_ci_manifest import JOBS

SCRIPT = Path(__file__).with_name("check_candidate_ci_manifest.py")
SHA = "a" * 40


def manifest():
    return {
        "candidate_commit": SHA,
        "jobs": [
            {
                "name": name, "status": "completed", "conclusion": "success",
                "head_sha": SHA,
                "run_url": "https://github.com/skaba89/gestion-scolaire-pro/actions/runs/123",
            }
            for name in sorted(JOBS)
        ],
    }


class CandidateCIContractCLI(unittest.TestCase):
    def invoke(self, data):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "manifest.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--ci-manifest", str(path)],
                capture_output=True, text=True, timeout=15, check=False,
            )

    def test_six_jobs_same_sha_and_run_declarative(self):
        result = self.invoke(manifest())
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["jobs_checked"], 6)
        self.assertEqual(output["decision"], "CONSISTENT_DECLARATIVE")
        self.assertIn("non authentifiées", output["scope"])

    def test_failed_or_queued_job_blocks(self):
        for state, conclusion in (("completed", "failure"), ("queued", None)):
            with self.subTest(state=state):
                data = manifest()
                data["jobs"][0]["status"] = state
                data["jobs"][0]["conclusion"] = conclusion
                result = self.invoke(data)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(json.loads(result.stdout)["decision"], "BLOCKED")

    def test_mixed_workflow_runs_block(self):
        data = manifest()
        data["jobs"][0]["run_url"] = "https://github.com/skaba89/gestion-scolaire-pro/actions/runs/999"
        result = self.invoke(data)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["decision"], "BLOCKED")

    def test_mixed_commits_block(self):
        data = manifest()
        data["jobs"][0]["head_sha"] = "b" * 40
        result = self.invoke(data)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["decision"], "BLOCKED")

    def test_bad_manifest_invalid(self):
        data = manifest()
        data["jobs"].pop()
        result = self.invoke(data)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["decision"], "INVALID")


if __name__ == "__main__":
    unittest.main()
