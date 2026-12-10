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
    def validate_url(key: str, raw: str) -> tuple[str, str, int] | None:
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            errors.append(f"{key} must be an absolute URL")
            return None
        if parsed.hostname.lower() not in ("localhost", "127.0.0.1", "::1"):
            errors.append(f"{key} must use local loopback")
        if parsed.username or parsed.password or parsed.path not in ("", "/"):
            errors.append(f"{key} must not contain credentials or path")
        if parsed.query or parsed.fragment:
            errors.append(f"{key} must not contain query or fragment")
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            errors.append(f"{key} port is invalid")
            return None
        return (parsed.scheme, parsed.hostname.lower(), port)

    expected = env.get("GSP_REC_BASE_URL", "")
    base = validate_url("GSP_REC_BASE_URL", expected)
    # Check values actually consumed by playwright.journeys.config.ts.
    frontend = validate_url("E2E_BASE_URL", env.get("E2E_BASE_URL", ""))
    api = validate_url("E2E_API_ORIGIN", env.get("E2E_API_ORIGIN", ""))
    if base and frontend and base != frontend:
        errors.append("E2E_BASE_URL must equal approved GSP_REC_BASE_URL")
    if api and api[2] == 3000:
        errors.append("E2E_API_ORIGIN must not reuse frontend port 3000")
    return errors


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        good = {"GSP_TARGET_ENV": "isolated_rec", "GSP_DATA_KIND": "synthetic",
                "GSP_REC_APPROVED": "YES", "GSP_RLS_ROLE": "NOBYPASSRLS",
                "GSP_REC_BASE_URL": "http://127.0.0.1:3000",
                "E2E_BASE_URL": "http://127.0.0.1:3000",
                "E2E_API_ORIGIN": "http://127.0.0.1:8000"}
        assert not preflight(good)
        assert preflight({**good, "GSP_REC_BASE_URL": "https://prod.example.com"})
        assert preflight({**good, "GSP_RLS_ROLE": "BYPASSRLS"})
        assert preflight({**good, "GSP_DATA_KIND": "real"})
        assert preflight({})
        assert preflight({**good, "E2E_BASE_URL": "https://prod.example.com"})
        assert preflight({**good, "E2E_API_ORIGIN": "https://prod.example.com"})
        assert preflight({**good, "E2E_BASE_URL": "http://localhost:3000"})
        assert preflight({k: v for k, v in good.items() if k != "E2E_API_ORIGIN"})
        print("9/9 tenant runner guards passed")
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
    print("P0 tenant: ten repetitions on explicitly verified local URLs; 100% success required")
    return subprocess.call(["npx", "playwright", "test", "--config",
                            "playwright.journeys.config.ts", test_path,
                            "--repeat-each=10", "--workers=1"],
                           cwd=root)


if __name__ == "__main__":
    raise SystemExit(main())
