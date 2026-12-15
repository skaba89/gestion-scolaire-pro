#!/usr/bin/env bash
# Aide commune aux scripts de docs/readiness/final99/ovh-pending/.
#
# Aucun secret, aucune adresse, aucun identifiant n'est écrit ici : tout vient
# de variables d'environnement que l'opérateur humain fournit au moment réel
# de l'exécution, sur le VPS ou via SSH vers lui. Tant qu'elles sont absentes,
# chaque script marque son opération PENDING_OVH_ACCESS et s'arrête sans
# tenter la moindre connexion réseau ni modification locale.
#
# À charger avec : source "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"

set -euo pipefail

SCRIPT_NAME="${SCRIPT_NAME:-$(basename "${0:-script}")}"

# Variables attendues (toutes à fournir par l'opérateur, jamais par ce dépôt) :
#   OVH_SSH_HOST      hôte ou IP du VPS de production (ex. academy-guineenne.org)
#   OVH_SSH_USER       utilisateur SSH avec sudo sur le VPS
#   OVH_SSH_KEY_PATH  chemin local vers la clé privée SSH (jamais commise)
#
# Variable supplémentaire exigée par les opérations qui modifient un état réel
# (migration, déploiement, retour arrière, remise en route) :
#   OVH_CONFIRM_DESTRUCTIVE=1   + argument --yes-i-understand sur la ligne de commande

# Code de sortie réservé à « non exécuté » : 3, jamais 0. Un script qui n'a
# rien fait ne doit pas pouvoir être lu comme une réussite par un enchaînement
# (`&&`, CI, boucle). 0 = exécuté et réussi ; 1 = exécuté et en échec.
PENDING_EXIT_CODE=3

pending() {
  echo "PENDING_OVH_ACCESS: ${SCRIPT_NAME} — $1" >&2
  echo "Aucune action n'a été tentée (ni connexion réseau, ni modification locale). Code de sortie ${PENDING_EXIT_CODE} : NON EXÉCUTÉ, pas une réussite." >&2
  exit "${PENDING_EXIT_CODE}"
}

require_ssh_access() {
  if [[ -z "${OVH_SSH_HOST:-}" || -z "${OVH_SSH_USER:-}" || -z "${OVH_SSH_KEY_PATH:-}" ]]; then
    pending "variables OVH_SSH_HOST / OVH_SSH_USER / OVH_SSH_KEY_PATH absentes (pas d'accès VPS OVH depuis cette exécution)."
  fi
  if [[ ! -f "${OVH_SSH_KEY_PATH}" ]]; then
    pending "OVH_SSH_KEY_PATH (${OVH_SSH_KEY_PATH}) introuvable."
  fi
}

require_destructive_confirmation() {
  local flag_seen=0
  for arg in "$@"; do
    [[ "$arg" == "--yes-i-understand" ]] && flag_seen=1
  done
  if [[ "${OVH_CONFIRM_DESTRUCTIVE:-0}" != "1" || "$flag_seen" -ne 1 ]]; then
    pending "opération modifiant un état réel : exige OVH_CONFIRM_DESTRUCTIVE=1 ET l'argument --yes-i-understand, les deux à la décision explicite de l'opérateur humain. Jamais déclenché automatiquement (CI ou agent)."
  fi
}

# Exécute une commande à distance sur le VPS via SSH. N'est jamais appelée
# avant require_ssh_access (donc jamais si les variables sont absentes).
ssh_run() {
  ssh -i "${OVH_SSH_KEY_PATH}" -o BatchMode=yes -o ConnectTimeout=10 \
    "${OVH_SSH_USER}@${OVH_SSH_HOST}" "$@"
}
