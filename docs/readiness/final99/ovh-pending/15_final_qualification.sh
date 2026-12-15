#!/usr/bin/env bash
# F19 — 15/15. Agrège les preuves écrites par 01–14 (dossier evidence/, non
# commis) en un résumé PENDING_OVH_ACCESS ou qualifié, script par script.
# Ne lance aucune des opérations : ne fait que lire ce qui a déjà été
# produit. N'écrit AUCUN score ni verdict GO à la place d'un humain — liste
# seulement l'état réel constaté.
set -euo pipefail
SCRIPT_NAME="15_final_qualification"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

EVIDENCE_DIR="$(dirname "${BASH_SOURCE[0]}")/evidence"
STEPS=(
  "01_preflight_readonly:préflight"
  "02_dns_tls_verification:DNS/TLS"
  "03_inventory_capture:inventaire"
  "04_predeploy_backup:sauvegarde avant déploiement"
  "05_backup_integrity_check:intégrité des sauvegardes"
  "06_remote_restore_drill:restauration réelle depuis B2"
  "07_migration_dry_run:simulation des migrations"
  "08_migration_apply_guarded:application des migrations"
  "09_release_candidate_deploy:déploiement de la Release Candidate"
  "10_post_deploy_smoke_test:contrôle après déploiement"
  "11_performance_baseline_vps:référence de performance réelle"
  "12_security_hardening_check:durcissement sécurité"
  "13_rollback_drill:exercice de retour arrière réel"
  "14_fresh_server_bringup_timed:remise en route chronométrée"
)

echo "== F19 — Qualification finale (constat, pas un verdict) =="
echo "Dossier de preuves : ${EVIDENCE_DIR}"
echo

any_evidence=0
for step in "${STEPS[@]}"; do
  key="${step%%:*}"
  label="${step#*:}"
  files=$(compgen -G "${EVIDENCE_DIR}/*${key#??_}*" 2>/dev/null; compgen -G "${EVIDENCE_DIR}/${key}*" 2>/dev/null) || true
  if [[ -z "${files}" ]]; then
    echo "[PENDING_OVH_ACCESS] ${key} — ${label}"
  elif grep -qs "RÉSULTAT: FAIL\|ÉCHEC" ${files}; then
    echo "[ÉCHEC]   ${key} — ${label} (voir ${EVIDENCE_DIR})"
    any_evidence=1
  else
    # Un fichier présent n'est pas une réussite : il reste à le relire.
    echo "[preuve à relire] ${key} — ${label}"
    any_evidence=1
  fi
done

echo
if [[ "${any_evidence}" -eq 0 ]]; then
  echo "Aucune preuve dans ${EVIDENCE_DIR} : aucune opération de ce dossier n'a encore été exécutée avec un accès VPS OVH réel."
  echo "C'est l'état attendu depuis une session sans accès SSH/VPS — conforme à la consigne « ne jamais prétendre avoir exécuté une opération VPS sans l'accès réel »."
else
  echo "Des preuves existent : les reporter manuellement dans FINAL_MATURITY_SCORE.md / FINAL_GO_NO_GO.md, avec relecture humaine avant toute mention de score ou de verdict."
fi
