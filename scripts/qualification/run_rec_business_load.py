#!/usr/bin/env python3
"""Charge par parcours métier sur une REC isolée (loopback, données fictives).

Reprend l'outil des campagnes des 7 et 12 décembre 2026, qui n'existait que sur le serveur de REC,
et corrige les défauts de mesure suivants :

- les refus 429 ATTENDUS (établissement au-dessus de son quota) ont leur propre parcours et leur
  propre compteur : ni comptés comme des pannes, ni retirés du rapport ;
- un parcours dont les listes reviennent vides est signalé « non représentatif » ;
- la saturation de l'hôte est relevée pendant chaque mesure, et la part de CPU consommée HORS des
  conteneurs de la REC est isolée : sur un serveur partagé, elle dit si le palier est exploitable ;
- un échantillonnage Docker absent ou interrompu bloque le verdict : un PASS requiert une
  observation exploitable de la REC. Les mesures partielles restent dans le rapport.

Chaque utilisateur virtuel a son jeton de rôle et sa propre adresse de test (198.18.0.0/15). Aucune
dérogation de limite de débit n'est utilisée.

Exemple :
  run_rec_business_load.py --credentials creds.json --candidate <sha40> \
      --users 10 25 50 --duration 60 --containers gsp-rec- --out campagne.json
"""
from __future__ import annotations

import argparse
import http.client
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

LOOPBACK = ("127.0.0.1", "::1", "localhost")
LIMITS = {"p95_ms": 1000, "p99_ms": 2500, "error_rate_pct": 1.0}
# Au-delà, l'hôte était occupé par autre chose que la REC : mesure à refaire, pas à interpréter.
MAX_FOREIGN_CPU_PCT = 40.0


# ── Calculs (sans réseau, testés unitairement) ───────────────────────────────

def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(q * len(ordered)) - 1)], 1)


def summarize(samples: list[dict]) -> dict:
    """Chaque échantillon : step, status, ms, expected (statut attendu ?), rows (None si non listé)."""
    latencies = [s["ms"] for s in samples]
    errors = [s for s in samples if not s["expected"]]
    statuses: dict[str, int] = {}
    for s in samples:
        statuses[str(s["status"])] = statuses.get(str(s["status"]), 0) + 1
    return {
        "requests": len(samples),
        "errors": len(errors),
        "error_rate_pct": round(100 * len(errors) / len(samples), 3) if samples else None,
        "expected_refusals": sum(1 for s in samples if s["expected"] and s["status"] >= 400),
        "p50_ms": percentile(latencies, .50), "p95_ms": percentile(latencies, .95),
        "p99_ms": percentile(latencies, .99), "max_ms": round(max(latencies), 1) if latencies else None,
        "status": statuses,
    }


def empty_lists(samples: list[dict]) -> list[str]:
    """Étapes de liste n'ayant JAMAIS renvoyé de ligne : leur latence ne prouve rien."""
    seen: dict[str, int] = {}
    for s in samples:
        if s["rows"] is not None and s["status"] < 400:
            seen[s["step"]] = max(seen.get(s["step"], 0), s["rows"])
    return sorted(step for step, rows in seen.items() if rows == 0)


def verdict(overall: dict, empty: list[str], host: dict) -> tuple[str, list[str]]:
    """PASS / FAIL, ou BLOCKED quand la mesure elle-même n'est pas exploitable."""
    blocked = []
    if not overall["requests"]:
        blocked.append("aucune requête mesurée")
    if empty:
        blocked.append("listes vides : " + ", ".join(empty))
    if host.get("sampling_error"):
        blocked.append("échantillonnage de l’hôte incomplet : " + host["sampling_error"])
    foreign = host.get("foreign_cpu_pct_avg")
    if foreign is None:
        blocked.append("saturation de l'hôte non relevée")
    elif foreign > MAX_FOREIGN_CPU_PCT:
        blocked.append(f"hôte occupé à {foreign} % par d'autres services")
    if blocked:
        return "BLOCKED", blocked
    reasons = [f"{k} = {overall[k]} > {limit}" for k, limit in LIMITS.items() if overall[k] > limit]
    return ("FAIL" if reasons else "PASS"), reasons


def rows_in(payload) -> int | None:
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for key in ("items", "data"):
            if isinstance(payload.get(key), list):
                return len(payload[key])
    return None


# ── Hôte ─────────────────────────────────────────────────────────────────────

def _cpu_times() -> tuple[int, int]:
    fields = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(fields), fields[3] + fields[4]  # total, inactif


def _swap_io() -> int:
    stat = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    return int(stat["pswpin"]) + int(stat["pswpout"])


def _meminfo() -> dict[str, int]:
    return {k: int(v.split()[0]) // 1024 for k, v in
            (line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())}


class HostSampler(threading.Thread):
    """Relève l'hôte et les conteneurs de la REC pendant une mesure."""

    def __init__(self, prefix: str):
        super().__init__(daemon=True)
        self.prefix, self.points, self._halt = prefix, [], threading.Event()
        self.sampling_error: str | None = None

    def _containers(self) -> dict[str, dict]:
        out = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemPerc}}"],
            capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            raise RuntimeError(f"docker stats a échoué (code {out.returncode})")
        found = {}
        for line in out.stdout.splitlines():
            name, cpu, mem = line.split("\t")
            if name.startswith(self.prefix):
                values = {"cpu_pct": float(cpu.rstrip("%")), "mem_pct": float(mem.rstrip("%"))}
                if any(not math.isfinite(value) or value < 0 for value in values.values()):
                    raise RuntimeError("métriques Docker non valides")
                found[name[len(self.prefix):]] = values
        if not found:
            raise RuntimeError("aucun conteneur REC détecté")
        return found

    def run(self):
        # Un thread d'observation arrêté prématurément ne doit jamais laisser
        # un rapport PASS basé sur les seuls échantillons précédents.
        try:
            self._sample()
        except RuntimeError as exc:
            self.sampling_error = str(exc)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            self.sampling_error = type(exc).__name__

    def _sample(self):
        cores = os.cpu_count() or 1
        while not self._halt.is_set():
            total0, idle0 = _cpu_times()
            own0 = sum(os.times()[:2])
            t0 = time.monotonic()
            containers = self._containers()  # dure 1 à 2 s : sert d'intervalle de mesure
            self._halt.wait(1)
            total1, idle1 = _cpu_times()
            elapsed = time.monotonic() - t0
            busy = 100 * (1 - (idle1 - idle0) / max(1, total1 - total0))
            rec = sum(c["cpu_pct"] for c in containers.values()) / cores
            injector = 100 * (sum(os.times()[:2]) - own0) / elapsed / cores
            mem = _meminfo()
            self.points.append({
                "load1": os.getloadavg()[0], "host_cpu_pct": busy, "rec_cpu_pct": rec, "injector_cpu_pct": injector,
                "foreign_cpu_pct": max(0.0, busy - rec - injector), "mem_available_mb": mem["MemAvailable"],
                "swap_used_mb": mem["SwapTotal"] - mem["SwapFree"], "containers": containers})

    def stop(self) -> dict:
        self._halt.set()
        self.join(timeout=40)
        host = aggregate_host(self.points)
        if self.is_alive():
            host["sampling_error"] = "arrêt de l’échantillonnage non confirmé"
        elif self.sampling_error:
            host["sampling_error"] = self.sampling_error
        return host


def aggregate_host(points: list[dict]) -> dict:
    if not points:
        return {}
    avg = lambda key: round(sum(p[key] for p in points) / len(points), 1)  # noqa: E731
    containers: dict[str, dict] = {}
    for p in points:
        for name, values in p["containers"].items():
            top = containers.setdefault(name, {"cpu_pct_max": 0.0, "mem_pct_max": 0.0})
            top["cpu_pct_max"] = max(top["cpu_pct_max"], values["cpu_pct"])
            top["mem_pct_max"] = max(top["mem_pct_max"], values["mem_pct"])
    return {"points": len(points), "load1_max": round(max(p["load1"] for p in points), 2),
            **{f"{k}_avg": avg(k) for k in ("host_cpu_pct", "rec_cpu_pct", "injector_cpu_pct", "foreign_cpu_pct")},
            "mem_available_mb_min": min(p["mem_available_mb"] for p in points),
            "swap_used_mb_max": max(p["swap_used_mb"] for p in points), "containers": containers}


# ── Client HTTP et parcours ──────────────────────────────────────────────────

class Client:
    def __init__(self, base: urllib.parse.SplitResult, token: str = "", tenant: str = "", ip: str = "198.18.255.1"):
        self.base, self.token, self.tenant, self.ip = base, token, tenant, ip
        self.conn = None

    def call(self, method: str, path: str, body=None, headers=None, form=None):
        h = {"Accept": "application/json", "X-Forwarded-For": self.ip, **(headers or {})}
        if self.token:
            h |= {"Authorization": f"Bearer {self.token}", "X-Tenant-ID": self.tenant}
        data = None
        if form is not None:
            data, h["Content-Type"] = urllib.parse.urlencode(form), "application/x-www-form-urlencoded"
        elif body is not None:
            data, h["Content-Type"] = json.dumps(body), "application/json"
        start = time.perf_counter()
        try:
            if self.conn is None:
                self.conn = http.client.HTTPConnection(self.base.hostname, self.base.port, timeout=30)
            self.conn.request(method, self.base.path.rstrip("/") + path, body=data, headers=h)
            response = self.conn.getresponse()
            raw, status = response.read(), response.status
        except (OSError, http.client.HTTPException):  # coupure ou délai : compté comme une erreur
            self.conn.close()
            self.conn = None
            raw, status = b"", 599
        ms = (time.perf_counter() - start) * 1000
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = None
        return status, ms, payload


class VU:
    """Utilisateur virtuel : exécute une étape et enregistre le résultat."""

    def __init__(self, client: Client, students: list[str], record):
        self.client, self.students, self._record = client, students, record

    def step(self, name, method, path, body=None, headers=None, expect=None, lists=False):
        status, ms, payload = self.client.call(method, path, body, headers)
        expected = expect(status, payload) if expect else status < 400
        self._record({"step": name, "status": status, "ms": ms, "expected": expected,
                      "rows": rows_in(payload) if lists else None})
        return status, payload

    def student(self):
        return random.choice(self.students)


def new_student():
    return {"first_name": "Charge", "last_name": f"Fictif{random.randint(1, 99999)}", "gender": "FEMALE",
            "registration_number": f"LOAD-{uuid.uuid4().hex[:10]}", "date_of_birth": "2012-03-04"}


def quota_refusal(status, payload) -> bool:
    """Le seul 429 attendu est celui du quota ; un 429 de limite de débit reste une erreur."""
    return status == 429 and isinstance(payload, dict) and payload.get("error") == "QUOTA_EXCEEDED"


def j_admissions(vu):
    vu.step("admissions.stats", "GET", "/admissions/stats/")
    status, payload = vu.step("admissions.create_student", "POST", "/students/", new_student())
    if status in (200, 201) and isinstance(payload, dict) and payload.get("id"):
        vu.step("admissions.read_new_student", "GET", f"/students/{payload['id']}/")


def j_admissions_over_quota(vu):
    vu.step("over_quota.create_student", "POST", "/students/", new_student(), expect=quota_refusal)


def j_records(vu):
    sid = vu.student()
    vu.step("records.list", "GET", "/students/?limit=50", lists=True)
    vu.step("records.detail", "GET", f"/students/{sid}/")
    vu.step("records.grades", "GET", f"/grades/?student_id={sid}&page_size=50", lists=True)


def j_grades_attendance(vu):
    vu.step("grades.list", "GET", "/grades/?page_size=50", lists=True)
    vu.step("attendance.list", "GET", "/attendance/?limit=50", lists=True)
    vu.step("attendance.stats", "GET", "/attendance/stats/")


def j_parent(vu):
    vu.step("parent.children", "GET", "/parents/children/", lists=True)
    vu.step("parent.dashboard", "GET", "/parents/dashboard/")
    vu.step("parent.grades", "GET", "/parents/grades/", lists=True)
    vu.step("parent.invoices", "GET", "/payments/invoices/?page_size=50", lists=True)


def j_billing(vu):
    status, payload = vu.step("billing.create_invoice", "POST", "/payments/invoices/", {
        "student_id": vu.student(), "invoice_number": f"LD-{uuid.uuid4().hex[:10]}", "total_amount": 300000,
        "notes": "charge REC (fictif)"})
    if status == 201 and isinstance(payload, dict):
        key = str(uuid.uuid4())
        vu.step("billing.register_payment", "POST", "/payments/register/", {
            "invoice_id": payload["invoice_id"], "amount": 100000, "method": "CASH",
            "reference": f"LD-{key[:12]}"}, {"X-Idempotency-Key": key})
    vu.step("billing.list_invoices", "GET", "/payments/invoices/?page_size=50", lists=True)


def j_exports(vu):
    vu.step("exports.finance_overview", "GET", "/payments/overview/")
    vu.step("exports.payments_csv", "GET", "/payments/export/")
    vu.step("exports.dashboard_kpis", "GET", "/analytics/dashboard-kpis/")


# parcours → (établissement, rôle, fonction, temps de réflexion en s). Encaissements et créations :
# un agent n'en saisit pas plus de 10 par minute (limite produit de /payments/register/).
SLOW, FAST = (6.5, 7.5), (0.2, 0.6)
JOURNEYS = {
    "admissions": ("witness", "admin", j_admissions, SLOW),
    "admissions_over_quota": ("uls", "admin", j_admissions_over_quota, SLOW),
    "student_records": ("uls", "secretary", j_records, FAST),
    "grades_attendance": ("uls", "teacher", j_grades_attendance, FAST),
    "parent_access": ("uls", "parent", j_parent, FAST),
    "manual_billing": ("uls", "accountant", j_billing, SLOW),
    "exports_dashboards": ("uls", "director", j_exports, FAST),
}


def login(base, credentials, school, role) -> tuple[str, str]:
    account, client = credentials[school][role], Client(base)
    for _ in range(8):
        status, _, payload = client.call("POST", "/auth/login/", form={
            "username": account["email"], "password": account["password"]})
        if status == 200 and payload.get("access_token"):
            return payload["access_token"], credentials[school]["id"]
        if status != 429:
            break
        time.sleep(15)
    raise SystemExit(f"connexion impossible : {school}/{role} (HTTP {status})")


def run_journey(name, users, duration, base, tokens, students, prefix) -> dict:
    school, role, fn, (low, high) = JOURNEYS[name]
    token, tenant = tokens[(school, role)]
    samples, lock = [], threading.Lock()
    stop = time.monotonic() + duration

    def record(sample):
        with lock:
            samples.append(sample)

    def worker(i):
        idx = i + 250 * (1 + list(JOURNEYS).index(name))
        vu = VU(Client(base, token, tenant, f"198.18.{idx // 250}.{idx % 250 + 1}"), students, record)
        while time.monotonic() < stop:
            fn(vu)
            time.sleep(random.uniform(low, high))

    sampler, swap0, t0 = HostSampler(prefix), _swap_io(), time.monotonic()
    sampler.start()
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(users)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - t0
    host = sampler.stop()
    host["swap_pages_moved"] = _swap_io() - swap0
    overall, empty = summarize(samples), empty_lists(samples)
    status, reasons = verdict(overall, empty, host)
    return {"journey": name, "role": role, "users": users, "duration_s": round(elapsed, 1),
            "throughput_rps": round(len(samples) / elapsed, 1), "verdict": status, "reasons": reasons,
            "overall": overall, "empty_lists": empty,
            "steps": {s: summarize([x for x in samples if x["step"] == s]) for s in sorted({x["step"] for x in samples})},
            "host": host}


def parse_args(argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", default="http://127.0.0.1:18080/api/api/v1")
    ap.add_argument("--credentials", type=Path, required=True, help="comptes fictifs de la REC (jamais versionnés)")
    ap.add_argument("--candidate", required=True, help="SHA complet de la version mesurée")
    ap.add_argument("--users", type=int, nargs="+", default=[10, 25, 50], choices=[10, 25, 50])
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--journeys", nargs="+", default=list(JOURNEYS), choices=list(JOURNEYS))
    ap.add_argument("--containers", default="gsp-rec-", help="préfixe des conteneurs de la REC")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    args.base = urllib.parse.urlsplit(args.base_url)
    if args.base.scheme != "http" or args.base.hostname not in LOOPBACK or not args.base.port:
        ap.error("REC locale uniquement : http://127.0.0.1:<port>/...")
    if not re.fullmatch(r"[0-9a-f]{40}", args.candidate):
        ap.error("--candidate attend un SHA de 40 caractères")
    if not args.containers.strip():
        ap.error("--containers attend un préfixe REC non vide")
    if not 10 <= args.duration <= 600:
        ap.error("--duration entre 10 et 600 s")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    credentials = json.loads(args.credentials.read_text())
    needed = {JOURNEYS[n][:2] for n in args.journeys} | {("uls", "admin")}
    tokens = {}
    for school, role in sorted(needed):
        tokens[(school, role)] = login(args.base, credentials, school, role)
        time.sleep(2)  # limite de débit de la connexion
    _, _, payload = Client(args.base, *tokens[("uls", "admin")]).call("GET", "/students/?limit=100")
    listed = payload if isinstance(payload, list) else (payload or {}).get("items", [])
    students = [s["id"] for s in listed][:30]
    if not students:
        raise SystemExit("aucun élève fictif : jeu de données absent")

    report = {"candidate_commit": args.candidate, "environment": "isolated_rec", "data_kind": "synthetic",
              "limits": LIMITS, "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "runs": []}
    for users in args.users:
        for name in args.journeys:
            run = run_journey(name, users, args.duration, args.base, tokens, students, args.containers)
            report["runs"].append(run)
            o, h = run["overall"], run["host"]
            print(f"{run['verdict']:<7} {users:>3} VU {name:<22} req={o['requests']:>5} err={o['error_rate_pct']}% "
                  f"refus_attendus={o['expected_refusals']} p95={o['p95_ms']} p99={o['p99_ms']} "
                  f"rps={run['throughput_rps']} autres_cpu={h.get('foreign_cpu_pct_avg')}% {'; '.join(run['reasons'])}",
                  flush=True)
            args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
            time.sleep(5)
    report["ended_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 0 if all(r["verdict"] == "PASS" for r in report["runs"]) else 1


if __name__ == "__main__":
    sys.exit(main())
