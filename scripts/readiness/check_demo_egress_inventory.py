#!/usr/bin/env python3
"""Vérification hors ligne d'un inventaire déclaratif de DEMO, sans secrets ni réseau.

Résultat PASS = inventaire cohérent, PAS preuve de blocage réseau.
Les attestations opérationnelles (firewall, egress, tests sentinelles)
doivent être vérifiées séparément par l'exploitant.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

REQUIRED = ("environment", "data_kind", "network_egress_blocked",
            "smtp_mode", "sms_mode", "whatsapp_mode", "mobile_money_mode",
            "tenant_keys", "test_sentinel_evidence")


def assess(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError("inventaire JSON objet attendu")
    extra = set(data) - set(REQUIRED)
    if extra:
        raise ValueError("champs inconnus interdits dans l'inventaire")
    reasons = []
    if data.get("environment") != "isolated_demo":
        reasons.append("environnement de démonstration isolé non attesté")
    if data.get("data_kind") != "synthetic":
        reasons.append("jeu de données synthétique non attesté")
    if data.get("network_egress_blocked") is not True:
        reasons.append("blocage des sorties réseau non attesté")
    for field in ("smtp_mode", "sms_mode", "whatsapp_mode", "mobile_money_mode"):
        if data.get(field) != "mock":
            reasons.append(f"{field} doit être mock")
    tenants = data.get("tenant_keys")
    if (not isinstance(tenants, list) or len(tenants) < 2
            or any(not isinstance(t, str) or not t or len(t) > 64 for t in tenants)
            or len(set(tenants)) != len(tenants)):
        reasons.append("deux établissements fictifs distincts requis")
    evidence = data.get("test_sentinel_evidence")
    if not isinstance(evidence, str) or len(evidence.strip()) < 12:
        reasons.append("preuve de sentinelle manquante")
    return {
        "decision": "PASS_DECLARATIVE" if not reasons else "BLOCKED",
        "reasons": reasons,
        "scope": "Contrôle déclaratif hors ligne; ne vérifie ni DNS, ni pare-feu, ni fournisseurs réels",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.inventory.is_symlink() or args.inventory.stat().st_size > 65536:
            raise ValueError("fichier symbolique ou trop volumineux")
        result = assess(json.loads(args.inventory.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "PASS_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
