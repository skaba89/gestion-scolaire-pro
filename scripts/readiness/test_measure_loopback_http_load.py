"""Tests du générateur de charge HTTP : loopback réel + refus fail-closed."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest

from measure_loopback_http_load import measure, percentile, validate

SHA = "a" * 40
REF = "local-ci-synthetic-report"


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


class LoadProbeTests(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        self.assertEqual(percentile([1, 2, 3, 4, 5], 0.95), 5)
        self.assertEqual(percentile([], 0.99), 0)

    def test_refuse_non_loopback_and_non_health_paths(self):
        opts = dict(host="127.0.0.1", port=9876, path="/health", requests=100,
                    concurrent_users=10, candidate_commit=SHA, report_ref=REF)
        for changes in ({"host": "example.com"}, {"host": "0.0.0.0"},
                        {"path": "/api/v1/students/"}, {"path": "//example.com"},
                        {"requests": 5001}, {"concurrent_users": 51},
                        {"port": 80}, {"candidate_commit": "not-a-sha"}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    validate(**(opts | changes))

    def test_real_local_http_requests_and_schema(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        result = measure(host="127.0.0.1", port=server.server_port, path="/health",
                         requests=100, concurrent_users=10, candidate_commit=SHA, report_ref=REF)
        self.assertEqual(result["requests"], 100)
        self.assertEqual(result["errors"], 0)
        self.assertLessEqual(result["p95_ms"], result["p99_ms"])
        self.assertEqual(result["environment"], "isolated_rec")

    def test_redirect_is_counted_as_failure_and_not_followed(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        result = measure(host="127.0.0.1", port=server.server_port,
                         path="/health/", requests=100, concurrent_users=10,
                         candidate_commit=SHA, report_ref=REF)
        self.assertEqual(result["errors"], 100)


if __name__ == "__main__":
    unittest.main()
