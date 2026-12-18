#!/usr/bin/env bash
# Mise à jour de la production VPS : pull → images de retour arrière → images de la CI (ghcr.io) → migrations (rôle migrateur) → redémarrage.
# Construire sur place (ancien comportement) : DEPLOY_BUILD_LOCAL=1 ./deploy/vps/deploy.sh
# Usage (depuis n'importe où) : ./deploy/vps/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
C="sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml"
# Hôte partagé : ne rien commencer tant qu'il est chargé (abandon sans effet après 15 min).
./deploy/vps/scripts/attendre-calme.sh
git pull --ff-only
# Avant de remplacer :latest : garder les images en service pour un retour arrière.
./deploy/vps/scripts/images-rollback.sh preserver
if [ "${DEPLOY_BUILD_LOCAL:-0}" = 1 ]; then
  # Secours : construction sur l'hôte, une image à la fois (charge 36–45 constatée le 2026-12-18).
  SHA="$(git rev-parse --short=8 HEAD)"
  for service in api worker frontend; do
    $C build --build-arg RELEASE_SHA="$SHA" "$service"
  done
else
  # Images construites par la CI (.github/workflows/publish-images.yml) pour CE commit exactement.
  # Publiées seulement si la CI de ce commit est verte (porte de qualité P601).
  # Absente (CI en cours ou en échec, paquet privé) : arrêt, les services en place continuent de tourner.
  REG="${GSP_IMAGE_REGISTRY:-ghcr.io/skaba89/gestion-scolaire-pro}"
  REV="$(git rev-parse HEAD)"
  # Noms locaux attendus par compose (projet-service:latest), lus dans la configuration.
  PROJECT="$($C config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
  for image in api frontend; do
    if ! sudo docker pull -q "$REG-$image:$REV"; then
      echo "ERREUR : image $REG-$image:$REV introuvable. Elle n'est publiée qu'après une CI verte :" >&2
      echo "attendre « CI » puis « Publish images » sur GitHub, vérifier que la CI de ce commit a réussi" >&2
      echo "et que le paquet est public, ou construire sur place : DEPLOY_BUILD_LOCAL=1 $0" >&2
      exit 4
    fi
  done
  sudo docker tag "$REG-api:$REV" "$PROJECT-api:latest"
  sudo docker tag "$REG-api:$REV" "$PROJECT-worker:latest"
  sudo docker tag "$REG-frontend:$REV" "$PROJECT-frontend:latest"
  # Seules les étiquettes locales restent (les couches sont partagées) : pas d'accumulation.
  sudo docker rmi "$REG-api:$REV" "$REG-frontend:$REV" >/dev/null
fi
$C up -d --wait postgres redis minio
$C run --rm --no-deps api alembic upgrade head
$C up -d --wait

# Cache de build Docker : il grossit à chaque déploiement (≈ 14 Go en un jour
# sur ce VPS). On ne garde que les 7 derniers jours ; ni images, ni
# conteneurs, ni volumes ne sont touchés.
sudo docker builder prune -f --filter until=168h >/dev/null

# Contrôle de bout en bout (proxy commun ~/vps-proxy → nginx → API) sur le vrai
# domaine, résolu localement : un simple `curl http://localhost` n'atteint aucun
# site Caddy (réponse vide, que curl -f considère pourtant comme un succès).
# La version qui répond doit être celle demandée (P601) : même contrôle que
# `images-rollback.sh restaurer`. Images CI et construction locale portent le SHA court (8).
DOMAIN="$(grep -E '^VPS_DOMAIN=' .env.docker | cut -d= -f2-)"
ATTENDU="$(git rev-parse --short=8 HEAD)"
if ! curl -fsS --retry 5 --retry-delay 3 --retry-all-errors \
  --resolve "${DOMAIN}:443:127.0.0.1" "https://${DOMAIN}/api/health/ready" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["status"], d.get("release_sha")); sys.exit(d["status"] != "healthy" or d.get("release_sha") != sys.argv[1])' "$ATTENDU"; then
  echo "ERREUR : l'API ne répond pas « healthy » en version $ATTENDU." >&2
  echo "Retour arrière : ./deploy/vps/scripts/images-rollback.sh lister, puis restaurer <sha>." >&2
  exit 5
fi
