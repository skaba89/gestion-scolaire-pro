#!/usr/bin/env bash
# F19 — 8/15. Application réelle des migrations en attente sur la base de
# production. Opération qui modifie un état réel : exige la confirmation
# explicite en plus de l'accès SSH (voir lib/common.sh).
#
# N'appelle que `deploy/vps/deploy.sh`, qui applique déjà les migrations
# comme une étape de son déroulé normal — ce script ne réimplémente rien, il
# documente seulement l'étape et rappelle la sauvegarde préalable (04).
set -euo pipefail
SCRIPT_NAME="08_migration_apply_guarded"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access
require_destructive_confirmation "$@"

echo "== 08. Application réelle des migrations (${OVH_SSH_HOST}) =="
echo "Prérequis attendu : 04_predeploy_backup.sh déjà exécuté pour ce run. Ce script ne le vérifie pas lui-même — à l'opérateur de s'en assurer."

ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/deploy.sh"

echo "== deploy.sh terminé (build, migrations, redémarrage, contrôle de santé inclus). =="
echo "Vérifier ensuite : curl -s https://${OVH_SSH_HOST}/api/health/ready"
