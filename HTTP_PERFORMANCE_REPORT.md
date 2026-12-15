# F02 — Performance HTTP, environnement isolé (2026-12-15)

Mesure réelle, **hors VPS OVH et hors production** (aucun accès à l'un ou
l'autre depuis cette session), dans un conteneur jetable dédié à cette
mission. Objectif : vérifier si un problème de performance réel et nouveau
existe sur les endpoints métier les plus consultés, avec preuve (`EXPLAIN
ANALYZE`, chiffres mesurés) avant toute correction.

## 1. Méthode exacte

- **Base de données** : PostgreSQL 16 (cluster local du conteneur, démarré
  via `pg_ctlcluster 16 main start`), base jetable `gsp_perf_test`, créée et
  migrée avec `alembic upgrade head` (une seule head, `20261214_0004`,
  69 révisions appliquées sans erreur). Rôle migrateur temporaire
  (`gsp_migrator`, `BYPASSRLS`/superuser le temps des migrations — nécessaire
  pour la révision `20261007_0001`, qui crée une fonction RLS-dépendante,
  exactement comme documenté par son propre message d'erreur).
- **Rôle applicatif** : `gsp_app`, créé sur le modèle de
  `scripts/ci/e2e_app_role.sql` (`NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOBYPASSRLS`, droits `SELECT/INSERT/UPDATE/DELETE` sur les tables,
  `schema_migration_compat` repassée en lecture seule). L'API a démarré sous
  ce rôle et a elle-même journalisé : *« Rôle PostgreSQL applicatif
  'gsp_app' : Row-Level Security effectif (ni superutilisateur, ni
  BYPASSRLS) »* — la RLS était donc réellement active pendant la mesure, pas
  contournée.
- **Redis** : `redis-server --daemonize yes --port 6379`, `save ""` pour ne
  pas écrire de `dump.rdb`.
- **Données** : un script ad hoc (`/tmp/seed_perf_tenant.py`, non versionné —
  voir § 5) a créé **un tenant unique** avec 1 000 élèves, 10 classes,
  15 matières, 15 000 notes (1 note par élève et par matière) et 60 000
  présences (60 jours par élève). Ordre de grandeur comparable à la vague
  REC du 13 décembre 2026 (1 006 élèves / 20 120 notes / 60 360 présences —
  `docs/readiness/2026-12-26/WAVE-2026-12-13-REC-EVIDENCE.md`), pour que les
  listes ne soient pas mesurées vides (l'erreur que corrige justement cette
  vague-là).
- **API** : `uvicorn app.main:app --host 127.0.0.1 --port 8011 --workers 1`
  (DEBUG=false, CORS minimal, un seul process — voir limite § 4).
  Authentification réelle : connexion + MFA TOTP (compte provisionné avec
  secret TOTP, comme `backend/scripts/provision_load_test_tenants.py`),
  jeton Bearer réel utilisé pour chaque requête mesurée.
- **Outil de mesure** : script Python ad hoc (`/tmp/measure_f02.py`, non
  versionné), `http.client` en boucle fermée, 127.0.0.1 uniquement, aucune
  dépendance réseau externe. `k6` et `locust` ne sont pas préinstallés dans
  ce conteneur ; `pip install locust` a réussi (PyPI atteignable) mais le
  script maison, plus simple à contrôler pour une mesure ponctuelle en
  boucle fermée, a été préféré et suffit pour ce périmètre. p50/p95/p99
  calculés par percentile classique (même formule que
  `scripts/readiness/measure_loopback_http_load.py`).

## 2. Endpoints mesurés

| Parcours | Endpoint |
|---|---|
| Liste des élèves | `GET /api/v1/students/?page_size=25` |
| Liste des notes | `GET /api/v1/grades/?page_size=25` |
| Liste des présences | `GET /api/v1/attendance/?page_size=25` |
| Tableau de bord financier | `GET /api/v1/analytics/financial-kpis/` |

## 3. Résultats mesurés

### 3.1 Séquentiel (1 connexion, 50 requêtes/endpoint)

| Endpoint | p50 | p95 | p99 | erreurs |
|---|---|---|---|---|
| Élèves | 12,9 ms | 18,9 ms | 23,2 ms | 0/50 |
| Notes | 13,6 ms | 18,5 ms | 21,5 ms | 0/50 |
| Présences | 20,0 ms | 25,6 ms | 27,7 ms | 0/50 |
| Tableau financier | 10,0 ms | 16,0 ms | 18,9 ms | 0/50 |

### 3.2 Charge concurrente (1 seul worker uvicorn)

| Endpoint | 10 util. p95/p99 | 25 util. p95/p99 | 50 util. p95/p99 |
|---|---|---|---|
| Élèves | 202 / 234 ms | 707 / 876 ms | 1 281 / 1 419 ms |
| Notes | 236 / 269 ms | 777 / 942 ms | 1 434 / 1 798 ms |
| Présences | 273 / 291 ms | 860 / 1 109 ms | 1 489 / 1 674 ms |
| Tableau financier | 196 / 215 ms | 568 / 725 ms | 1 398 / 1 819 ms |

0 erreur (0 code ≠ 200) sur les 4 400 requêtes mesurées, tous paliers
confondus. Débit observé : 50 à 70 req/s selon le palier et l'endpoint —
plafonné par le worker unique, pas par la base (voir § 4).

Seuils de préqualification de `REC-PERFORMANCE-SLO-PRECHECK.md`
(p95 ≤ 1000 ms, p99 ≤ 2500 ms, erreurs ≤ 1 %) : **respectés jusqu'à
25 utilisateurs simultanés** sur les 4 parcours ; à 50 utilisateurs, p95
dépasse 1000 ms sur les 4 parcours mais p99 reste sous 2500 ms et le taux
d'erreur reste à 0 %.

## 4. Limite assumée : un seul worker, une seule instance

Cette mesure tourne avec **un seul process uvicorn** sur **un seul CPU
partagé avec tout le conteneur de session**. La dégradation entre 10 et
50 utilisateurs simultanés est cohérente avec une file d'attente sur un seul
worker (les temps **séquentiels**, ligne 3.1, restent tous sous 28 ms) et ne
prouve donc PAS un défaut de requête ou d'index : c'est un artefact de cet
environnement minimal, pas une mesure de capacité réelle. Contrairement à la
vague REC du 13 décembre (API à 3 CPU et 4 workers, PostgreSQL à 2 CPU, vrai
VPS), cette mesure ne peut donc pas remplacer une campagne de charge
représentative multi-workers ; elle complète F02 pour ce qui est accessible
sans VPS OVH : l'absence de régression au niveau requête/index, en isolation.

Aucune charge concurrente réelle au niveau réseau (pas de clients distants,
pas de nginx devant l'API) : la mesure passe directement en loopback, comme
`scripts/readiness/measure_loopback_http_load.py` le fait pour l'endpoint de
santé.

## 5. Recherche d'un problème réel : `EXPLAIN ANALYZE`

L'endpoint présences (le plus lent en séquentiel : 20 ms contre 10–14 ms
pour les autres) a été vérifié avec `EXPLAIN (ANALYZE, BUFFERS)`, sous le
rôle `gsp_app`, contexte `app.current_tenant_id` positionné comme le ferait
l'API :

```
Limit (actual time=5.691..5.697 rows=25)
  -> Incremental Sort (Presorted Key: a.date)
     -> Nested Loop Left Join (... Memoize sur students, Hits: 1 Misses: 1000)
        -> Index Scan Backward using ix_attendance_tenant_date on attendance
        -> Index Scan using students_pkey (via Memoize)
Execution Time: 5.800 ms
```

L'index `ix_attendance_tenant_date (tenant_id, date)` est utilisé (scan
arrière, pas de tri complet grâce au tri pré-trié), et PostgreSQL met en
cache (`Memoize`) la jointure vers `students` plutôt que de la refaire ligne
à ligne — pas de N+1 SQL. Les 5,8 ms de requête contre 20 ms de temps de
réponse mesuré s'expliquent par la sérialisation Python et le réseau, du même
ordre que les autres endpoints (ex. tableau financier : requête quasi nulle,
10 ms mesurés en tout).

**Aucun problème de performance réel et nouveau n'a été trouvé dans ce
périmètre.** Les deux causes identifiées par la vague REC du 13 décembre
(export CSV / GC, tri des notes sans index) ont déjà été corrigées et
fusionnées (#738, #739) ; la troisième (contexte RLS réévalué ligne à ligne)
a aussi déjà été traitée (`fix/p0-performance-rls-initplan`, PR #759,
fusionnée le 14 décembre). Aucune migration d'index ni changement de requête
n'a donc été ajouté par cette mission : ce n'est pas une omission, c'est
l'absence de preuve d'un défaut à corriger sur ce périmètre précis
(4 endpoints, 1 tenant à 1 000 élèves, 1 worker).

## 6. Écart avec la recette VPS (WAVE-2026-12-13)

| | Cette mesure (isolée, 1 worker) | WAVE 2026-12-13 (VPS REC, 4 workers) |
|---|---|---|
| p95 à 10 utilisateurs | ≤ 273 ms (4/4 parcours conformes) | 7/7 parcours conformes (167–783 ms) |
| p95 à 25 utilisateurs | ≤ 860 ms (4/4 conformes) | 2 parcours non conformes sur 7 |
| p95 à 50 utilisateurs | 1 281–1 489 ms (4/4 non conformes) | 6 parcours non conformes sur 7 |

Les deux mesures montrent la même tendance (dégradation nette au-delà de
25 utilisateurs) mais ne sont **pas comparables en valeur absolue** : cette
mesure a 1 CPU/1 worker contre 3 CPU/4 workers sur le VPS, et un jeu de
données plus petit sur un seul tenant (1 000 élèves ici contre les mêmes
1 006 côté VPS, mais pas les mêmes volumes d'export/tableau de bord). Elle
ne remplace donc pas le verdict NO-GO performance déjà posé par la vague du
13 décembre pour le déploiement national — elle le complète seulement sur un
point : aucune régression de requête n'a été introduite depuis, sur ces
4 endpoints, à cette échelle.

## 7. Ce qui resterait à faire sur du matériel réel

- Rejouer cette même mesure sur le VPS OVH (hors de portée de cette session
  — chantier F19, `docs/readiness/final99/OVH_PENDING_TASKS.md`), avec
  plusieurs workers et plusieurs CPU, pour confirmer si la dégradation à
  50 utilisateurs vient uniquement du nombre de workers ou si une vraie
  limite de débit de base de données apparaît à cette échelle.
- Étendre la mesure aux parcours déjà identifiés comme coûteux par la vague
  REC (export CSV, admissions, portail parent) : non repris ici, hors du
  périmètre des 4 endpoints demandés pour F02.
- Charge réseau réelle (clients distants, à travers nginx) : non testée ici
  (loopback uniquement).
- Revue QA indépendante de cette mesure, comme l'exige déjà
  `REC-PERFORMANCE-SLO-PRECHECK.md` pour toute mesure de charge.

## 8. Fichiers non versionnés

Le script de seed (`/tmp/seed_perf_tenant.py`), le script de mesure
(`/tmp/measure_f02.py`) et les résultats bruts JSON
(`/tmp/f02_results.json`, `/tmp/f02_50users.json`) sont restés dans le
conteneur de session, pas dans ce dépôt : ils dépendent d'un rôle, d'un mot
de passe et d'un jeton de test propres à cet environnement jetable, comme
les campagnes REC précédentes ne versionnent pas leurs preuves brutes
(`docs/readiness/2026-12-26/WAVE-2026-12-13-REC-EVIDENCE.md`, § « Fichiers
bruts non versionnés »). Les chiffres cités dans ce rapport sont la sortie
réelle de ces scripts, reproduite intégralement aux sections 3 et 5.
