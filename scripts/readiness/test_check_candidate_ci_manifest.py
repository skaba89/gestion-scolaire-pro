"""Fail-closed contract for six CI job declarations of one candidate."""
import copy
import unittest
from check_candidate_ci_manifest import JOBS, evaluate


def valid():
    sha = "a" * 40
    return {
        "candidate_commit": sha,
        "jobs": [
            {"name": name, "status": "completed", "conclusion": "success",
             "head_sha": sha,
             "run_url": "https://github.com/skaba89/gestion-scolaire-pro/actions/runs/123"}
            for name in sorted(JOBS)
        ],
    }


class CandidateCIManifestTests(unittest.TestCase):
    def test_six_jobs_on_same_sha_and_run_only_declarative(self):
        result = evaluate(valid())
        self.assertEqual(result["decision"], "CONSISTENT_DECLARATIVE")
        self.assertEqual(result["jobs_checked"], 6)
        self.assertIn("non authentifiées", result["scope"])

    def test_failed_job_blocks(self):
        data = valid()
        data["jobs"][0]["conclusion"] = "failure"
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")

    def test_queued_job_blocks(self):
        data = valid()
        data["jobs"][0]["status"] = "queued"
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")

    def test_mismatched_sha_blocks(self):
        data = valid()
        data["jobs"][0]["head_sha"] = "b" * 40
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")

    def test_multiple_workflow_runs_block(self):
        data = valid()
        data["jobs"][0]["run_url"] = "https://github.com/skaba89/gestion-scolaire-pro/actions/runs/999"
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")

    def test_foreign_domain_blocks(self):
        data = valid()
        data["jobs"][0]["run_url"] = "https://evil.invalid/skaba89/gestion-scolaire-pro/actions/runs/123"
        self.assertEqual(evaluate(data)["decision"], "BLOCKED")

    def test_duplicate_job_invalid(self):
        data = valid()
        data["jobs"][0]["name"] = data["jobs"][1]["name"]
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_extra_field_invalid(self):
        data = copy.deepcopy(valid())
        data["secret"] = "not-used"
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_missing_job_invalid(self):
        data = valid()
        data["jobs"].pop()
        with self.assertRaises(ValueError):
            evaluate(data)

    def test_wrong_candidate_invalid(self):
        data = valid()
        data["candidate_commit"] = "main"
        with self.assertRaises(ValueError):
            evaluate(data)


if __name__ == "__main__":
    unittest.main()
