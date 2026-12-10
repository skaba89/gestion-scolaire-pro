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
from urllib.parse import urlsplit


def preflight(env: dict[str, str]) -> list[str]:
    requirements = {
        "GSP_TARGET_ENV": "isolated_rec",
        "GSP_DATA_KIND": "synthetic",
        "GSP_PAYMENT_MODE": "mock",
        "GSP_REC_APPROVED": "YES",
    }
    errors = [f"{key} must equal {value}" for key, value in requirements.items()
              if env.get(key) != value]
    urls = [(k, env.get(k, "")) for k in ("DATABASE_URL", "DATABASE_URL_SYNC", "DATABASE_URL_ASYNC")]
    active = [(k, u) for k, u in urls if u]
    if not env.get("DATABASE_URL_SYNC"):
        errors.append("DATABASE_URL_SYNC must explicitly identify the REC PostgreSQL database")
    identities = set()
    for key, raw in active:
        try:
            parsed = urlsplit(raw)
            host = (parsed.hostname or "").lower()
            db = parsed.path.lstrip("/").lower()
            if parsed.scheme not in ("postgresql", "postgresql+psycopg2", "postgresql+psycopg", "postgresql+asyncpg"):
                errors.append(f"{key} must use synchronous PostgreSQL")
            if host not in ("localhost", "127.0.0.1", "::1"):
                errors.append(f"{key} must use loopback host")
            if db not in ("rec_synthetic", "gsp_rec_synthetic"):
                errors.append(f"{key} must use disposable REC database name")
            if parsed.query or parsed.fragment:
                errors.append(f"{key} query and fragment are forbidden")
            identities.add((host, parsed.port or 5432, db))
        except ValueError:
            errors.append(f"{key} URL is malformed")
    if len(identities) > 1:
        errors.append("Database URLs must refer to the same REC database")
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
        assert preflight({**good, "DATABASE_URL_SYNC": "postgresql://test@remote.example/rec_synthetic"})
        assert preflight({**good, "DATABASE_URL_SYNC": "postgresql://test@localhost:5432/other_db"})
        assert preflight({**good, "DATABASE_URL": "postgresql://test@localhost:5433/rec_synthetic"})
        assert preflight({**good, "DATABASE_URL_ASYNC": "postgresql+asyncpg://test@prod.example/rec_synthetic"})
        print("9/9 finance runner guards passed")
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
