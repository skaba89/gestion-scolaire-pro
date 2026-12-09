#!/usr/bin/env python3
"""Read-only GitHub CI evidence gate for the six GSP jobs.

Usage:
    GH_TOKEN=... python scripts/qualification/check_ci_candidate.py OWNER/REPO COMMIT_SHA
    python scripts/qualification/check_ci_candidate.py --self-test

Exit: 0 = six green on exact SHA, 1 = NO-GO, 2 = configuration/API error.
Never changes GitHub or production.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

REQUIRED = {
    "Frontend", "Backend", "Security Scan", "Browser Smoke (Playwright)",
    "Backend Tests (PostgreSQL)", "E2E Journeys (real stack)",
}
SHA = re.compile(r"^[0-9a-f]{40}$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def decide(runs: list[dict], jobs_by_run: dict[int, list[dict]], sha: str) -> dict:
    candidates = [
        r for r in runs
        if r.get("head_sha") == sha and r.get("event") in ("pull_request", "push")
        and r.get("name") == "CI"
    ]
    if not candidates:
        return {"decision": "NO_GO", "reason": "no matching CI run for exact SHA", "jobs": {}}
    run = max(candidates, key=lambda x: (x.get("run_attempt", 0), x.get("id", 0)))
    jobs = jobs_by_run.get(run["id"], [])
    by_name = {j.get("name"): j for j in jobs if j.get("name") in REQUIRED}
    evidence = {
        name: {
            "status": by_name[name].get("status", "missing") if name in by_name else "missing",
            "conclusion": by_name[name].get("conclusion") if name in by_name else None,
        }
        for name in sorted(REQUIRED)
    }
    green = all(e["status"] == "completed" and e["conclusion"] == "success"
                for e in evidence.values())
    return {
        "decision": "GO_CI" if green else "NO_GO",
        "sha": sha, "run_id": run["id"],
        "run_url": run.get("html_url"),
        "jobs": evidence,
        "note": "GO_CI is not GO_DEMO, GO_REC or approval to deploy.",
    }


def api(path: str, token: str) -> dict:
    request = urllib.request.Request(
        "https://api.github.com" + path,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "gsp-readonly-qualification",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def self_test() -> None:
    sha = "a" * 40
    run = {"id": 7, "name": "CI", "event": "pull_request",
           "head_sha": sha, "run_attempt": 1}
    ok = [{"name": n, "status": "completed", "conclusion": "success"}
          for n in REQUIRED]
    assert decide([run], {7: ok}, sha)["decision"] == "GO_CI"
    assert decide([run], {7: ok[:-1]}, sha)["decision"] == "NO_GO"
    assert decide([run], {7: [{**ok[0], "conclusion": "failure"}, *ok[1:]]},
                  sha)["decision"] == "NO_GO"
    assert decide([run], {7: ok}, "b" * 40)["decision"] == "NO_GO"
    assert decide([run], {7: [{**ok[0], "status": "in_progress"}, *ok[1:]]},
                  sha)["decision"] == "NO_GO"
    print("5/5 CI gate tests passed")


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        self_test()
        return 0
    if len(argv) != 2 or not REPO.fullmatch(argv[0]) or not SHA.fullmatch(argv[1]):
        print("Usage: check_ci_candidate.py OWNER/REPO 40_CHAR_LOWERCASE_SHA", file=sys.stderr)
        return 2
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("GH_TOKEN or GITHUB_TOKEN required (read-only actions permission)", file=sys.stderr)
        return 2
    repo, sha = argv
    try:
        # Github returns a max of 100 recent matching runs; fail closed if absent.
        runs = api("/repos/" + repo + "/actions/runs?" +
                   urllib.parse.urlencode({"head_sha": sha, "per_page": 100}), token)
        relevant = [r for r in runs.get("workflow_runs", [])
                    if r.get("head_sha") == sha and r.get("name") == "CI"
                    and r.get("event") in ("pull_request", "push")]
        if not relevant:
            result = decide([], {}, sha)
        else:
            latest = max(relevant, key=lambda x: (x.get("run_attempt", 0), x.get("id", 0)))
            jobs = api(f"/repos/{repo}/actions/runs/{latest['id']}/jobs?per_page=100", token)
            # Fail closed if GitHub pagination would hide required jobs.
            if jobs.get("total_count", 0) > len(jobs.get("jobs", [])):
                raise ValueError("job list incomplete: pagination required")
            result = decide(relevant, {latest["id"]: jobs.get("jobs", [])}, sha)
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        print(json.dumps({"decision": "ERROR", "reason": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0 if result["decision"] == "GO_CI" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
