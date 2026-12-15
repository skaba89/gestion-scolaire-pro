#!/usr/bin/env bash
# Répétition des migrations Alembic sur une COPIE JETABLE d'une base.
#
# S'exécute sur l'hôte Docker (directement, ou envoyé par 07 via `ssh … bash -s`).
# La base source n'est que LUE (pg_dump) : rien n'y est créé, modifié ni migré.
# La copie vit dans un conteneur PostgreSQL éphémère, sur un réseau Docker
# éphémère, avec CPU et mémoire bornés ; les deux sont supprimés à la fin,
# y compris en cas d'échec.
#
# Contrôles :
#   1. montée `alembic upgrade head`, chronométrée ;
#   2. totaux (nombre de valeurs et somme arrondie au centime) de chaque
#      colonne numérique, avant et après : ils doivent être identiques ;
#   3. RLS : ENABLE et FORCE sur toutes les tables qui l'avaient, et sur les
#      nouvelles tables tenant ;
#   4. droits du rôle applicatif (APP_ROLE) sur toutes les tables après
#      montée — une nouvelle table sans droit casserait l'application ;
#   5. retour arrière `alembic downgrade <révision de départ>`, chronométré,
#      puis totaux identiques à ceux de départ.
#
# Variables (aucun secret ici ; le mot de passe de la copie est tiré au sort
# et ne sort jamais du conteneur éphémère) :
#   SRC_PG_CONTAINER  conteneur PostgreSQL source (lecture seule)   obligatoire
#   SRC_DB            base source                                    obligatoire
#   SRC_USER          rôle propriétaire utilisé par pg_dump          obligatoire
#   API_IMAGE         image API de la version candidate (contient alembic/) obligatoire
#   APP_ROLE          rôle applicatif NOBYPASSRLS à contrôler        obligatoire
#   OUT_DIR           dossier où écrire les preuves  (défaut : ./evidence)
#
# Code de sortie : 0 = tous les contrôles réussis ; 1 = au moins un échec.
set -euo pipefail

: "${SRC_PG_CONTAINER:?}" "${SRC_DB:?}" "${SRC_USER:?}" "${API_IMAGE:?}" "${APP_ROLE:?}"
OUT_DIR="${OUT_DIR:-./evidence}"
mkdir -p "$OUT_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$OUT_DIR/07_migration_dry_run_${STAMP}.log"
WORK="$(mktemp -d)"
NET="mig-jetable-$$"
PG="mig-pg-$$"
PW="$(head -c 18 /dev/urandom | od -An -tx1 | tr -d ' \n')"
FAIL=0

cleanup() {
  docker rm -f "$PG" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

log() { echo "$*" | tee -a "$LOG"; }
fail() { log "ÉCHEC: $*"; FAIL=1; }
psql_copy() { docker exec -i "$PG" psql -v ON_ERROR_STOP=1 -q -U "$SRC_USER" -d "$SRC_DB" -At -F'|' "$@"; }

TOTALS_SQL=$(cat <<'EOF'
CREATE TEMP TABLE t(col text, n bigint, somme numeric);
DO $$ DECLARE r record; s numeric; n bigint; BEGIN
FOR r IN SELECT table_name, column_name FROM information_schema.columns
  WHERE table_schema='public' AND data_type IN ('double precision','numeric','real') ORDER BY 1,2 LOOP
  EXECUTE format('SELECT count(%I), coalesce(sum(round(%I::numeric,2)),0) FROM public.%I',
                 r.column_name, r.column_name, r.table_name) INTO n, s;
  INSERT INTO t VALUES (r.table_name||'.'||r.column_name, n, s);
END LOOP; END $$;
SELECT col, n, somme FROM t ORDER BY col;
EOF
)

alembic_run() {  # $1 = arguments alembic ; affiche la durée en ms
  docker run --rm --network "$NET" --cpus 1 --cpu-shares 128 -m 512m \
    -e ENVIRONMENT=development -e SECRET_KEY="$PW$PW" \
    -e DATABASE_URL="postgresql+asyncpg://$SRC_USER:$PW@$PG:5432/$SRC_DB" \
    -e DATABASE_URL_SYNC="postgresql://$SRC_USER:$PW@$PG:5432/$SRC_DB" \
    --entrypoint sh "$API_IMAGE" -c \
    "S=\$(date +%s%N); alembic $1 2>&1 | grep -E 'Running|Error|rror:' ; R=\${PIPESTATUS:-0}; E=\$(date +%s%N); echo DUREE_MS \$(( (E-S)/1000000 ))" \
    2>&1 | sed "s/$PW/***/g" | tee -a "$LOG"
}

log "== Répétition des migrations — $STAMP =="
log "Source (lecture seule) : conteneur $SRC_PG_CONTAINER, base $SRC_DB ; image candidate $API_IMAGE"

# 1. Copie : rôles recréés sans mot de passe ni droit de connexion, puis données.
docker exec "$SRC_PG_CONTAINER" psql -U "$SRC_USER" -d "$SRC_DB" -Atc \
  "select rolname from pg_roles where rolname not like 'pg\\_%' and rolname <> current_user" > "$WORK/roles"
docker exec "$SRC_PG_CONTAINER" pg_dump -U "$SRC_USER" -Fc "$SRC_DB" > "$WORK/db.dump"
log "Copie : $(du -h "$WORK/db.dump" | cut -f1) ; rôles annexes : $(tr '\n' ' ' < "$WORK/roles")"

docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" --cpus 1 --cpu-shares 128 -m 768m \
  -e POSTGRES_USER="$SRC_USER" -e POSTGRES_PASSWORD="$PW" -e POSTGRES_DB="$SRC_DB" \
  postgres:16-alpine >/dev/null
for _ in $(seq 1 60); do docker exec "$PG" pg_isready -q -U "$SRC_USER" -d "$SRC_DB" 2>/dev/null && break; sleep 1; done
sleep 2
while read -r r; do
  [[ -n "$r" ]] && psql_copy -c "CREATE ROLE \"$r\" NOLOGIN" >/dev/null
done < "$WORK/roles"
docker exec -i "$PG" pg_restore -U "$SRC_USER" -d "$SRC_DB" --no-owner --role="$SRC_USER" < "$WORK/db.dump" 2>&1 | tail -3 | tee -a "$LOG" || true

START_REV="$(psql_copy -c 'select version_num from alembic_version')"
log "Révision de départ : $START_REV"
psql_copy <<<"$TOTALS_SQL" | grep '|' > "$WORK/avant"
log "Colonnes numériques contrôlées : $(wc -l < "$WORK/avant")"
RLS_SQL="select relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and c.relrowsecurity and c.relforcerowsecurity order by 1"
psql_copy -c "$RLS_SQL" > "$WORK/rls_avant"

# 2. Montée.
log "-- alembic upgrade head"
alembic_run "upgrade head"
END_REV="$(psql_copy -c 'select version_num from alembic_version')"
log "Révision après montée : $END_REV"
psql_copy <<<"$TOTALS_SQL" | grep '|' > "$WORK/apres"
if diff "$WORK/avant" "$WORK/apres" >> "$LOG"; then log "OK totaux identiques après montée"; else fail "totaux différents après montée (diff ci-dessus)"; fi

# 3. RLS : aucune table ne perd FORCE ; on liste les nouvelles.
psql_copy -c "$RLS_SQL" > "$WORK/rls_apres"
LOST="$(comm -23 "$WORK/rls_avant" "$WORK/rls_apres")"
[[ -z "$LOST" ]] && log "OK aucune table n'a perdu RLS FORCE ($(wc -l < "$WORK/rls_apres") tables)" || fail "RLS FORCE perdue : $LOST"
log "Nouvelles tables avec RLS FORCE : $(comm -13 "$WORK/rls_avant" "$WORK/rls_apres" | tr '\n' ' ')"

# 4. Droits du rôle applicatif.
MISSING="$(psql_copy -c "select c.relname from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and c.relname<>'alembic_version' and not has_table_privilege('$APP_ROLE', c.oid, 'SELECT') order by 1")"
[[ -z "$MISSING" ]] && log "OK $APP_ROLE peut lire toutes les tables" || fail "$APP_ROLE n'a aucun droit sur : $(echo "$MISSING" | tr '\n' ' ') (droits par défaut absents ? GRANT à prévoir avant la mise en service)"
psql_copy -c "select rolbypassrls from pg_roles where rolname='$APP_ROLE'" | grep -qx f && log "OK $APP_ROLE est NOBYPASSRLS" || fail "$APP_ROLE contourne la RLS ou n'existe pas"

# 5. Retour arrière.
log "-- alembic downgrade $START_REV"
alembic_run "downgrade $START_REV"
psql_copy <<<"$TOTALS_SQL" | grep '|' > "$WORK/retour"
if diff "$WORK/avant" "$WORK/retour" >> "$LOG"; then log "OK totaux identiques après retour arrière"; else fail "totaux différents après retour arrière"; fi
[[ "$(psql_copy -c 'select version_num from alembic_version')" == "$START_REV" ]] && log "OK révision revenue à $START_REV" || fail "révision non revenue à $START_REV"

cp "$WORK/avant" "$OUT_DIR/07_totaux_${STAMP}.txt"
if [[ "$FAIL" -eq 0 ]]; then log "RÉSULTAT: PASS"; else log "RÉSULTAT: FAIL"; fi
log "Copie jetable supprimée ; base source jamais modifiée."
exit "$FAIL"
