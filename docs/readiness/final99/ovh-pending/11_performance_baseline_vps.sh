#!/usr/bin/env bash
# F19 — 11/15. Référence de performance sur le VRAI matériel VPS OVH,
# lecture seule côté application (requêtes GET uniquement). Les mesures
# existantes (WAVE-2026-12-13-REC-EVIDENCE.md) viennent de la recette (REC),
# pas du matériel de production réel — écart documenté explicitement ici.
set -euo pipefail
SCRIPT_NAME="11_performance_baseline_vps"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 11. Référence de performance sur le VPS réel (${OVH_SSH_HOST}) =="
echo "Mesure volontairement légère (pas de charge) : ne pas dégrader un service réel en heures ouvrées."

OUT_DIR="$(dirname "${BASH_SOURCE[0]}")/evidence"
mkdir -p "${OUT_DIR}"
OUT_FILE="${OUT_DIR}/perf-vps-$(date -u +%Y%m%dT%H%M%SZ).txt"

{
  echo "-- Ressources machine --"
  ssh_run "nproc && free -h && uptime"
  echo "-- Latence de quelques endpoints représentatifs (10 requêtes chacun) --"
  for path in "/api/health/ready" "/api/v1/auth/me"; do
    echo "- ${path}"
    ssh_run "for i in \$(seq 1 10); do curl -s -o /dev/null -w '%{time_total}\n' 'https://${OVH_SSH_HOST}${path}'; done"
  done
} | tee "${OUT_FILE}"

echo "== Référence écrite : ${OUT_FILE}. Toute charge représentative (F04) reste à faire sur un créneau calme convenu avec l'opérateur. =="
