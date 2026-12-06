#!/usr/bin/env python3
"""Offline consistency check for the six CI job attestations of a candidate.

No GitHub API calls: job statuses and URLs are declarations requiring human
verification on GitHub Actions. Never grants production access or GO_DEMO.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

SHA = re.compile(r"[0-9a-f]{40}\Z")
JOBS = {
    "Backend", "Backend Tests (PostgreSQL)", "Frontend", "Security Scan",
    "Browser Smoke (Playwright)", "E2E Journeys (real stack)",
}


def evaluate(data: object) -> dict:
    if not isinstance(data, dict) or set(data) != {"candidate_commit", "jobs"}:
        raise ValueError("manifest doit contenir exactement candidate_commit et jobs")
    commit = data["candidate_commit"]
    if not isinstance(commit, str) or not SHA.fullmatch(commit):
        raise ValueError("SHA du candidat invalide")
    rows = data["jobs"]
    if not isinstance(rows, list) or len(rows) != len(JOBS):
        raise ValueError("six jobs CI requis")
    names = []
    issues = []
    run_ids = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"name", "status", "conclusion", "head_sha", "run_url"}:
            raise ValueError("format de job invalide")
        name = row["name"]
        if not isinstance(name, str) or name not in JOBS:
            raise ValueError("nom de job inconnu")
        names.append(name)
        if row["head_sha"] != commit:
            issues.append(f"{name}: commit différent")
        if row["status"] != "completed" or row["conclusion"] != "success":
            issues.append(f"{name}: CI non réussie")
        url = row["run_url"]
        if not isinstance(url, str):
            issues.append(f"{name}: URL absente")
        else:
            parsed = urlparse(url)
            match = re.fullmatch(r"/skaba89/gestion-scolaire-pro/actions/runs/([0-9]+)", parsed.path)
            if (parsed.scheme != "https" or parsed.netloc != "github.com"
                    or not match or parsed.params or parsed.query or parsed.fragment):
                issues.append(f"{name}: URL GitHub invalide")
            else:
                run_ids.add(match.group(1))
    if len(set(names)) != len(JOBS):
        raise ValueError("jobs répétés ou manquants")
    if len(run_ids) != 1:
        issues.append("les six jobs doivent appartenir au même workflow run")
    return {
        "decision": "CONSISTENT_DECLARATIVE" if not issues else "BLOCKED",
        "candidate_commit": commit,
        "jobs_checked": len(rows),
        "reasons": issues,
        "scope": "Statuts déclarés seulement; URL et conclusion non authentifiées par GitHub",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ci-manifest", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.ci_manifest.is_symlink() or args.ci_manifest.stat().st_size > 65536:
            raise ValueError("manifeste symbolique ou trop volumineux")
        result = evaluate(json.loads(args.ci_manifest.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "CONSISTENT_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
