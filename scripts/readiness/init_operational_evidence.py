#!/usr/bin/env python3
"""Generate a PENDING-only operational P0/P1 evidence manifest, not a demo.

Usage:
 python scripts/readiness/init_operational_evidence.py COMMIT_SHA new-evidence.json
No network, no production access, no claimed test result, no overwrite.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

GATES = ("ci", "mobile_money", "tenant_isolation", "security", "restore",
         "financial_integrity", "performance", "rollback", "observability")
SHA = re.compile(r"[0-9a-f]{40}\Z")


def manifest(sha: str) -> dict:
    if not SHA.fullmatch(sha):
        raise ValueError("candidate SHA must be 40 lowercase hex digits")
    return {
        "candidate_commit": sha,
        "checks": {
            name: {"status": "PENDING", "commit": sha,
                   "checked_at": None, "evidence": "", "reviewed_by": ""}
            for name in GATES
        },
    }


def main(args: list[str]) -> int:
    if args == ["--self-test"]:
        sample = manifest("a" * 40)
        assert len(sample["checks"]) == 9
        assert all(g["status"] == "PENDING" for g in sample["checks"].values())
        assert all(not g["evidence"] and not g["reviewed_by"] for g in sample["checks"].values())
        try:
            manifest("not-a-sha")
        except ValueError:
            pass
        else:
            raise AssertionError("invalid sha accepted")
        print("4/4 operational manifest self-tests passed")
        return 0
    if len(args) != 2:
        print("Usage: init_operational_evidence.py SHA new-evidence.json", file=sys.stderr)
        return 2
    try:
        record = manifest(args[0])
        target = Path(args[1])
        if target.is_symlink() or target.exists():
            raise ValueError("refusing to overwrite an existing manifest")
        with target.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except (OSError, ValueError) as exc:
        print(f"NO_GO: {exc}", file=sys.stderr)
        return 2
    print("Created operational evidence template with nine PENDING gates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
