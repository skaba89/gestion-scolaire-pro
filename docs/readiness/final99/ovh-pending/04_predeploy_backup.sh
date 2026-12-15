#!/usr/bin/env bash
# F19 — 4/15. Sauvegarde avant déploiement : dump PostgreSQL réel de
# production, exactement la commande déjà documentée dans
# deploy/vps/README.md (« Mise à jour courante »), ici simplement
# automatisée et horodatée. Ne lance aucune migration ni déploiement.
#
# Opération réelle mais non destructive (lecture de la base de production,
# écriture d'un fichier). Exige quand même l'accès OVH explicite.
set -euo pipefail
SCRIPT_NAME="04_predeploy_backup"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

TS="$(date -u +%Y%m%dT%H%M%SZ)"
REMOTE_PATH="/tmp/predeploy-${TS}.dump"

echo "== 04. Sauvegarde avant déploiement (${OVH_SSH_HOST}) =="
ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T postgres pg_dump -U schoolflow -d schoolflow -Fc > '${REMOTE_PATH}'"
ssh_run "ls -lh '${REMOTE_PATH}'"
ssh_run "sudo mkdir -p ~/gestion-scolaire-pro/infra/backups && sudo mv '${REMOTE_PATH}' ~/gestion-scolaire-pro/infra/backups/"

echo "== Sauvegarde faite : ~/gestion-scolaire-pro/infra/backups/predeploy-${TS}.dump (sur le VPS) =="
echo "Rappel : la copie chiffrée vers Backblaze B2 suit le cron existant (deploy/vps/scripts/sauvegarde-distante.sh) ; ce script ne la déclenche pas."
