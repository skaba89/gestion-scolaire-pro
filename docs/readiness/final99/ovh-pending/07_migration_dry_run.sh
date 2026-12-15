#!/usr/bin/env bash
# F19 — 7/15. Simulation des migrations Alembic restantes sur une copie de la
# base réelle (pas sur la production) : produit le SQL qui serait exécuté
# (`alembic upgrade head --sql`), sans rien appliquer.
set -euo pipefail
SCRIPT_NAME="07_migration_dry_run"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 07. Simulation des migrations (${OVH_SSH_HOST}) =="
echo "Copie jetable de la base de production, jamais la production elle-même."

REMOTE_TMP_DB="schoolflow_migration_dryrun_$(date -u +%s)"

ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T postgres bash -c \"
  set -e
  createdb -U schoolflow '${REMOTE_TMP_DB}' -T schoolflow
  echo '--- SQL des migrations restantes (simulation) ---'
\""

ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T api bash -c \"
  cd backend
  DATABASE_URL=postgresql://schoolflow@postgres:5432/${REMOTE_TMP_DB} alembic upgrade head --sql
\""

ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T postgres dropdb -U schoolflow '${REMOTE_TMP_DB}'"

echo "== Simulation terminée : copie jetable supprimée, production jamais touchée. =="
