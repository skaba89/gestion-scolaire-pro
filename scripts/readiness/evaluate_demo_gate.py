#!/usr/bin/env python3
"""Qualification institutionnelle déterministe, lecture seule sur les preuves JSON.

Ne se connecte ni au VPS, ni à GitHub, ni à une base de données.
Usage: python3 scripts/readiness/evaluate_demo_gate.py --evidence preuves.json
Exit 0 = GO_DEMO, 1 = NO_GO, 2 = entrée invalide.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

GATES = {
    "ci": "Six contrôles CI requis sur le commit candidat",
    "p0_security": "Aucun défaut P0 de sécurité non résolu",
    "tenant_isolation": "Isolation multi-tenant PostgreSQL avec rôle restreint",
    "business_restore": "Restauration métier synthétique sur deux établissements",
    "financial_integrity": "Rapprochement factures et paiements après restauration",
    "demo_e2e": "Parcours institutionnel complet répété",
    "no_real_messages": "Fournisseurs externes désactivés ou simulés",
    "rollback": "Procédure et point de retour arrière vérifiés",
    "demo_environment": "Environnement distinct de la production",
}
FRESHNESS_HOURS = 72


def _iso8601(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("checked_at doit être une date ISO-8601")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("checked_at doit être une date ISO-8601") from exc
    if dt.tzinfo is None:
        raise ValueError("checked_at doit inclure son fuseau horaire")
    return dt.astimezone(timezone.utc)


def evaluate(data: dict, *, now: datetime | None = None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("la racine JSON doit être un objet")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now doit avoir un fuseau horaire")
    now = now.astimezone(timezone.utc)
    commit = data.get("candidate_commit")
    if not isinstance(commit, str) or len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("candidate_commit doit être un SHA-1 Git complet, en minuscules")
    evidence = data.get("checks")
    if not isinstance(evidence, dict):
        raise ValueError("checks doit être un objet")
    extra = sorted(set(evidence) - set(GATES))
    if extra:
        raise ValueError("identifiants de contrôle inconnus : " + ", ".join(extra))

    decisions = []
    for key, label in GATES.items():
        check = evidence.get(key)
        reasons = []
        if not isinstance(check, dict):
            check = {}
            reasons.append("preuve absente")
        status = check.get("status")
        if status != "PASS":
            reasons.append("statut non PASS")
        ref = check.get("evidence")
        if not isinstance(ref, str) or len(ref.strip()) < 8:
            reasons.append("référence de preuve absente ou insuffisante")
        check_commit = check.get("commit")
        if check_commit != commit:
            reasons.append("preuve associée à un autre commit")
        try:
            checked_at = _iso8601(check.get("checked_at"))
            age = (now - checked_at).total_seconds() / 3600
            if age < -0.0833:
                reasons.append("preuve datée dans le futur")
            elif age > FRESHNESS_HOURS:
                reasons.append("preuve périmée (>72h)")
        except ValueError as exc:
            reasons.append(str(exc))
        decisions.append({
            "id": key, "description": label,
            "result": "PASS" if not reasons else "BLOCKED",
            "reasons": reasons,
            "evidence": ref if isinstance(ref, str) else None,
        })
    blocked = [item["id"] for item in decisions if item["result"] != "PASS"]
    return {
        "decision": "GO_DEMO" if not blocked else "NO_GO",
        "candidate_commit": commit,
        "evaluated_at": now.isoformat(),
        "checked": len(decisions),
        "passed": len(decisions) - len(blocked),
        "blocked": blocked,
        "details": decisions,
        "scope": "Démonstration institutionnelle isolée uniquement, jamais homologation ni GO production",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path, help="Fichier JSON de preuves, sans secret")
    args = parser.parse_args(argv)
    try:
        source = json.loads(args.evidence.read_text(encoding="utf-8"))
        result = evaluate(source)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"decision": "INVALID_INPUT", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "GO_DEMO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
