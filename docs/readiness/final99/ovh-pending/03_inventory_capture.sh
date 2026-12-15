#!/usr/bin/env bash
# F19 — 3/15. Inventaire réel du VPS, lecture seule : versions déployées,
# révision Alembic, images Docker en service, horodatage. Sert de référence
# avant tout changement (03) et de pièce jointe au rapport final (15).
#
# Ne modifie rien. Écrit un instantané horodaté, sans donnée personnelle, dans
# ce dossier (jamais commis : voir .gitignore de ovh-pending/).
set -euo pipefail
SCRIPT_NAME="03_inventory_capture"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

OUT_DIR="$(dirname "${BASH_SOURCE[0]}")/evidence"
mkdir -p "${OUT_DIR}"
OUT_FILE="${OUT_DIR}/inventory-$(date -u +%Y%m%dT%H%M%SZ).txt"

{
  echo "== Inventaire VPS OVH — $(date -u +%FT%TZ) =="
  echo "-- Statut des conteneurs --"
  ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml ps"
  echo "-- Révision applicative en service --"
  ssh_run "curl -sf https://${OVH_SSH_HOST}/api/health/ready"
  echo
  echo "-- Révision Alembic en base --"
  ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T postgres psql -U schoolflow -d schoolflow -tAc 'SELECT version_num FROM alembic_version;'"
  echo "-- Images conservées pour retour arrière --"
  ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/scripts/images-rollback.sh lister"
} | tee "${OUT_FILE}"

echo "== Inventaire écrit : ${OUT_FILE} (lecture seule, non commis) =="
