#!/usr/bin/env bash
# F19 — 6/15. Exercice de restauration depuis la VRAIE sauvegarde distante
# (Backblaze B2), jamais exécuté à ce jour d'après BACKUP_RESTORE_REPORT.md
# (« Pas couvert : Restauration de la vraie sauvegarde distante »).
#
# N'appelle QUE le script existant et déjà conçu pour être sans risque
# (deploy/vps/scripts/exercice-restauration.sh) : il restaure dans un
# PostgreSQL jetable et sans réseau, jamais dans la production. Ce wrapper
# n'ajoute aucune logique de restauration — il ne fait que le déclencher à
# distance et en rapatrier le rapport.
set -euo pipefail
SCRIPT_NAME="06_remote_restore_drill"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access
# Restauration distante : charge notable sur le VPS mutualisé (téléchargement
# B2, PostgreSQL jetable). Niveau 3 : décision humaine explicite exigée.
require_destructive_confirmation "$@"

echo "== 06. Exercice de restauration réel depuis B2 (${OVH_SSH_HOST}) =="
echo "Référence : deploy/vps/README.md § Exercice de restauration ; deploy/vps/scripts/exercice-restauration.sh"

ssh_run "cd ~/gestion-scolaire-pro && sudo ./deploy/vps/scripts/exercice-restauration.sh --comparer-prod"

echo "-- Rapatriement du rapport (sans donnée personnelle, cf. le script) --"
OUT_DIR="$(dirname "${BASH_SOURCE[0]}")/evidence"
mkdir -p "${OUT_DIR}"
scp -i "${OVH_SSH_KEY_PATH}" -o BatchMode=yes \
  "${OVH_SSH_USER}@${OVH_SSH_HOST}:/var/log/schoolflow-restore-drill/*" "${OUT_DIR}/" 2>/dev/null \
  || echo "rapatriement impossible (vérifier les droits de lecture sur /var/log/schoolflow-restore-drill/)"

echo "== Exercice terminé. Relire le rapport rapatrié : seul un rapport complet (empreintes, comptages) prouve la restauration. =="
