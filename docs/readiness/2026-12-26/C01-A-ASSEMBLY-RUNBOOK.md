# C01-A — Assemblage de preuves métier source et restaurée

Ce lot complète les exports réels issus du programme `export_c01a_postgres.py`.
Il **n'effectue aucun dump, aucune restauration, aucun accès PostgreSQL** et ne
certifie pas l'origine des exports. Ne jamais utiliser un dump de production
ou de données de mineurs réels pour cette qualification.

## Entrées

- Deux fichiers JSON locaux produits indépendamment : `/tmp/c01a-source.json`
  et `/tmp/c01a-restored.json`. Le script refuse les chemins identiques,
  hardlinks, symlinks, fichiers supérieurs à 2 Mo ou exports avec clés en trop.
- Un SHA candidat de 40 caractères, une révision Alembic et des RTO/RPO
  **réellement mesurés** et validés indépendamment.
- `source_kind=synthetic`, `isolated=true` et `network_disabled=true`
  sont **des déclarations de l'opérateur**, pas des preuves automatiques.

## Exemple d'exécution sur un environnement jetable

```bash
python3 scripts/readiness/assemble_c01a_evidence.py \
  --source /tmp/c01a-source.json \
  --restored /tmp/c01a-restored.json \
  --output /tmp/c01a-evidence.json \
  --commit "$(git rev-parse HEAD)" \
  --alembic-revision 20261130_0002 \
  --rto-seconds 50 \
  --rpo-seconds 300

python3 scripts/readiness/verify_business_restore.py \
  --evidence /tmp/c01a-evidence.json
```

Ne pas copier l'export source vers `restored`. Deux fichiers distincts ne
garantissent **pas** deux extractions indépendantes. Le script calcule les
SHA-256 et valide les mêmes agrégats métier, mais un SHA-256 identique est
normal si les données restaurées sont exactement identiques à la source.

Les preuves vérifiables **externes** nécessaires : journaux de pg_dump et de
pg_restore, version Alembic sur les deux bases, isolation des conteneurs,
commandes RLS sous rôle sans BYPASSRLS, données strictement synthétiques,
horodatages de sauvegarde et de fin de restauration.

## Sortie et limites

Seul un manifeste PASS est écrit, avec permissions locales 0600 et sans
écrasement. Une divergence bloque avec code 1 ; une entrée invalide bloque
avec code 2. Le code 0 **n'est ni un GO production ni la preuve d'une
restauration réellement accomplie**. Les attestations doivent être vérifiées
par un opérateur habilité avant toute décision institutionnelle.
