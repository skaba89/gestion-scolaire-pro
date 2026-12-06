"""Contrat CLI — sonde de charge sur HTTP réellement local, sans production."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest

SCRIPT = Path(__file__).with_name("measure_loopback_http_load.py")
SHA = "a" * 40


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
        else:
            self.send_response(302)
            self.send_header("Location", "https://example.invalid/")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args):
        pass


class CLIIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(timeout=3)
        cls.server.server_close()

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--port", str(self.server.server_port),
             "--candidate-commit", SHA, "--report-ref", "local-test-evidence", *args],
            text=True, capture_output=True, timeout=30, check=False,
        )

    def test_cli_measures_real_local_http(self):
        result = self.invoke("--requests", "100", "--concurrency", "10")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["requests"], 100)
        self.assertEqual(report["errors"], 0)
        self.assertLessEqual(report["p95_ms"], report["p99_ms"])

    def test_cli_redirects_are_failures(self):
        result = self.invoke("--path", "/health/", "--requests", "100")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["errors"], 100)

    def test_cli_refuses_non_health_route(self):
        result = self.invoke("--path", "/api/v1/students/")
        self.assertNotEqual(result.returncode, 0)

    def test_cli_refuses_external_host(self):
        result = self.invoke("--host", "example.com")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
