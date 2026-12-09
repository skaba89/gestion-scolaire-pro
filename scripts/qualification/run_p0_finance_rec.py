#!/usr/bin/env python3
"""P0 finance evidence runner. Executes existing PostgreSQL integration tests.

READ CAREFULLY: this is a guarded runner, not a payment provider test.
It must be invoked against an *already prepared* disposable REC database.
No real gateway calls are authorized; the underlying test suite mocks them.

Example:
 GSP_TARGET_ENV=isolated_rec GSP_DATA_KIND=synthetic GSP_PAYMENT_MODE=mock \
 GSP_REC_APPROVED=YES python scripts/qualification/run_p0_finance_rec.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def preflight(env: dict[str, str]) -> list[str]:
    requirements = {
        "GSP_TARGET_ENV": "isolated_rec",
        "GSP_DATA_KIND": "synthetic",
        "GSP_PAYMENT_MODE": "mock",
        "GSP_REC_APPROVED": "YES",
    }
    errors = [f"{key} must equal {value}" for key, value in requirements.items()
              if env.get(key) != value]
    # Do not silently use a machine's default DB configuration.
    if not env.get("DATABASE_URL") and not env.get("DATABASE_URL_SYNC"):
        errors.append("explicit REC PostgreSQL DATABASE_URL or DATABASE_URL_SYNC required")
    # These are only conservative blockers. Approval and inspection remain essential.
    for key in ("DATABASE_URL", "DATABASE_URL_SYNC"):
        url = env.get(key, "").lower()
        if url and ("prod" in url or "production" in url or "sqlite" in url):
            errors.append(f"{key} cannot point to production or sqlite")
    return errors


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        good = {
            "GSP_TARGET_ENV": "isolated_rec", "GSP_DATA_KIND": "synthetic",
            "GSP_PAYMENT_MODE": "mock", "GSP_REC_APPROVED": "YES",
            "DATABASE_URL_SYNC": "postgresql://test@localhost:5432/rec_synthetic",
        }
        assert not preflight(good)
        assert preflight({**good, "GSP_PAYMENT_MODE": "real"})
        assert preflight({**good, "DATABASE_URL_SYNC": "postgresql://x/prod"})
        assert preflight({**good, "DATABASE_URL_SYNC": "sqlite:///tmp.db"})
        assert preflight({k: v for k, v in good.items() if k != "DATABASE_URL_SYNC"})
        print("5/5 finance runner guards passed")
        return 0
    if sys.argv[1:]:
        print("Only --self-test is supported; no unrestricted pytest args", file=sys.stderr)
        return 2
    errors = preflight(dict(os.environ))
    if errors:
        print("NO_GO: " + "; ".join(errors), file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[2]
    target = root / "backend" / "tests" / "test_mobile_money_initiation.py"
    if not target.is_file():
        print("NO_GO: finance integration tests not found", file=sys.stderr)
        return 2
    print("P0 finance: PostgreSQL integration tests against explicitly approved REC")
    return subprocess.call([sys.executable, "-m", "pytest", "-q",
                            str(target)], cwd=root / "backend")


if __name__ == "__main__":
    raise SystemExit(main())
