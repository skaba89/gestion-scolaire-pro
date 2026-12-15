#!/usr/bin/env bash
# F19 — 14/15. Chronométrage réel de la remise en route sur un VPS NEUF
# (deploy/vps/README.md § « Remise en route sur un nouveau VPS »), jamais
# mesurée à ce jour d'après BACKUP_RESTORE_REPORT.md.
#
# Doit tourner UNIQUEMENT sur un VPS jetable dédié à cet essai — jamais sur
# la production. Exige volontairement des variables SÉPARÉES de
# OVH_SSH_HOST/OVH_SSH_USER pour empêcher toute confusion avec la prod.
set -euo pipefail
SCRIPT_NAME="14_fresh_server_bringup_timed"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

if [[ -z "${OVH_DISPOSABLE_SSH_HOST:-}" || -z "${OVH_DISPOSABLE_SSH_USER:-}" || -z "${OVH_DISPOSABLE_SSH_KEY_PATH:-}" ]]; then
  pending "OVH_DISPOSABLE_SSH_HOST / OVH_DISPOSABLE_SSH_USER / OVH_DISPOSABLE_SSH_KEY_PATH absents — ce script n'utilise jamais OVH_SSH_HOST (production) pour cet essai."
fi
require_destructive_confirmation "$@"

disposable_ssh() {
  ssh -i "${OVH_DISPOSABLE_SSH_KEY_PATH}" -o BatchMode=yes -o ConnectTimeout=10 \
    "${OVH_DISPOSABLE_SSH_USER}@${OVH_DISPOSABLE_SSH_HOST}" "$@"
}

echo "== 14. Remise en route chronométrée sur VPS jetable (${OVH_DISPOSABLE_SSH_HOST}, PAS la production) =="
echo "Suit deploy/vps/README.md § Remise en route sur un nouveau VPS, étapes 1 à 7 (hors sauvegardes/SMTP/surveillance, hors périmètre d'un essai jetable)."
echo "La restauration de données réelle (étape 5) nécessite les clés B2 — fournir OVH_B2_* si l'essai doit aussi la chronométrer ; sinon l'essai part d'une base neuve (étape 6)."

START=$(date +%s)

disposable_ssh "sudo apt-get update -qq && sudo apt-get install -y -qq docker.io docker-compose-plugin rclone qrencode"
disposable_ssh "sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw --force enable"
disposable_ssh "git clone --depth 1 https://github.com/skaba89/gestion-scolaire-pro ~/gestion-scolaire-pro"

echo "ÉTAPE MANUELLE REQUISE : copier .env.docker sur ${OVH_DISPOSABLE_SSH_HOST}:~/gestion-scolaire-pro/.env.docker avant de continuer (jamais automatisé, jamais dans ce dépôt)."
echo "Relancer ce script une fois fait, ou poursuivre à la main avec : up -d --wait postgres redis minio ; rôle restreint (docs/POSTGRES_APP_ROLE.md) ; ./deploy/vps/deploy.sh"

END=$(date +%s)
echo "== Durée mesurée jusqu'ici : $((END - START)) s. Compléter manuellement les étapes dépendant de .env.docker, puis consigner la durée totale dans le rapport final (15). =="
