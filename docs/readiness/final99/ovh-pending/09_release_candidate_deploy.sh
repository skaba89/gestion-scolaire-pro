#!/usr/bin/env bash
# F19 — 9/15. Déploiement d'une Release Candidate identifiée (tag ou commit
# précis — voir RELEASE_CANDIDATE.md) sur le VPS, à la différence de 08 qui
# ne fait que rattraper les migrations sur le code déjà en place.
#
# Opération qui modifie un état réel : exige la confirmation explicite.
# N'appelle que `git checkout` + `deploy/vps/deploy.sh`, déjà existants.
set -euo pipefail
SCRIPT_NAME="09_release_candidate_deploy"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access
require_destructive_confirmation "$@"

if [[ -z "${OVH_RELEASE_REF:-}" ]]; then
  pending "OVH_RELEASE_REF absent (tag ou commit exact de la Release Candidate à déployer, ex. v99-rc1 ou un SHA complet)."
fi

echo "== 09. Déploiement de la Release Candidate ${OVH_RELEASE_REF} (${OVH_SSH_HOST}) =="
echo "Prérequis attendu : 04_predeploy_backup.sh et 07_migration_dry_run.sh déjà exécutés pour ce run."

ssh_run "cd ~/gestion-scolaire-pro && git fetch --all --tags && git checkout '${OVH_RELEASE_REF}'"
ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/deploy.sh"

echo "-- Vérification de la révision en service --"
ssh_run "curl -sf https://${OVH_SSH_HOST}/api/health/ready"

echo "== Déploiement terminé. En cas de problème : 13_rollback_drill.sh (images conservées par deploy.sh). =="
