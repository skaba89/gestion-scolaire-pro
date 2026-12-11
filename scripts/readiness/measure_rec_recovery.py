#!/usr/bin/env python3
"""Measure recovery timings from operator-recorded UTC timestamps, offline.

This checks arithmetic and provenance fields, not whether a restore occurred.
RTO covers the full app recovery, not just SQL restore. RPO is backup age
at failure. No database access, network, or production mutation.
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
FIELDS = {"candidate_commit", "environment", "data_kind", "backup_completed_at",
          "incident_at", "restore_started_at", "database_ready_at",
          "app_ready_at", "source_log_ref", "restore_log_ref"}


def parse_utc(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("horodatage ISO-8601 UTC requis")
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("horodatage ISO-8601 invalide") from exc
    if d.tzinfo is None or d.utcoffset().total_seconds() != 0:
        raise ValueError("horodatage UTC explicite requis")
    return d.astimezone(timezone.utc)


def evaluate(data: object) -> dict:
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError("champs de mesure RTO/RPO obligatoires, sans extras")
    sha = data["candidate_commit"]
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("SHA du candidat invalide")
    if data["environment"] != "isolated_rec" or data["data_kind"] != "synthetic":
        raise ValueError("seule la recette isolée et synthétique est admise")
    for field in ("source_log_ref", "restore_log_ref"):
        value = data[field]
        if not isinstance(value, str) or len(value.strip()) < 12:
            raise ValueError("référence de journal manquante")
        try:
            url = urlsplit(value.strip())
            if (url.scheme != "https" or not url.hostname or url.username
                    or url.password or url.hostname.lower() in ("localhost", "127.0.0.1", "::1")):
                raise ValueError("journal : URL HTTPS distante sans identifiants requise")
        except ValueError as exc:
            raise ValueError("journal : URL HTTPS valide requise") from exc
    backup = parse_utc(data["backup_completed_at"])
    incident = parse_utc(data["incident_at"])
    start = parse_utc(data["restore_started_at"])
    database = parse_utc(data["database_ready_at"])
    app = parse_utc(data["app_ready_at"])
    if not (backup <= incident <= start <= database <= app):
        raise ValueError("chronologie incohérente")
    rpo = int((incident - backup).total_seconds())
    sql = int((database - start).total_seconds())
    rto = int((app - incident).total_seconds())
    if (incident - backup).total_seconds() != rpo or (app - incident).total_seconds() != rto:
        raise ValueError("durée sous-seconde non acceptée pour rapport")
    return {
        "decision": "MEASURED_DECLARATIVE",
        "candidate_commit": sha,
        "rpo_seconds": rpo,
        "sql_restore_seconds": sql,
        "application_rto_seconds": rto,
        "scope": "Durées calculées sur horodatages déclarés; ni exécution ni provenance authentifiées",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeline", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.timeline.is_symlink() or args.timeline.stat().st_size > 65536:
            raise ValueError("fichier absent, symbolique ou trop volumineux")
        result = evaluate(json.loads(args.timeline.read_text(encoding="utf-8")))
    except (OSError, ValueError, OverflowError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
