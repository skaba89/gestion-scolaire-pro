#!/usr/bin/env bash
# F19 — 5/15. Contrôle d'intégrité des sauvegardes existantes, lecture seule :
# dump local du jour présent et de taille plausible, dernière copie distante
# B2 récente (log de deploy/vps/scripts/sauvegarde-distante.sh), surveillance
# en bonne santé (deploy/vps/scripts/surveillance.py).
#
# Ne restaure rien (voir 06 pour l'exercice de restauration réel).
set -euo pipefail
SCRIPT_NAME="05_backup_integrity_check"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 05. Intégrité des sauvegardes (${OVH_SSH_HOST}) =="

echo "-- Dump local du jour --"
ssh_run "ls -lh ~/gestion-scolaire-pro/infra/backups/ | tail -5"

echo "-- Dernière copie distante B2 (log cron) --"
ssh_run "sudo tail -n 20 /var/log/schoolflow-offsite.log 2>/dev/null || echo 'log absent : cron offsite jamais exécuté ici'"

echo "-- Contenu distant déchiffré (liste seule) --"
ssh_run "sudo rclone ls distant-crypt:daily 2>/dev/null | tail -10 || echo 'remote rclone distant-crypt non configuré sur ce VPS'"

echo "-- Surveillance (dernier contrôle) --"
ssh_run "sudo tail -n 20 /var/log/schoolflow-surveillance.log 2>/dev/null || echo 'log absent : surveillance.py jamais exécuté ici'"

echo "== Contrôle d'intégrité terminé : aucune restauration effectuée. =="
