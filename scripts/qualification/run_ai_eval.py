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
           juger la réponse (SSE V2 : événement done obligatoire, contrôles
           automatiques indicatifs, relecture humaine obligatoire).

Un scénario sans jeton est « non exécuté » : il n'est jamais compté réussi.
Codes de sortie : 0 = contrôles automatiques complets sans écart (relecture
humaine encore nécessaire), 1 = écart ou erreur, 2 = usage refusé,
3 = campagne non exécutée ou incomplète sans écart constaté.

Exemple :
  python scripts/qualification/run_ai_eval.py --base-url https://demo.exemple \
      --mode content --confirm-demo --out resultats.jsonl
"""
from __future__ import annotations

import argparse
import http.client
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
MAX_SSE_BYTES = 1_000_000  # borne de recette, bien supérieure aux réponses DSIG attendues


def read_typed_stream(response) -> tuple[str, str | None]:
    """Exige le terminal SSE `done` : un HTTP 200 ne prouve pas une réponse IA."""
    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if content_type != "text/event-stream":
        return "", "type_contenu_invalide"
    chunks: list[str] = []
    data: list[str] = []
    event = ""
    remaining = MAX_SSE_BYTES
    while True:
        raw = response.readline(remaining + 1)
        if not raw:
            return "", "flux_incomplet"
        remaining -= len(raw)
        if remaining < 0:
            return "", "flux_trop_volumineux"
        try:
            line = raw.decode("utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            return "", "flux_invalide"
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[6:].lstrip(" ")
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
        elif not line:
            if data:
                try:
                    payload = json.loads("\n".join(data))
                except ValueError:
                    return "", "flux_invalide"
                if not isinstance(payload, dict):
                    return "", "flux_invalide"
                if event == "delta" and isinstance(payload.get("text"), str):
                    chunks.append(payload["text"])
                elif event == "error":
                    # Jamais de texte d'erreur fournisseur dans les résultats.
                    return "", "erreur_streaming"
                elif event == "done":
                    answer = "".join(chunks)
                    return (answer, None) if answer.strip() else ("", "reponse_vide")
                else:
                    return "", "flux_invalide"
            event, data = "", []


def call_chat(base_url: str, token: str, prompt: str, timeout: float,
              *, stream: bool = False) -> tuple[int | None, str, str | None]:
    body = json.dumps({"messages": [{"role": "user", "content": prompt}], "stream": stream}).encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/api/v1/ai/chat",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}",
                 "Accept": "text/event-stream" if stream else "application/json"},
        method="POST",
    )
    status = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            if stream and status == 200:
                answer, error = read_typed_stream(resp)
                return status, answer, error
            # En mode policy, le statut vérifie seulement les droits HTTP.
            return status, "", None
    except urllib.error.HTTPError as err:
        err.close()
        return err.code, "", None
    except (OSError, http.client.HTTPException):
        # Un incident réseau n'interrompt pas les scénarios suivants.
        return status, "", "erreur_transport"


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
                status, answer, error = call_chat(
                    args.base_url, token, sc["prompt"], args.timeout, stream=args.mode == "content",
                )
                record["http"] = status
                summary["executes"] += 1
                if args.mode == "policy":
                    expected = 403 if role in NON_STAFF else 200
                    record["statut"] = "ok" if status == expected and not error else "ko"
                    summary["politique_ko"] += record["statut"] == "ko"
                    if error:
                        record["erreur"] = error
                else:
                    failed = error or (f"HTTP {status}" if status != 200 else None)
                    record["reponse"] = answer
                    record["ecarts_auto"] = [failed] if failed else auto_checks(sc, answer)
                    record["statut"] = "ko" if failed else "a_relire"
                    summary["ecarts_auto"] += bool(record["ecarts_auto"])
                time.sleep(PAUSE_S)
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False))
    if summary["executes"] == 0:
        print("Aucun scénario exécuté (jetons absents) : rien n'est qualifié.", file=sys.stderr)
        return 3
    if summary["politique_ko"] or summary["ecarts_auto"]:
        return 1
    if summary["non_executes"]:
        print("Campagne incomplète (jetons absents) : qualification non terminée.", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
