"""scripts/qualification/run_rec_business_load.py : ce que le rapport de charge affirme.

Trois défauts des campagnes des 7 et 12 décembre 2026 sont verrouillés ici : refus de quota comptés
comme des pannes, parcours mesurés sur des tables vides, hôte partagé saturé par d'autres services.
Aucun réseau ni REC : serveur HTTP local jetable.
"""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "qualification" / "run_rec_business_load.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="dépôt complet requis (scripts/qualification)")

if SCRIPT.exists():
    _spec = importlib.util.spec_from_file_location("run_rec_business_load", SCRIPT)
    load = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(load)

CALM = {"foreign_cpu_pct_avg": 5.0}
SHA = "a" * 40


def _sample(status=200, ms=100.0, expected=None, rows=None, step="s"):
    return {"step": step, "status": status, "ms": ms, "rows": rows,
            "expected": status < 400 if expected is None else expected}


def test_expected_refusals_are_shown_but_are_not_errors():
    result = load.summarize([_sample(), _sample(429, expected=True), _sample(429, expected=False)])
    assert (result["requests"], result["errors"], result["expected_refusals"]) == (3, 1, 1)
    assert result["status"] == {"200": 1, "429": 2}


@pytest.mark.parametrize("status, payload, expected", [
    (429, {"error": "QUOTA_EXCEEDED"}, True),
    (429, {"error": "Rate limit exceeded"}, False),
    (429, None, False),
    (201, {"id": "x"}, False),  # le quota n'a pas tenu : c'est une erreur
])
def test_only_the_quota_refusal_is_expected(status, payload, expected):
    assert load.quota_refusal(status, payload) is expected


def test_a_list_that_is_always_empty_blocks_the_verdict():
    samples = [_sample(rows=0, step="grades.list"), _sample(rows=0, step="grades.list"),
               _sample(rows=0, step="x"), _sample(rows=3, step="x"), _sample(step="stats")]
    assert load.empty_lists(samples) == ["grades.list"]
    status, reasons = load.verdict(load.summarize(samples), ["grades.list"], CALM)
    assert status == "BLOCKED" and "grades.list" in reasons[0]


@pytest.mark.parametrize("host, expected", [
    (CALM, "PASS"), ({"foreign_cpu_pct_avg": 60.0}, "BLOCKED"), ({}, "BLOCKED")])
def test_a_host_busy_with_other_services_blocks_the_verdict(host, expected):
    assert load.verdict(load.summarize([_sample()]), [], host)[0] == expected


@pytest.mark.parametrize("samples, expected", [
    ([_sample(ms=1000)], "PASS"),
    ([_sample(ms=1001)], "FAIL"),
    ([_sample()] * 98 + [_sample(500)] * 2, "FAIL"),
])
def test_published_limits(samples, expected):
    assert load.verdict(load.summarize(samples), [], CALM)[0] == expected


def test_nothing_measured_is_never_a_pass():
    assert load.verdict(load.summarize([]), [], CALM)[0] == "BLOCKED"


def test_host_aggregation():
    point = {"load1": 2.0, "host_cpu_pct": 60.0, "rec_cpu_pct": 40.0, "injector_cpu_pct": 10.0,
             "foreign_cpu_pct": 10.0, "mem_available_mb": 900, "swap_used_mb": 100,
             "containers": {"api-1": {"cpu_pct": 250.0, "mem_pct": 50.0}}}
    other = {**point, "load1": 4.0, "foreign_cpu_pct": 20.0, "mem_available_mb": 700,
             "containers": {"api-1": {"cpu_pct": 300.0, "mem_pct": 40.0}}}
    host = load.aggregate_host([point, other])
    assert (host["load1_max"], host["foreign_cpu_pct_avg"], host["mem_available_mb_min"]) == (4.0, 15.0, 700)
    assert host["containers"]["api-1"] == {"cpu_pct_max": 300.0, "mem_pct_max": 50.0}


@pytest.mark.parametrize("extra", [
    ["--base-url", "https://academy-guineenne.org/api"], ["--base-url", "http://10.0.0.1:80/api"],
    ["--base-url", "http://127.0.0.1/api"], ["--candidate", "11b5a1d4"], ["--users", "500"]])
def test_only_a_local_rec_is_accepted(extra):
    with pytest.raises(SystemExit):
        load.parse_args(["--credentials", "x", "--candidate", SHA, "--out", "y", *extra])


@pytest.fixture
def school():
    """API factice : liste remplie, création refusée pour quota, coupure sur /broken/."""
    class Handler(BaseHTTPRequestHandler):
        def _answer(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path.endswith("/broken/"):
                self.connection.close()
                return
            self._answer(200, {"items": [{"id": "1"}]})

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self._answer(429, {"error": "QUOTA_EXCEEDED"})

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield urlsplit(f"http://127.0.0.1:{server.server_port}/api")
    server.shutdown()


def test_steps_against_a_real_http_server(school):
    samples = []
    vu = load.VU(load.Client(school, "jeton", "tenant"), ["1"], samples.append)
    load.j_admissions_over_quota(vu)
    vu.step("liste", "GET", "/x/", lists=True)
    vu.step("coupure", "GET", "/broken/")
    vu.step("reprise", "GET", "/x/")
    assert [(s["step"], s["status"], s["expected"], s["rows"]) for s in samples] == [
        ("over_quota.create_student", 429, True, None), ("liste", 200, True, 1),
        ("coupure", 599, False, None), ("reprise", 200, True, None)]
