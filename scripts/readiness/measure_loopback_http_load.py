#!/usr/bin/env python3
"""Mesure HTTP réelle sur une stack locale et isolée — aucun accès production.

N'autorise QUE 127.0.0.1/::1, GET, endpoint de santé autorisé, sans redirect,
identifiants, cookies, données élève, ni envoi externe. La provenance REC et
l'isolation doivent être prouvées séparément par un opérateur.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import http.client
import json
import math
from pathlib import Path
import statistics
import sys
import time

ALLOWED_HOSTS = ("127.0.0.1", "::1")
ALLOWED_PATHS = ("/health", "/health/", "/api/v1/health", "/api/v1/health/")
MAX_REQUESTS = 5000
MAX_CONCURRENCY = 50


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    index = math.ceil(q * len(values)) - 1
    return round(values[max(0, index)], 3)


def validate(*, host: str, port: int, path: str, requests: int, concurrent_users: int,
             candidate_commit: str, report_ref: str) -> None:
    if host not in ALLOWED_HOSTS or path not in ALLOWED_PATHS:
        raise ValueError("hôte et chemin autorisés : loopback et endpoint santé uniquement")
    if type(port) is not int or not (1024 <= port <= 65535):
        raise ValueError("port loopback invalide (1024..65535)")
    if type(requests) is not int or not (100 <= requests <= MAX_REQUESTS):
        raise ValueError("nombre de requêtes hors bornes (100..5000)")
    if type(concurrent_users) is not int or not (10 <= concurrent_users <= MAX_CONCURRENCY):
        raise ValueError("concurrence hors bornes (10..50)")
    if concurrent_users > requests:
        raise ValueError("plus de workers que de requêtes")
    if (len(candidate_commit) != 40
            or any(c not in "0123456789abcdef" for c in candidate_commit)):
        raise ValueError("commit SHA40 invalide")
    if not report_ref or len(report_ref.strip()) < 12:
        raise ValueError("référence de rapport expurgée manquante")


def probe(host: str, port: int, path: str) -> tuple[bool, float]:
    start = time.perf_counter()
    conn = http.client.HTTPConnection(host, port, timeout=3.0)
    try:
        conn.request("GET", path, headers={"Accept": "application/json", "Connection": "close"})
        response = conn.getresponse()
        # Do not follow redirects, so an attacker cannot redirect to an external host.
        response.read(1024)
        return 200 <= response.status < 300, (time.perf_counter() - start) * 1000
    except (OSError, TimeoutError, http.client.HTTPException):
        return False, (time.perf_counter() - start) * 1000
    finally:
        conn.close()


def measure(*, host: str, port: int, path: str, requests: int, concurrent_users: int,
            candidate_commit: str, report_ref: str) -> dict:
    validate(host=host, port=port, path=path, requests=requests,
             concurrent_users=concurrent_users, candidate_commit=candidate_commit,
             report_ref=report_ref)
    timings: list[float] = []
    errors = 0
    with ThreadPoolExecutor(max_workers=concurrent_users) as pool:
        futures = [pool.submit(probe, host, port, path) for _ in range(requests)]
        for future in as_completed(futures):
            ok, elapsed = future.result()
            timings.append(elapsed)
            if not ok:
                errors += 1
    # Field contract matches scripts/readiness/evaluate_rec_performance.py.
    return {
        "environment": "isolated_rec", "data_kind": "synthetic",
        "candidate_commit": candidate_commit, "requests": requests,
        "errors": errors, "p95_ms": percentile(timings, 0.95),
        "p99_ms": percentile(timings, 0.99),
        "concurrent_users": concurrent_users, "report_ref": report_ref,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", choices=ALLOWED_HOSTS, default="127.0.0.1")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--path", choices=ALLOWED_PATHS, default="/health")
    p.add_argument("--requests", type=int, default=100)
    p.add_argument("--concurrency", type=int, default=10)
    p.add_argument("--candidate-commit", required=True)
    p.add_argument("--report-ref", required=True)
    args = p.parse_args(argv)
    try:
        result = measure(host=args.host, port=args.port, path=args.path,
                         requests=args.requests, concurrent_users=args.concurrency,
                         candidate_commit=args.candidate_commit, report_ref=args.report_ref)
    except ValueError as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
