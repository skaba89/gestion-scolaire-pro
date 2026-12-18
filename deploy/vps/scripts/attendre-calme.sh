#!/usr/bin/env bash
# Attend que la charge de l'hôte (moyenne sur 1 minute) passe sous un seuil avant une opération lourde.
# Sort en code 3, sans rien avoir fait, si le calme ne vient pas dans le délai.
#
# Pourquoi : le VPS (6 cœurs) est partagé avec d'autres applications. Le 2026-12-18, la construction
# des images pendant un déploiement a porté la charge à 36 et ralenti le site pendant ~3,5 min.
#
# Réglages : SEUIL_CHARGE (8), ATTENTE_MAX_S (900), PAS_S (30), FICHIER_CHARGE (/proc/loadavg, pour les tests).
set -euo pipefail
SEUIL="${SEUIL_CHARGE:-8}"
MAX="${ATTENTE_MAX_S:-900}"
PAS="${PAS_S:-30}"
FICHIER="${FICHIER_CHARGE:-/proc/loadavg}"

charge() { cut -d' ' -f1 "$FICHIER"; }
sous_seuil() { awk -v c="$(charge)" -v s="$SEUIL" 'BEGIN { exit !(c < s) }'; }

debut=$(date +%s)
until sous_seuil; do
  ecoule=$(( $(date +%s) - debut ))
  if [ "$ecoule" -ge "$MAX" ]; then
    echo "Charge $(charge) ≥ $SEUIL depuis ${ecoule} s : abandon, rien n'a été modifié. Relancer plus tard." >&2
    exit 3
  fi
  echo "Charge $(charge) ≥ $SEUIL : attente (${ecoule}/${MAX} s)…"
  sleep "$PAS"
done
echo "Charge $(charge) < $SEUIL : on continue."
