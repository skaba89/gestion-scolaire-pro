#!/usr/bin/env python3
"""Read-only operational P0/P1 release evidence gate (NOT a demo gate).

The evidence comes from REAL, independently reviewed QA / REC exercises.
This program validates metadata only; it never authenticates the references
or performs deployments. A PASS is not permission to deploy production.

Usage: python scripts/readiness/evaluate_operational_p0_p1.py --evidence evidence.json
Return: 0 = READY_FOR_HUMAN_REVIEW, 1 = NO_GO, 2 = invalid input.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

SHA = re.compile(r"[0-9a-f]{40}\Z")
REQUIRED = {
    "ci": "Six CI jobs on the candidate SHA",
    "mobile_money": "Idempotency/reconciliation/20 concurrent initiations",
    "tenant_isolation": "NOBYPASSRLS, negative API and 10 E2E repeats",
    "security": "RBAC, secrets, dependency findings and P0 risk review",
    "restore": "Independent PostgreSQL restore and application recovery",
    "financial_integrity": "Invoice/payment reconciliation after restore",
    "performance": "Measured p95/p99/error rate and concurrent load",
    "rollback": "Rollback verified on isolated REC",
    "observability": "Alerts, dashboards, logs, backup monitoring verified",
}
FRESHNESS_HOURS = 72


def parse_time(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("checked_at must be nonempty ISO-8601 datetime")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("checked_at must be ISO-8601") from exc
    if dt.tzinfo is None:
        raise ValueError("checked_at must include a timezone")
    return dt.astimezone(timezone.utc)


def evaluate(source: object, *, now: datetime | None = None) -> dict:
    if not isinstance(source, dict):
        raise ValueError("JSON root must be object")
    sha = source.get("candidate_commit")
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("candidate_commit must be full lowercase SHA")
    checks = source.get("checks")
    if not isinstance(checks, dict) or set(checks) - set(REQUIRED):
        raise ValueError("checks must be an object with known keys only")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    results = {}
    for key in REQUIRED:
        c = checks.get(key)
        errors = []
        if not isinstance(c, dict):
            c = {}
            errors.append("missing evidence")
        if c.get("status") != "PASS":
            errors.append("status is not PASS")
        if c.get("commit") != sha:
            errors.append("different candidate SHA")
        ref = c.get("evidence")
        if not isinstance(ref, str) or len(ref.strip()) < 12:
            errors.append("missing evidence reference")
        else:
            # Evidence may be a GitHub CI URL or an HTTPS evidence archive.
            # Reject local files, script URIs, embedded credentials and
            # malformed references; this does NOT authenticate the artifact.
            try:
                parsed = urlsplit(ref.strip())
                if (parsed.scheme != "https" or not parsed.hostname
                        or parsed.username or parsed.password
                        or parsed.hostname in ("localhost", "127.0.0.1")):
                    errors.append("evidence reference must be an HTTPS URL without credentials")
            except ValueError:
                errors.append("malformed evidence URL")
        if c.get("reviewed_by") in (None, "") or not isinstance(c.get("reviewed_by"), str):
            errors.append("independent reviewer missing")
        try:
            age = (now - parse_time(c.get("checked_at"))).total_seconds() / 3600
            if age < -0.0833:
                errors.append("evidence from future")
            if age > FRESHNESS_HOURS:
                errors.append("evidence older than 72h")
        except ValueError as exc:
            errors.append(str(exc))
        results[key] = {"status": "BLOCKED" if errors else "PASS", "reasons": errors}
    blocked = [key for key, value in results.items() if value["status"] != "PASS"]
    return {
        "decision": "NO_GO" if blocked else "READY_FOR_HUMAN_REVIEW",
        "candidate_commit": sha,
        "passed": len(REQUIRED) - len(blocked),
        "required": len(REQUIRED),
        "blocked": blocked,
        "checks": results,
        "scope": "Production operational readiness metadata only; not a deployment authorization",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.evidence.is_symlink() or args.evidence.stat().st_size > 65536:
            raise ValueError("Evidence file must be regular and under 64 KiB")
        document = json.loads(args.evidence.read_text(encoding="utf-8"))
        result = evaluate(document)
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID_INPUT", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["decision"] == "READY_FOR_HUMAN_REVIEW" else 1


if __name__ == "__main__":
    raise SystemExit(main())
