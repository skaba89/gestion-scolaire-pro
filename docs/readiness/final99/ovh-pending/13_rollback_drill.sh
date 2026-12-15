#!/usr/bin/env bash
# F19 — 13/15. Exercice de retour arrière réel, sur le VPS réel : confirme
# que `deploy/vps/scripts/images-rollback.sh restaurer <sha>` fonctionne
# vraiment, pas seulement sur le papier. Opération qui modifie un état réel.
set -euo pipefail
SCRIPT_NAME="13_rollback_drill"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access
require_destructive_confirmation "$@"

if [[ -z "${OVH_ROLLBACK_SHA:-}" ]]; then
  pending "OVH_ROLLBACK_SHA absent (SHA complet de la version à restaurer — voir 'images-rollback.sh lister')."
fi

echo "== 13. Exercice de retour arrière vers ${OVH_ROLLBACK_SHA} (${OVH_SSH_HOST}) =="
ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/scripts/images-rollback.sh lister"
ssh_run "cd ~/gestion-scolaire-pro && ./deploy/vps/scripts/images-rollback.sh restaurer '${OVH_ROLLBACK_SHA}'"

echo "-- Vérification post-retour-arrière --"
ssh_run "curl -sf https://${OVH_SSH_HOST}/api/health/ready"

echo "== Retour arrière terminé et vérifié. Redéployer la version voulue ensuite avec 09. =="
