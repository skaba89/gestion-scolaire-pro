#!/usr/bin/env bash
# F19 — 12/15. Contrôle de durcissement sécurité du VPS réel, lecture seule :
# pare-feu, ports exposés, en-têtes TLS/HTTP, MFA forcée, aucun port de base
# de données ou Redis accessible depuis Internet.
set -euo pipefail
SCRIPT_NAME="12_security_hardening_check"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 12. Durcissement sécurité (${OVH_SSH_HOST}) =="

echo "-- Pare-feu --"
ssh_run "sudo ufw status verbose"

echo "-- Ports en écoute --"
ssh_run "sudo ss -tlnp"

echo "-- Aucun port Postgres/Redis exposé publiquement (attendu : rien) --"
ssh_run "cd ~/gestion-scolaire-pro && sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml ps postgres redis --format '{{.Name}}: {{.Ports}}'"

echo "-- En-têtes HTTP de sécurité --"
curl -sI "https://${OVH_SSH_HOST}/" | grep -iE 'strict-transport-security|content-security-policy|x-frame-options|x-content-type-options' \
  || echo "aucun en-tête de sécurité détecté (à vérifier dans ~/vps-proxy)"

echo "-- MFA forcée (variable d'environnement applicative) --"
ssh_run "grep -q '^ENFORCE_MFA=true' ~/gestion-scolaire-pro/.env.docker && echo 'ENFORCE_MFA=true (conforme)' || echo 'ENFORCE_MFA absent ou désactivée — À CORRIGER'"

echo "== Contrôle de durcissement terminé : aucune modification effectuée. =="
