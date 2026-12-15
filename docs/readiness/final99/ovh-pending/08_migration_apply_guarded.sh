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

# La sauvegarde préalable (04) est exigée, pas seulement rappelée : chemin du
# fichier produit par 04, vérifié sur l'hôte (non vide, lisible par pg_restore).
[[ -n "${OVH_BACKUP_FILE:-}" ]] || pending "OVH_BACKUP_FILE absent : exécuter 04_predeploy_backup.sh et fournir le chemin du fichier produit."
ssh_run "test -s '${OVH_BACKUP_FILE}' && sudo docker run --rm -i postgres:16-alpine pg_restore --list > /dev/null < '${OVH_BACKUP_FILE}'" \
  || { echo "ÉCHEC: sauvegarde ${OVH_BACKUP_FILE} absente, vide ou illisible — migration NON lancée." >&2; exit 1; }
echo "Sauvegarde préalable vérifiée : ${OVH_BACKUP_FILE}"

echo "== 08. Application réelle des migrations (${OVH_SSH_HOST}) =="
echo "Attention : deploy.sh fait un déploiement COMPLET (construction, migrations, redémarrage), pas seulement les migrations. La migration 20261214_0004 n'est pas compatible avec l'ancienne version de l'API."

ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/deploy.sh"

echo "== deploy.sh terminé (build, migrations, redémarrage, contrôle de santé inclus). =="
echo "Vérifier ensuite : curl -s https://${OVH_SSH_HOST}/api/health/ready"
