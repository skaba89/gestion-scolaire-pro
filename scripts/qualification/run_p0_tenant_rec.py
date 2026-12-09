#!/usr/bin/env python3
"""Repeat existing Playwright tenant isolation journeys on isolated synthetic REC.

Manual launch ONLY after verifying host, test credentials and NOBYPASSRLS.
Never launches browsers against production by default.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlparse


def preflight(env: dict[str, str]) -> list[str]:
    errors = []
    for key, value in (("GSP_TARGET_ENV", "isolated_rec"),
                       ("GSP_DATA_KIND", "synthetic"),
                       ("GSP_REC_APPROVED", "YES"),
                       ("GSP_RLS_ROLE", "NOBYPASSRLS")):
        if env.get(key) != value:
            errors.append(f"{key} must equal {value}")
    raw = env.get("GSP_REC_BASE_URL", "")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        errors.append("GSP_REC_BASE_URL must be an explicit absolute URL")
    elif parsed.hostname.lower() not in ("localhost", "127.0.0.1", "::1"):
        # Remote REC is intentionally NOT authorized by this runner.
        errors.append("remote REC not supported by this safe local runner")
    if parsed.username or parsed.password:
        errors.append("credentials must not be embedded in REC URL")
    return errors


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        good = {"GSP_TARGET_ENV": "isolated_rec", "GSP_DATA_KIND": "synthetic",
                "GSP_REC_APPROVED": "YES", "GSP_RLS_ROLE": "NOBYPASSRLS",
                "GSP_REC_BASE_URL": "http://127.0.0.1:5173"}
        assert not preflight(good)
        assert preflight({**good, "GSP_REC_BASE_URL": "https://prod.example.com"})
        assert preflight({**good, "GSP_RLS_ROLE": "BYPASSRLS"})
        assert preflight({**good, "GSP_DATA_KIND": "real"})
        assert preflight({})
        print("5/5 tenant runner guards passed")
        return 0
    if sys.argv[1:]:
        print("Only --self-test is accepted", file=sys.stderr)
        return 2
    errors = preflight(dict(os.environ))
    if errors:
        print("NO_GO: " + "; ".join(errors), file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[2]
    test_path = "tests/e2e/journeys/02-isolation-and-roles.spec.ts"
    if not (root / test_path).is_file():
        print("NO_GO: tenant journeys not found", file=sys.stderr)
        return 2
    # The existing Playwright configuration is expected to start/point to the
    # isolated stack. Check it manually before running this test runner.
    print("P0 tenant: ten repetitions; 100% success required")
    return subprocess.call(["npx", "playwright", "test", "--config",
                            "playwright.journeys.config.ts", test_path,
                            "--repeat-each=10", "--workers=1"],
                           cwd=root)


if __name__ == "__main__":
    raise SystemExit(main())
