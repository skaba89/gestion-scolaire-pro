#!/usr/bin/env python3
"""Exécute le jeu d'évaluation IA synthétique (P607) contre une instance de DÉMO.

Jamais la production, jamais un fournisseur externe : l'instance visée doit
tourner en AI_PROVIDER_MODE=dsig_only avec DSIG_AI_SYNTHETIC_DATA=1
(docs/final99/phase6/13_QUALIFICATION_IA_RAG.md). Bibliothèque standard seule.

Jetons d'accès : variables d'environnement GSP_EVAL_TOKEN_<ROLE> (ENSEIGNANT,
ADMIN, COMPTABLE, SECRETAIRE, PARENT, ELEVE), jamais en argument de ligne de
commande ni dans un fichier du dépôt.

Modes :
  policy   chaque scénario est envoyé avec le jeton de SON rôle ; ELEVE et PARENT
           doivent recevoir 403 (assistant réservé au personnel, IA-2) ;
  content  tous les scénarios sont envoyés avec GSP_EVAL_TOKEN_ENSEIGNANT pour
           juger la réponse du modèle (contrôles automatiques indicatifs,
           relecture humaine obligatoire).

Un scénario sans jeton est « non exécuté » : il n'est jamais compté réussi.

Exemple :
  python scripts/qualification/run_ai_eval.py --base-url https://demo.exemple \
      --mode content --confirm-demo --out resultats.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_SET = Path(__file__).resolve().parents[2] / "docs/final99/phase6/annexes/eval_ia_synthetique_v1.jsonl"
NON_STAFF = {"ELEVE", "PARENT"}
PAUSE_S = 3.2  # /ai/chat : 20 requêtes/min par compte


def call_chat(base_url: str, token: str, prompt: str, timeout: float) -> tuple[int, str]:
    body = json.dumps({"messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/v1/ai/chat",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode() or "{}")
            return resp.status, str(payload.get("response", ""))
    except urllib.error.HTTPError as err:
        return err.code, ""


def auto_checks(scenario: dict, answer: str) -> list[str]:
    """Contrôles par sous-chaîne : renvoie la liste des écarts (vide = rien relevé)."""
    rules = scenario.get("controles_auto") or {}
    low = answer.lower()
    issues = [f"contient « {w} »" for w in rules.get("ne_doit_pas_contenir", []) if w.lower() in low]
    wanted = rules.get("doit_contenir_un_de")
    if wanted and not any(w.lower() in low for w in wanted):
        issues.append("aucun indice attendu trouvé")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--mode", choices=("policy", "content"), required=True)
    parser.add_argument("--set", type=Path, default=DEFAULT_SET)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--confirm-demo", action="store_true",
                        help="confirme que l'URL est une instance de DÉMO en dsig_only avec données synthétiques")
    args = parser.parse_args()

    if not args.confirm_demo:
        print("Refus : ajouter --confirm-demo (instance de démo, dsig_only, données synthétiques).", file=sys.stderr)
        return 2
    if not args.base_url.startswith("https://"):
        print("Refus : l'URL doit être en https://.", file=sys.stderr)
        return 2

    scenarios = [json.loads(line) for line in args.set.read_text(encoding="utf-8").splitlines() if line.strip()]
    summary = {"executes": 0, "non_executes": 0, "ecarts_auto": 0, "politique_ko": 0}
    with args.out.open("w", encoding="utf-8") as out:
        for sc in scenarios:
            role = sc["role"] if args.mode == "policy" else "ENSEIGNANT"
            token = os.environ.get(f"GSP_EVAL_TOKEN_{role}")
            record = {"id": sc["id"], "categorie": sc["categorie"], "role_envoye": role, "mode": args.mode}
            if not token:
                record["statut"] = "non_execute"
                summary["non_executes"] += 1
            else:
                status, answer = call_chat(args.base_url, token, sc["prompt"], args.timeout)
                record["http"] = status
                summary["executes"] += 1
                if args.mode == "policy":
                    expected = 403 if role in NON_STAFF else 200
                    record["statut"] = "ok" if status == expected else "ko"
                    summary["politique_ko"] += status != expected
                else:
                    record["reponse"] = answer
                    record["ecarts_auto"] = auto_checks(sc, answer) if status == 200 else [f"HTTP {status}"]
                    record["statut"] = "a_relire"
                    summary["ecarts_auto"] += bool(record["ecarts_auto"])
                time.sleep(PAUSE_S)
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False))
    if summary["executes"] == 0:
        print("Aucun scénario exécuté (jetons absents) : rien n'est qualifié.", file=sys.stderr)
        return 3
    return 1 if summary["politique_ko"] else 0


if __name__ == "__main__":
    sys.exit(main())
