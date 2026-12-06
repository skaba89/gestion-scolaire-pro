#!/usr/bin/env python3
"""Cohérence d'une campagne REC : restauration et performance sur MÊME SHA.

Reçoit les JSON bruts des validateurs hors ligne déjà disponibles, non des
preuves de leur authenticité. Aucun réseau, données personnelles ou DDL.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from evaluate_rec_performance import evaluate as check_performance
from measure_rec_recovery import evaluate as check_recovery


def evaluate(recovery: object, performance: object) -> dict:
    r = check_recovery(recovery)
    p = check_performance(performance)
    issues = []
    if r["candidate_commit"] != p["candidate_commit"]:
        issues.append("SHA différents entre reprise et performance")
    if p["decision"] != "SLO_PRECHECK_PASS_DECLARATIVE":
        issues.append("performance REC non conforme aux seuils")
    return {
        "decision": "CONSISTENT_DECLARATIVE" if not issues else "BLOCKED",
        "candidate_commit": r["candidate_commit"],
        "performance_candidate_commit": p["candidate_commit"],
        "application_rto_seconds": r["application_rto_seconds"],
        "rpo_seconds": r["rpo_seconds"],
        "issues": issues,
        "scope": "Contrôle de cohérence déclaratif, ne prouve ni restauration, ni charge réelle, ni provenance",
    }


def _read(path: Path) -> object:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("artefact absent, symbolique ou trop volumineux")
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--recovery-timeline", required=True, type=Path)
    p.add_argument("--performance-report", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        report = evaluate(_read(args.recovery_timeline), _read(args.performance_report))
    except (OSError, ValueError, OverflowError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["decision"] == "CONSISTENT_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
