#!/usr/bin/env bash
# Images de retour arrière de la production VPS.
#
#   images-rollback.sh preserver         étiquette les images EN SERVICE (appelé par deploy.sh avant le build)
#   images-rollback.sh lister            versions disponibles pour un retour arrière
#   images-rollback.sh restaurer <sha>   remet cette version en service puis contrôle /api/health/ready
#
# Pourquoi : `compose build` réattribue l'étiquette :latest. L'ancienne image devient anonyme et le
# premier nettoyage Docker l'efface : au 2026-12-12, aucune image de retour arrière ne restait.
#
# Aucune migration n'est défaite. Si le schéma est en avance sur l'ancienne version sans compatibilité
# déclarée, l'API refuse de démarrer et `restaurer` échoue (voir docs/MIGRATION_GUIDE.md).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$REPO"
SERVICES=(api worker frontend)
KEEP="${ROLLBACK_KEEP:-3}"

die() { echo "ERREUR : $*" >&2; exit 1; }
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || die "ROLLBACK_KEEP doit être un entier ≥ 1"

compose() { sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml "$@"; }
inspect() { sudo docker inspect --format "$1" "$2"; }
container_of() { compose ps -q "$1"; }
# Nom d'image sans étiquette, tel que compose l'a donné au conteneur (ex. gestion-scolaire-pro-api).
repo_of() { local ref; ref="$(inspect '{{.Config.Image}}' "$1")"; echo "${ref%%:*}"; }

running_sha() {
  inspect '{{range .Config.Env}}{{println .}}{{end}}' "$1" | sed -n 's/^RELEASE_SHA=//p'
}

preserver() {
  local api sha service cid image repo tag
  api="$(container_of api)"
  if [ -z "$api" ]; then
    echo "Aucune API en service (première installation) : rien à conserver."
    return 0
  fi
  sha="$(running_sha "$api")"
  [[ "$sha" =~ ^[0-9a-f]{7,40}$ ]] || die "version en service inconnue (RELEASE_SHA='$sha') : images non conservées"

  # Tout vérifier avant d'étiqueter : un jeu incomplet ne permettrait aucun retour arrière.
  for service in "${SERVICES[@]}"; do
    [ -n "$(container_of "$service")" ] || die "service '$service' absent : jeu de retour arrière incomplet"
  done
  for service in "${SERVICES[@]}"; do
    cid="$(container_of "$service")"
    image="$(inspect '{{.Image}}' "$cid")"
    repo="$(repo_of "$cid")"
    sudo docker tag "$image" "$repo:rollback-$sha"
    echo "Conservée : $repo:rollback-$sha"
    # Plus récentes d'abord ; la version en service n'est jamais retirée. Seule l'étiquette est
    # retirée : Docker garde une image encore utilisée par un conteneur ou une autre étiquette.
    sudo docker image ls --filter "reference=$repo:rollback-*" --format '{{.Tag}}' \
      | { grep -vx "rollback-$sha" || true; } | tail -n "+$KEEP" \
      | while read -r tag; do sudo docker image rm "$repo:$tag" >/dev/null; echo "Retirée : $repo:$tag"; done
  done
}

lister() {
  local api
  api="$(container_of api)"
  [ -n "$api" ] || die "aucune API en service"
  echo "En service : $(running_sha "$api")"
  sudo docker image ls --filter "reference=$(repo_of "$api"):rollback-*" --format '{{.Tag}}  (image créée : {{.CreatedAt}})'
}

restaurer() {
  local sha="${1:-}" service cid repo domain
  [[ "$sha" =~ ^[0-9a-f]{7,40}$ ]] || die "usage : images-rollback.sh restaurer <sha>"
  local repos=()
  for service in "${SERVICES[@]}"; do
    cid="$(container_of "$service")"
    [ -n "$cid" ] || die "service '$service' absent"
    repo="$(repo_of "$cid")"
    sudo docker image inspect "$repo:rollback-$sha" >/dev/null 2>&1 || die "image $repo:rollback-$sha introuvable"
    repos+=("$repo")
  done
  # La version que l'on quitte reste disponible (retour en avant).
  KEEP=$((KEEP + 1)) preserver
  for repo in "${repos[@]}"; do sudo docker tag "$repo:rollback-$sha" "$repo:latest"; done
  compose up -d --wait --no-build "${SERVICES[@]}"

  domain="$(grep -E '^VPS_DOMAIN=' .env.docker | cut -d= -f2-)"
  curl -fsS --retry 5 --retry-delay 3 --retry-all-errors \
    --resolve "${domain}:443:127.0.0.1" "https://${domain}/api/health/ready" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["status"], d.get("release_sha")); sys.exit(d["status"] != "healthy" or d.get("release_sha") != sys.argv[1])' "$sha" \
    || die "la version $sha ne répond pas correctement"
}

case "${1:-}" in
  preserver) preserver ;;
  lister) lister ;;
  restaurer) restaurer "${2:-}" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
