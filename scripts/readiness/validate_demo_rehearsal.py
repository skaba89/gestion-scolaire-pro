#!/usr/bin/env python3
"""Vérifie une chronologie DECLARATIVE de répétition générale, sans réseau ni PII.

La validation de la chronologie ne remplace jamais Playwright, la validation
RLS réelle, les captures horodatées ou la revue des preuves.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import sys

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
STAGES = (
    "introduction", "tenant_a", "admissions", "teacher",
    "parent", "finance_mock", "direction", "tenant_isolation",
    "restore_evidence", "conclusion",
)


def evaluate(data: object) -> dict:
    if not isinstance(data, dict) or set(data) != {
        "candidate_commit", "environment", "data_kind", "external_providers",
        "steps", "total_seconds",
    }:
        raise ValueError("format de répétition non conforme")
    commit = data["candidate_commit"]
    if not isinstance(commit, str) or not SHA40.fullmatch(commit):
        raise ValueError("SHA du candidat invalide")
    problems = []
    if data["environment"] != "isolated_demo":
        problems.append("environnement de démonstration isolé requis")
    if data["data_kind"] != "synthetic":
        problems.append("jeu de données synthétique requis")
    if data["external_providers"] != "mock":
        problems.append("fournisseurs externes simulés requis")
    total = data["total_seconds"]
    if type(total) is not int or total < 0 or total > 86400:
        raise ValueError("durée entière de 0 à 86400 secondes requise")
    if total > 1200:
        problems.append("déroulé supérieur à 20 minutes")
    steps = data["steps"]
    if not isinstance(steps, list) or len(steps) != len(STAGES):
        raise ValueError("dix étapes chronologiques exigées")
    position = 0
    for stage, item in zip(STAGES, steps):
        if not isinstance(item, dict) or set(item) != {"stage", "status", "start_second", "end_second", "evidence"}:
            raise ValueError("format d'étape invalide")
        if item["stage"] != stage:
            problems.append(f"ordre des étapes invalide : {stage}")
        start, end = item["start_second"], item["end_second"]
        if type(start) is not int or type(end) is not int or start < position or end <= start or end > total:
            problems.append(f"horodatage invalide : {stage}")
        else:
            position = end
        if item["status"] != "PASS":
            problems.append(f"étape non validée : {stage}")
        ref = item["evidence"]
        if not isinstance(ref, str) or len(ref.strip()) < 12:
            problems.append(f"référence de preuve insuffisante : {stage}")
    return {
        "decision": "PASS_DECLARATIVE" if not problems else "NO_GO",
        "blocked": problems,
        "candidate_commit": commit,
        "scope": "Chronologie déclarative uniquement; exécution, intégrité des preuves et sécurité non vérifiées",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearsal", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.rehearsal.is_symlink() or args.rehearsal.stat().st_size > 65536:
            raise ValueError("fichier absent, symbolique ou trop volumineux")
        result = evaluate(json.loads(args.rehearsal.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "PASS_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
