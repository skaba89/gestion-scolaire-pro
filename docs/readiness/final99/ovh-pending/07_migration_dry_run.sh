#!/usr/bin/env bash
# F19 — 7/15. Répétition des migrations Alembic restantes sur une COPIE JETABLE
# de la base (montée, totaux, RLS, droits du rôle applicatif, retour arrière).
#
# Remplace l'ancienne version, qui créait la copie DANS le PostgreSQL de
# production (`createdb -T`, refusé tant que l'API est connectée) puis appelait
# `alembic upgrade head --sql` (mode hors ligne impossible avec
# 20261214_0004, qui lit le schéma réel pour trouver les colonnes à convertir).
#
# La logique est dans lib/rehearse_migrations.sh, envoyée telle quelle à
# l'hôte : la base source n'y est que lue (pg_dump) ; tout le reste tourne
# dans des conteneurs éphémères bornés, supprimés à la fin.
#
# Données réelles : la copie de la PRODUCTION contient des données
# personnelles. Ne l'exécuter contre la production qu'avec l'accord explicite
# du propriétaire ; par défaut, viser la recette (données fictives).
#
# Variables : accès SSH (lib/common.sh) +
#   OVH_SRC_PG_CONTAINER  ex. gsp-rec-postgres-1
#   OVH_SRC_DB            ex. schoolflow_rec
#   OVH_SRC_USER          ex. schoolflow
#   OVH_APP_ROLE          ex. rec_app (recette) / schoolflow_app (production)
#   OVH_RC_API_IMAGE      image API de la version candidate, déjà présente sur l'hôte
set -euo pipefail
SCRIPT_NAME="07_migration_dry_run"
source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

require_ssh_access
for v in OVH_SRC_PG_CONTAINER OVH_SRC_DB OVH_SRC_USER OVH_APP_ROLE OVH_RC_API_IMAGE; do
  [[ -n "${!v:-}" ]] || pending "variable ${v} absente."
done

OUT_DIR="$(dirname "${BASH_SOURCE[0]}")/evidence"
mkdir -p "${OUT_DIR}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
echo "== 07. Répétition des migrations sur copie jetable (${OVH_SSH_HOST}, source ${OVH_SRC_PG_CONTAINER}/${OVH_SRC_DB}) =="

set +e
ssh_run "SRC_PG_CONTAINER='${OVH_SRC_PG_CONTAINER}' SRC_DB='${OVH_SRC_DB}' SRC_USER='${OVH_SRC_USER}' APP_ROLE='${OVH_APP_ROLE}' API_IMAGE='${OVH_RC_API_IMAGE}' OUT_DIR=/tmp/final99-07-${STAMP} bash -s" \
  < "$(dirname "${BASH_SOURCE[0]}")/lib/rehearse_migrations.sh" | tee "${OUT_DIR}/07_migration_dry_run_${STAMP}.log"
rc=${PIPESTATUS[0]}
set -e
echo "== Code de sortie de la répétition : ${rc} (0 = PASS, 1 = FAIL) =="
exit "${rc}"
