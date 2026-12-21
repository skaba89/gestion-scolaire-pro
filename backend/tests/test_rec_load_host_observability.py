"""Qualification de charge : un échantillonnage Docker absent ne vaut pas PASS.

Exécution ciblée sans dépendance ni Docker :
python backend/tests/test_rec_load_host_observability.py
"""
import importlib.util
import io
from contextlib import redirect_stderr
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "run_rec_business_load.py"
if SCRIPT.exists():
    spec = importlib.util.spec_from_file_location("run_rec_business_load_observability", SCRIPT)
    load = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(load)


@unittest.skipUnless(SCRIPT.exists(), "dépôt complet requis (scripts/qualification)")
class RecHostObservabilityTest(unittest.TestCase):
    def test_empty_rec_prefix_is_rejected(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            load.parse_args(["--credentials", "x", "--candidate", "a" * 40,
                             "--containers", "", "--out", "y"])

    def test_docker_failure_is_not_an_empty_sample(self):
        with patch.object(load.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "erreur")):
            with self.assertRaises(RuntimeError):
                load.HostSampler("rec-")._containers()

    def test_no_matching_container_is_not_an_empty_sample(self):
        with patch.object(load.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "other-api\t1%\t1%\n", "")):
            with self.assertRaises(RuntimeError):
                load.HostSampler("rec-")._containers()

    def test_valid_sample_keeps_only_rec_containers(self):
        stdout = "other-api\t99%\t2%\nrec-api\t120.5%\t10%\n"
        with patch.object(load.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout, "")):
            self.assertEqual(load.HostSampler("rec-")._containers(), {"api": {"cpu_pct": 120.5, "mem_pct": 10.0}})

    def test_non_finite_cpu_sample_is_rejected(self):
        stdout = "rec-api\tnan%\t10%\n"
        with patch.object(load.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout, "")):
            with self.assertRaises(RuntimeError):
                load.HostSampler("rec-")._containers()

    def test_partial_host_data_is_preserved_but_verdict_blocked(self):
        sampler = load.HostSampler("rec-")
        sampler.points.append({
            "load1": 0.1, "host_cpu_pct": 5.0, "rec_cpu_pct": 3.0,
            "injector_cpu_pct": 1.0, "foreign_cpu_pct": 1.0,
            "mem_available_mb": 4096, "swap_used_mb": 0,
            "containers": {"api": {"cpu_pct": 3.0, "mem_pct": 1.0}},
        })
        with patch.object(load, "_cpu_times", return_value=(100, 95)), \
             patch.object(sampler, "_containers", side_effect=RuntimeError("indisponible")):
            sampler.start()
            sampler.join(timeout=2)
            host = sampler.stop()
        self.assertEqual(host["points"], 1)
        self.assertEqual(host["foreign_cpu_pct_avg"], 1.0)
        self.assertIn("sampling_error", host)
        sample = {"step": "s", "status": 200, "ms": 100.0, "rows": 1, "expected": True}
        verdict, reasons = load.verdict(load.summarize([sample]), [], host)
        self.assertEqual(verdict, "BLOCKED")
        self.assertTrue(any("échantillonnage" in reason for reason in reasons))
        # Le palier nominal reste admissible lorsque la mesure est complète.
        del host["sampling_error"]
        self.assertEqual(load.verdict(load.summarize([sample]), [], host)[0], "PASS")


if __name__ == "__main__":
    unittest.main()
