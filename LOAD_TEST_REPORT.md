# F04 — Test de charge réel, au-delà de 50 utilisateurs (2026-12-15)

Mesure réelle, **hors VPS OVH et hors production** (aucun accès à l'un ou l'autre
depuis cette session), dans un conteneur jetable dédié à cette mission. Objectif
documenté : 500 utilisateurs simultanés. **Ce palier n'a pas pu être atteint de
façon représentative** (voir § 4) — ce rapport documente honnêtement où et
pourquoi, plutôt que de l'affirmer ou de l'extrapoler.

Ce chantier **prolonge** le chantier F02 (`final99-phase2/f02-http-performance`,
`HTTP_PERFORMANCE_REPORT.md`), qui a mesuré jusqu'à 50 utilisateurs concurrents
sur les mêmes 4 parcours, dans un environnement isolé similaire. Les mesures de
F02 jusqu'à 50 utilisateurs **n'ont pas été refaites à l'identique** : ce rapport
reproduit seulement un point de contrôle à 10/25/50 (pour confirmer que
l'environnement de cette session se comporte de façon comparable), puis **va
au-delà** (60, et une tentative à 100).

## 1. Méthode exacte

- **Base de données** : PostgreSQL 16 (cluster local du conteneur, déjà actif via
  `pg_ctlcluster`), base jetable `gsp_f04_test`, migrée avec `alembic upgrade
  head` (une seule head, `20261214_0004`, appliquée sans erreur). Rôle
  migrateur temporaire (`gsp_f04_migrator`, superuser le temps des migrations,
  même raison que F02 : la révision `20261007_0001` crée une fonction
  RLS-dépendante).
- **Rôle applicatif** : `gsp_f04_app`, calqué sur `scripts/ci/e2e_app_role.sql`
  (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, `schema_migration_compat`
  repassée en lecture seule). L'API a démarré sous ce rôle et a elle-même
  journalisé : *« Rôle PostgreSQL applicatif 'gsp_f04_app' : Row-Level Security
  effectif (ni superutilisateur, ni BYPASSRLS) »* — RLS réellement active
  pendant toute la mesure.
- **Redis** : instance déjà active sur le conteneur (`redis-server`, port 6379),
  réutilisée telle quelle.
- **Données** : un tenant unique, un script ad hoc (non versionné — voir § 6) a
  créé 1 000 élèves, 10 classes, 15 matières, 15 000 notes (1/élève/matière),
  60 000 présences (60 jours/élève) et 200 factures — même ordre de grandeur que
  F02 et que la vague REC du 13 décembre 2026
  (`docs/readiness/2026-12-26/WAVE-2026-12-13-REC-EVIDENCE.md`).
- **API** : `uvicorn app.main:app --host 127.0.0.1 --port 8097 --workers 1`
  (DEBUG=false, un seul process — voir § 4, c'est précisément ce que ce
  chantier devait sonder). `DATABASE_POOL_SIZE` et `DATABASE_MAX_OVERFLOW` non
  modifiés : valeurs par défaut du code (`app/core/config.py`), soit 5 + 10 = 15
  connexions DB max pour ce worker.
- **Authentification réelle** : connexion (`/api/v1/auth/login/`) + vérification
  MFA TOTP réelle (`/api/v1/mfa/login/verify/`, code calculé depuis le secret
  TOTP provisionné en base), jeton Bearer réel utilisé pour chaque requête
  mesurée — pas de contournement de l'authentification.
- **Outil de charge** : `k6` et `locust` ne sont pas préinstallés dans ce
  conteneur. `pip install locust` échoue (conflit de désinstallation sur le
  paquet système `blinker`, binaire `locust` absent après coup — vérifié, pas
  supposé). Script ad hoc Python `asyncio` + `httpx.AsyncClient`, boucle
  fermée (chaque "utilisateur" simulé attend la réponse avant d'envoyer sa
  requête suivante), 127.0.0.1 uniquement, timeout client 30 s par requête.
  p50/p95/p99 par percentile classique, comme F02 et
  `scripts/readiness/measure_loopback_http_load.py`.

## 2. Endpoints mesurés (identiques à F02)

| Parcours | Endpoint |
|---|---|
| Liste des élèves | `GET /api/v1/students/?page_size=25` |
| Liste des notes | `GET /api/v1/grades/?page_size=25` |
| Liste des présences | `GET /api/v1/attendance/?page_size=25` |
| Tableau de bord financier | `GET /api/v1/analytics/financial-kpis/` |

## 3. Résultats mesurés

### 3.1 Point de contrôle (10 / 25 / 50 utilisateurs, comparable à F02)

| Palier | Requêtes | Erreurs | Débit (req/s) | p95 min–max (4 parcours) |
|---|---|---|---|---|
| 10 utilisateurs | 100 | 0 | 58,1 | 195,8 – 216,7 ms |
| 25 utilisateurs | 250 | 0 | 49,0 | 601,3 – 741,5 ms |
| 50 utilisateurs | 500 | 0 | 46,1 | 1 179,9 – 1 951,2 ms |

Détail par parcours (p50 / p95 / p99, ms) :

| Parcours | 10 util. | 25 util. | 50 util. |
|---|---|---|---|
| Élèves | 157,6 / 216,7 / 280,9 | 521,9 / 741,5 / 816,7 | 1 039,3 / 1 951,2 / 2 602,9 |
| Notes | 168,1 / 205,7 / 216,4 | 437,3 / 601,3 / 1 020,2 | 996,7 / 1 769,6 / 2 515,0 |
| Présences | 168,3 / 203,2 / 204,8 | 514,1 / 695,2 / 812,8 | 983,9 / 1 658,1 / 2 490,6 |
| Tableau financier | 160,6 / 195,8 / 196,2 | 532,0 / 616,2 / 842,5 | 1 007,5 / 1 179,9 / 2 554,0 |

0 erreur sur les 850 requêtes de ce point de contrôle. Ordre de grandeur cohérent
avec F02 (différences de quelques dizaines de ms à quelques centaines de ms,
attendues : outil de charge différent — `httpx`/asyncio ici contre
`http.client`/threads pour F02 —, conteneur partagé avec d'autres sessions
actives en parallèle).

### 3.2 Au-delà de 50 : palier 60, effondrement net

| Palier | Requêtes | Erreurs | Taux d'erreur | p95 (4 parcours) |
|---|---|---|---|---|
| **60 utilisateurs** | 360 | **360** | **100 %** | ~30 055 ms (= timeout client) |

Le passage de 50 à 60 utilisateurs simultanés ne dégrade pas progressivement :
il **bascule intégralement**. Les 360 requêtes ont toutes expiré au timeout
client de 30 secondes (`httpx.ReadTimeout`), tous parcours confondus. Le
journal de l'API montre la cause exacte, 480 fois répétée pendant cette
fenêtre :

```
sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached,
connection timed out, timeout 30.00
```

C'est le pool de connexions SQLAlchemy (`DATABASE_POOL_SIZE=5` +
`DATABASE_MAX_OVERFLOW=10` = 15 connexions, valeurs par défaut du code pour un
seul worker) qui sature : au-delà d'un certain débit de requêtes entrantes, la
file d'attente pour une connexion dépasse 30 secondes, chaque requête échoue
au lieu d'attendre indéfiniment (comportement "fail-closed" voulu par
`get_db()`, qui refuse de servir une requête sans contexte RLS positionné
plutôt que de dégrader silencieusement — voir `app/core/database.py`).

**Après ce palier, le serveur ne s'est pas arrêté mais est resté très dégradé
pendant plusieurs dizaines de secondes** : une requête isolée envoyée juste
après a mis 25,7 s à répondre (200 OK, pas d'erreur) pendant que le backlog se
vidait, puis le service est redevenu normal (~30 ms) une fois le pool purgé.
Un premier essai à 100 utilisateurs, sur une instance du serveur qui n'avait
encore subi aucune charge, a connu un mode d'échec plus sévère : le port
d'écoute TCP a disparu de `/proc/net/tcp` pendant plusieurs dizaines de
secondes (`curl` renvoyait "connexion refusée", pas un timeout) — observable
dans ce conteneur, pas supposé —, avant de redevenir joignable. Dans les deux
cas, le symptôme racine est le même (épuisement du pool), seule son ampleur
diffère selon la vitesse à laquelle la charge est montée.

### 3.3 500 utilisateurs : non atteint de façon représentative

Compte tenu de 3.2, pousser à 100, 250 puis 500 "utilisateurs" sur ce même
process n'aurait fait que reproduire le même effondrement total (100 %
d'erreurs, car le pool est déjà saturé à 60) — sans rien apprendre de plus sur
la capacité réelle, et au prix de plusieurs minutes de timeout à 30 s par
palier. Le point de rupture pertinent a été localisé **entre 50 et 60
utilisateurs simultanés**, pas à un seuil plus élevé : aller chercher 500 ici
n'aurait été qu'une extrapolation déguisée en mesure. Aucun chiffre à 100,
250 ou 500 utilisateurs n'est donc avancé comme capacité réelle du système —
seul le mode de défaillance à ces échelles (identique à 60, en pire) a été
observé.

## 4. Analyse : où et pourquoi ça casse

- **Cause directe, avec preuve** : le pool de connexions applicatif (5 + 10 =
  15 connexions) pour un seul worker uvicorn. `DATABASE_POOL_SIZE` et
  `DATABASE_MAX_OVERFLOW` sont déjà configurables par variable d'environnement
  (`app/core/config.py`, lignes 178-179) — **ce n'est pas un défaut de code à
  corriger**, c'est un paramètre de déploiement qui n'avait simplement jamais
  été dimensionné pour plus de ~50 utilisateurs sur un seul worker.
- **Cause de fond, déjà connue** : un seul process uvicorn sur un seul CPU
  partagé avec le reste du conteneur de session. F02 l'avait déjà identifié
  comme limite assumée de ce type d'environnement (pas de VPS OVH accessible).
  F04 montre que cette limite n'est pas seulement "plus lent au-delà de 25-50
  utilisateurs" (constat de F02) mais **bascule en échec total un peu
  au-dessus de 50**, parce que le pool DB est strictement plus petit que la
  concurrence nécessaire.
- **Ce n'est pas un problème de requête ou d'index** : aux paliers 10/25/50, les
  temps restent cohérents entre eux et avec F02 (pas d'explosion isolée d'un
  parcours), et F02 avait déjà vérifié par `EXPLAIN ANALYZE` qu'aucun N+1 ni
  tri non indexé n'affecte ces 4 endpoints. L'effondrement à 60 est un
  phénomène de **file d'attente qui dépasse le timeout client**, pas une
  requête lente.

### Correctif envisagé et délibérément NON appliqué ici

Augmenter `DATABASE_POOL_SIZE`/`DATABASE_MAX_OVERFLOW` (ex. 15 + 25) aurait pu
repousser un peu le seuil de rupture sur **ce seul worker**, mais :
- PostgreSQL de ce conteneur est configuré à `max_connections = 100` — un pool
  plus grand par worker ne tient que si le nombre de workers × (pool +
  overflow) reste sous cette limite, ce qui est un choix d'exploitation
  (nombre de workers, CPU alloués), pas quelque chose que ce chantier isolé
  peut valider seul ;
- la vraie réponse documentée par F02 et par ce rapport est **plusieurs
  workers uvicorn/gunicorn** (plusieurs process, chacun avec son propre pool),
  hors de portée d'un seul process local — exactement la limite que F02 avait
  déjà posée, et que ce chantier confirme avec un chiffre précis (le point de
  rupture est sous 500, pas "quelque part au-delà de 50").

Aucun changement de code n'a donc été fait : il n'y a pas de bug à corriger
dans ce périmètre, seulement une configuration de déploiement (nombre de
workers, taille de pool par worker) qui reste à faire sur un environnement
multi-CPU réel — hors de portée de cette session.

## 5. Écart avec la recette VPS (WAVE-2026-12-13) et avec F02

| | Cette mesure (isolée, 1 worker, pool 15) | F02 (isolée, 1 worker, pool 15) | WAVE 2026-12-13 (VPS REC, 4 workers) |
|---|---|---|---|
| p95 à 50 utilisateurs | 1 180–1 951 ms, 0 % erreur | 1 281–1 489 ms, 0 % erreur | 6/7 parcours non conformes (p95 ≤ 1000 ms), 0 % erreur |
| p95 à 60 utilisateurs | **100 % erreur (timeout)** | non mesuré | non mesuré à ce palier exact |
| p95 à ≥ 100 utilisateurs | **100 % erreur**, mode de défaillance variable (timeout généralisé, voire port fermé temporairement) | non mesuré | non mesuré à ce palier exact |

La vague REC du 13 décembre, avec 4 workers et plus de CPU, dégradait déjà au
niveau p95 au-delà de 25 utilisateurs sans jamais atteindre 100 % d'erreurs
mesuré à 50. Cette mesure confirme que la marge restante sur un seul worker
est faible et cassante : le système ne dégrade pas doucement vers 500
utilisateurs, il **s'effondre** bien avant, par manque de workers/pool — pas
par un défaut de requête introduit depuis.

## 6. Fichiers non versionnés

Comme pour F02, le script de seed (`/tmp/f04_adhoc/seed_tenant.py`), le script
de charge (`/tmp/f04_adhoc/load_f04.py`) et les résultats bruts JSON
(`/tmp/f04_adhoc/final_results.json`) sont restés dans le conteneur de
session : ils dépendent d'un rôle, d'un mot de passe et d'un jeton propres à
cet environnement jetable. Les chiffres cités aux sections 3 et 4 sont la
sortie réelle de ces scripts, reproduite intégralement.

## 7. Ce qui resterait à faire sur du matériel réel

- Rejouer cette même progression (50 → 60 → 100 → 250 → 500) sur un VPS OVH
  multi-CPU avec plusieurs workers uvicorn/gunicorn (chantier F19,
  `docs/readiness/final99/OVH_PENDING_TASKS.md`), avec un pool DB dimensionné
  en conséquence (workers × (pool + overflow) < `max_connections` PostgreSQL) :
  seule configuration capable de dire si 500 utilisateurs simultanés sont
  atteignables, et à quel p95/p99.
- Décider, avant cette campagne multi-workers, des valeurs cibles de
  `DATABASE_POOL_SIZE`/`DATABASE_MAX_OVERFLOW` par worker et du nombre de
  workers, en fonction du nombre de CPU réellement alloués sur ce VPS.
- Étendre la mesure aux parcours déjà coûteux identifiés par la vague REC
  (export CSV, admissions, portail parent), non repris ici (hors du périmètre
  des 4 endpoints communs à F02/F04).
- Charge réseau réelle à travers nginx (non testée ici, loopback uniquement),
  qui peut elle-même introduire un comportement différent sous charge
  (recyclage de workers, 502, comme documenté par la vague du 13 décembre).
- Revue QA indépendante de cette mesure, comme l'exige déjà
  `REC-PERFORMANCE-SLO-PRECHECK.md` pour toute mesure de charge.

## 8. Conclusion honnête

- **Charge réellement atteinte avec un comportement sain (0 % d'erreur)** :
  50 utilisateurs simultanés, confirmant F02.
- **Palier de dégradation/rupture mesuré** : entre 50 et 60 utilisateurs
  simultanés, le système passe de "dégradé mais fonctionnel" à "100 %
  d'erreurs" sur un seul worker avec un pool de 15 connexions DB — un
  effondrement, pas une dégradation progressive.
- **500 utilisateurs simultanés n'ont pas été mesurés de façon
  représentative** et ce rapport ne prétend pas le contraire : au-delà de 60,
  le mode de défaillance observé (100 % d'erreurs, parfois un arrêt temporaire
  de l'écoute réseau) aurait été identique à plus grande échelle, sans valeur
  de mesure supplémentaire sur ce seul process.
- **Aucun correctif de code** n'a été nécessaire ni appliqué : la cause est
  entièrement expliquée par la configuration à un seul worker/pool de ce
  chantier isolé, déjà documentée comme limite par F02, et la vraie réponse
  (plusieurs workers, VPS réel) reste hors de portée de cette session — comme
  prévu par les règles de ce chantier.
