#!/usr/bin/env python3
"""Offline evaluator of measured REC HTTP latency/error aggregates.

Aggregates must come from an actual load run on synthetic isolated REC.
This tool performs no load test or network access and cannot authenticate data.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

KEYS = {"environment", "data_kind", "candidate_commit", "requests",
        "errors", "p95_ms", "p99_ms", "concurrent_users", "report_ref"}
LIMITS = {"p95_ms": 1000, "p99_ms": 2500, "error_rate_percent": 1.0}
MIN_REQUESTS = 100
MIN_USERS = 10


def evaluate(data: object) -> dict:
    if not isinstance(data, dict) or set(data) != KEYS:
        raise ValueError("format de mesures incomplet ou champs inattendus")
    sha = data["candidate_commit"]
    if (not isinstance(sha, str) or len(sha) != 40
            or any(c not in "0123456789abcdef" for c in sha)):
        raise ValueError("SHA du candidat invalide")
    if data["environment"] != "isolated_rec" or data["data_kind"] != "synthetic":
        raise ValueError("mesures isolées sur données synthétiques uniquement")
    if not isinstance(data["report_ref"], str) or len(data["report_ref"].strip()) < 12:
        raise ValueError("référence de rapport manquante")
    try:
        ref = urlsplit(data["report_ref"].strip())
        if (ref.scheme != "https" or not ref.hostname or ref.username
                or ref.password or ref.hostname.lower() in ("localhost", "127.0.0.1", "::1")):
            raise ValueError("rapport : URL HTTPS distante sans identifiants requise")
    except ValueError as exc:
        raise ValueError("rapport : URL HTTPS valide requise") from exc
    for key in ("requests", "errors", "concurrent_users"):
        if type(data[key]) is not int or data[key] < 0:
            raise ValueError(f"{key} doit être un entier positif")
    for key in ("p95_ms", "p99_ms"):
        value = data[key]
        if type(value) not in (int, float) or not (0 <= value <= 3600000):
            raise ValueError(f"{key} doit être une durée finie positive")
    if data["errors"] > data["requests"]:
        raise ValueError("plus d'erreurs que de requêtes")
    if data["p99_ms"] < data["p95_ms"]:
        raise ValueError("p99 inférieur à p95")
    issues = []
    if data["requests"] < MIN_REQUESTS:
        issues.append("moins de 100 requêtes observées")
    if data["concurrent_users"] < MIN_USERS:
        issues.append("moins de 10 utilisateurs concurrents")
    errors_percent = 100 * data["errors"] / data["requests"] if data["requests"] else 100.0
    if errors_percent > LIMITS["error_rate_percent"]:
        issues.append("taux d'erreur > 1%")
    if data["p95_ms"] > LIMITS["p95_ms"]:
        issues.append("p95 > 1000 ms")
    if data["p99_ms"] > LIMITS["p99_ms"]:
        issues.append("p99 > 2500 ms")
    return {
        "decision": "SLO_PRECHECK_PASS_DECLARATIVE" if not issues else "BLOCKED",
        "candidate_commit": sha,
        "error_rate_percent": round(errors_percent, 4),
        "reasons": issues,
        "scope": "Contrôle d'agrégats déclarés; mesures réelles et provenance non authentifiées",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.report.is_symlink() or args.report.stat().st_size > 65536:
            raise ValueError("rapport absent, symbolique ou trop volumineux")
        result = evaluate(json.loads(args.report.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "SLO_PRECHECK_PASS_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
