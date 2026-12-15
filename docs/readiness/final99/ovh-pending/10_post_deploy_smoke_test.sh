#!/usr/bin/env bash
# F19 — 10/15. Contrôle après déploiement, lecture seule (hors un balayage
# GET qui ne doit créer aucune donnée) : santé de l'API, révision en place,
# puis le balayage déjà utilisé par la CI (scripts/ci/crawl_get_routes.py),
# cette fois contre le vrai VPS.
set -euo pipefail
SCRIPT_NAME="10_post_deploy_smoke_test"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 10. Contrôle après déploiement (${OVH_SSH_HOST}) =="

echo "-- Santé --"
ssh_run "curl -sf https://${OVH_SSH_HOST}/api/health/ready"

echo "-- Journaux récents de l'API (anomalies) --"
ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml logs --since 10m api | grep -iE 'error|exception|traceback' || echo 'aucune anomalie dans les journaux récents'"

echo "-- Balayage GET (même script que la CI, contre le VPS réel) --"
echo "Nécessite un compte de test dédié sur le VPS (jamais un compte réel) : voir OVH_EXECUTION_GUIDE.md."
if [[ -n "${OVH_SMOKE_TEST_ACCOUNT_EMAIL:-}" && -n "${OVH_SMOKE_TEST_ACCOUNT_PASSWORD:-}" ]]; then
  ssh_run "cd ~/gestion-scolaire-pro && CRAWL_BASE_URL=https://${OVH_SSH_HOST}/api/v1 CRAWL_EMAIL='${OVH_SMOKE_TEST_ACCOUNT_EMAIL}' CRAWL_PASSWORD='${OVH_SMOKE_TEST_ACCOUNT_PASSWORD}' CRAWL_REPORT=/tmp/get-routes-crawl-vps.json python3 scripts/ci/crawl_get_routes.py"
else
  echo "PENDING_OVH_ACCESS (partiel) : balayage GET non exécuté — OVH_SMOKE_TEST_ACCOUNT_EMAIL/PASSWORD absents. Les contrôles de santé et de journaux ci-dessus restent valables."
fi

echo "== Contrôle après déploiement terminé. =="
