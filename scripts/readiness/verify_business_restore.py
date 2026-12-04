#!/usr/bin/env python3
"""Validateur bloquant de preuves métier APRÈS une restauration PostgreSQL isolée.

Ne se connecte à aucune base : source/restored sont des agrégats ANONYMES
exportés séparément de deux bases de test synthétiques. Ne jamais fournir de PII.
Code retour : 0 = PASS, 1 = FAIL, 2 = entrée invalide.
Cette validation ne réalise pas elle-même une sauvegarde/restauration.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

COUNTS = ("students", "enrollments", "parents", "teachers")
MAX_MINOR = 10**15


def _integer(value: object, label: str, *, positive: bool = False) -> int:
    if type(value) is not int or value < (1 if positive else 0) or value > MAX_MINOR:
        raise ValueError(f"{label} doit être un entier positif borné")
    return value


def _valid_tenants(tenants: object, name: str) -> dict:
    if not isinstance(tenants, list) or len(tenants) < 2:
        raise ValueError(f"{name}.tenants : au moins 2 établissements exigés")
    result = {}
    for item in tenants:
        if not isinstance(item, dict):
            raise ValueError(f"{name}.tenants : objet attendu")
        key = item.get("key")
        if not isinstance(key, str) or not key or len(key) > 64 or not key.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"{name} : identifiant de tenant fictif invalide")
        if key in result:
            raise ValueError(f"{name} : tenant en doublon")
        counts = {k: _integer(item.get(k), f"{name}.{key}.{k}") for k in COUNTS}
        if counts["students"] == 0 or counts["enrollments"] == 0 or counts["parents"] == 0 or counts["teachers"] == 0:
            raise ValueError(f"{name}.{key} : données métier non peuplées")
        if counts["enrollments"] < counts["students"]:
            raise ValueError(f"{name}.{key} : moins d'inscriptions que d'élèves")
        bills = item.get("invoices")
        payments = item.get("payments")
        if not isinstance(bills, list) or not bills or not isinstance(payments, list) or not payments:
            raise ValueError(f"{name}.{key} : factures et paiements synthétiques requis")
        invoice_map = {}
        for invoice in bills:
            if not isinstance(invoice, dict):
                raise ValueError("facture invalide")
            code = invoice.get("key")
            if not isinstance(code, str) or not code or len(code) > 64 or code in invoice_map:
                raise ValueError(f"{name}.{key} : clé de facture absente ou répétée")
            due = _integer(invoice.get("amount_minor"), "montant facture", positive=True)
            paid = _integer(invoice.get("paid_minor"), "montant payé")
            if paid > due:
                raise ValueError(f"{name}.{key} : surpaiement dans facture {code}")
            invoice_map[code] = {"amount_minor": due, "paid_minor": paid}
        paid_by_invoice = {code: 0 for code in invoice_map}
        for payment in payments:
            if not isinstance(payment, dict):
                raise ValueError("paiement invalide")
            invoice_key = payment.get("invoice_key")
            if invoice_key not in paid_by_invoice:
                raise ValueError(f"{name}.{key} : paiement sans facture de ce tenant")
            paid_by_invoice[invoice_key] += _integer(payment.get("amount_minor"), "montant versement", positive=True)
        for code, paid in paid_by_invoice.items():
            if paid != invoice_map[code]["paid_minor"]:
                raise ValueError(f"{name}.{key} : paiements incohérents pour facture {code}")
        role = item.get("rls_role")
        foreign = item.get("foreign_tenant_rows_visible")
        if role != "schoolflow_app" or type(foreign) is not int or foreign != 0:
            raise ValueError(f"{name}.{key} : preuve RLS par schoolflow_app non conforme")
        result[key] = {"counts": counts, "invoices": invoice_map, "payments": paid_by_invoice,
                       "rls_role": role, "foreign_tenant_rows_visible": foreign}
    return result


def evaluate(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("racine JSON objet attendue")
    meta = data.get("restore")
    if not isinstance(meta, dict):
        raise ValueError("restore doit être un objet")
    if meta.get("source_kind") != "synthetic" or meta.get("isolated") is not True or meta.get("network_disabled") is not True:
        raise ValueError("restauration isolée, sans réseau, issue de données synthétiques requise")
    sha = meta.get("candidate_commit")
    if not isinstance(sha, str) or len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("restore.candidate_commit doit être un SHA complet")
    for field in ("rto_seconds", "rpo_seconds"):
        _integer(meta.get(field), f"restore.{field}")
    rev = meta.get("alembic_revision")
    if not isinstance(rev, str) or not rev or len(rev) > 80:
        raise ValueError("revision Alembic absente")
    source = data.get("source")
    restored = data.get("restored")
    if not isinstance(source, dict) or not isinstance(restored, dict):
        raise ValueError("source/restored doivent être des objets")
    before = _valid_tenants(source.get("tenants"), "source")
    after = _valid_tenants(restored.get("tenants"), "restored")
    errors = []
    if set(before) != set(after):
        errors.append("liste d'établissements différente")
    for key in sorted(set(before) & set(after)):
        if before[key] != after[key]:
            errors.append(f"{key} : écart volumes, finance ou RLS")
    return {
        "decision": "PASS" if not errors else "FAIL",
        "scope": "Contrôle d'agrégats synthétiques déclarés; restauration réelle non exécutée par cet outil",
        "candidate_commit": sha,
        "tenants_checked": len(after),
        "errors": errors,
        "rto_seconds": meta["rto_seconds"],
        "rpo_seconds": meta["rpo_seconds"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = evaluate(json.loads(args.evidence.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
