#!/usr/bin/env bash
# F19 — 2/15. Vérification DNS/TLS, lecture seule : le domaine pointe-t-il
# bien vers le VPS, et le certificat Let's Encrypt (géré par ~/vps-proxy,
# cf. deploy/vps/README.md) est-il valide et pas près d'expirer ?
#
# Ne modifie rien.
set -euo pipefail
SCRIPT_NAME="02_dns_tls_verification"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access

echo "== 02. DNS/TLS (${OVH_SSH_HOST}) =="

echo "-- Résolution DNS locale (vue depuis ce poste) --"
getent hosts "${OVH_SSH_HOST}" || echo "non résolu depuis ce poste (normal hors accès réseau OVH)"

echo "-- IP publique vue par le VPS lui-même --"
ssh_run "curl -s https://ifconfig.me || true; echo"

echo "-- Certificat TLS (date d'expiration) --"
ssh_run "echo | openssl s_client -servername '${OVH_SSH_HOST}' -connect '${OVH_SSH_HOST}:443' 2>/dev/null | openssl x509 -noout -enddate" \
  || echo "lecture du certificat impossible depuis le VPS (vérifier ~/vps-proxy)"

echo "== Vérification DNS/TLS terminée : aucune modification effectuée. =="
