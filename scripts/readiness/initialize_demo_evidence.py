#!/usr/bin/env python3
"""Create a fail-closed nine-gate evidence manifest for an exact candidate SHA.

Does not claim tests were run. Does not connect to GitHub, REC, or production.
Usage: python scripts/readiness/initialize_demo_evidence.py <40-char-sha> <output.json>
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

GATES = (
    "ci", "p0_security", "tenant_isolation", "business_restore",
    "financial_integrity", "demo_e2e", "no_real_messages",
    "rollback", "demo_environment",
)
SHA_RE = re.compile(r"[0-9a-f]{40}\Z")


def make_template(sha: str) -> dict:
    if not SHA_RE.fullmatch(sha):
        raise ValueError("candidate SHA must be exactly 40 lowercase hex chars")
    return {
        "candidate_commit": sha,
        "checks": {
            name: {"status": "PENDING", "commit": sha,
                   "checked_at": None, "evidence": ""}
            for name in GATES
        },
    }


def main(args: list[str]) -> int:
    if args == ["--self-test"]:
        doc = make_template("a" * 40)
        assert len(doc["checks"]) == 9
        assert all(x["status"] == "PENDING" for x in doc["checks"].values())
        assert all(x["evidence"] == "" for x in doc["checks"].values())
        try:
            make_template("invalid")
        except ValueError:
            pass
        else:
            raise AssertionError("invalid sha accepted")
        print("4/4 evidence template tests passed")
        return 0
    if len(args) != 2:
        print("Usage: initialize_demo_evidence.py SHA output.json", file=sys.stderr)
        return 2
    try:
        doc = make_template(args[0])
        out = Path(args[1])
        if out.is_symlink() or out.exists():
            raise ValueError("output must be a new regular file, never overwrite evidence")
        with out.open("x", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    except (OSError, ValueError) as exc:
        print(f"NO_GO: {exc}", file=sys.stderr)
        return 2
    print(f"Created PENDING-only evidence template: {out}")
    print("Review and validate using scripts/readiness/evaluate_demo_gate.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
