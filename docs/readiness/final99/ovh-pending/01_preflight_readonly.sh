#!/usr/bin/env bash
# F19 — 1/15. Contrôle préalable, lecture seule : le VPS est-il joignable et
# dans l'état attendu avant toute autre opération de ce dossier ?
#
# Ne modifie rien. Vérifie : SSH joignable, Docker + plugin compose présents,
# espace disque disponible, domaine DNS résolu, service déjà en ligne.
set -euo pipefail
SCRIPT_NAME="01_preflight_readonly"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 01. Préflight lecture seule (${OVH_SSH_HOST}) =="

echo "-- SSH --"
ssh_run "echo ok" || { echo "Échec SSH" >&2; exit 1; }

echo "-- Docker --"
ssh_run "docker --version && docker compose version"

echo "-- Espace disque --"
ssh_run "df -h / /var/lib/docker 2>/dev/null || df -h /"

echo "-- Pare-feu (attendu : OpenSSH, 80/tcp, 443/tcp) --"
ssh_run "sudo ufw status || true"

echo "-- Service déjà en ligne --"
ssh_run "curl -sf -o /dev/null -w 'HTTP %{http_code}\n' https://${OVH_SSH_HOST}/api/health/ready || echo 'non joignable (normal si premier déploiement)'"

echo "== Préflight terminé : aucune modification effectuée. =="
