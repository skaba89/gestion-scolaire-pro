# P506/P507 — Performance PostgreSQL et exports asynchrones (analyse statique)

- **Date** : 2026-12-17. **SHA** : `d270e3ec` (worktree `/home/ubuntu/gsp-p500`, origin/main).
- **Environnement** : lecture de code et de documentation uniquement. Aucune charge, aucune base, aucun docker, aucun test exécuté.
  Toutes les latences citées sont des mesures **réelles antérieures** (recette, données fictives), reprises des fichiers indiqués.
- Les journaux bruts de la campagne du 15-12 (`load_journeys.py`, JSON de sortie) **ne sont pas versionnés** : seul le résumé de #804 l'est.
  L'outil versionné équivalent est `scripts/qualification/run_rec_business_load.py` (mêmes parcours, l.246-306).

## 1. Scénarios et points lents (sources)

| Parcours (rôle) | Requêtes | Pire p95 mesuré | Source |
|---|---|---|---|
| exports_dashboards (directeur) | `GET /payments/overview/`, `/payments/export/`, `/analytics/dashboard-kpis/` | 1,2 s @25 ; 2,1 s @50 (15-12) ; 3,4–4,5 s @50 (14-12) | `docs/readiness/final99/PHASE3_AUDIT.md:65-70,93-97` ; `WAVE-2026-12-14-RLS-EVIDENCE.md:40,45` |
| parent_access (parent) | `/parents/children/`, `/parents/dashboard/`, `/parents/grades/`, `/payments/invoices/` | seul parcours encore en échec @100 en config B (4,6 % d'erreurs) ; 1,5–2,3 s @50 | `PHASE3_AUDIT.md:98` ; `WAVE-…-14-RLS-EVIDENCE.md:43` |
| grades_attendance (enseignant) | `/grades/`, `/attendance/`, `/attendance/stats/` | 2,8–3,1 s @50 (13-12) ; **non représentatif le 14-12** (listes vides) | `WAVE-2026-12-13-REC-EVIDENCE.md:44` ; `…-14-RLS-EVIDENCE.md:52-54` |
| student_records (secrétaire) | `/students/?limit=50`, `/students/{id}/`, `/grades/?student_id=` | 1,25–2,1 s @50 | `…-14-RLS-EVIDENCE.md:42` |
| manual_billing (comptable) | `POST /payments/invoices/`, `POST /payments/register/`, `GET /payments/invoices/` | 1,2–2,0 s @50 | idem l.44 |

Causes déjà établies par profilage (recette, 15-12, `PHASE3_AUDIT.md:113-152`) :
- @100 : pool saturé (`QueuePool limit of size 5 overflow 10`, 1 873 fois) puis, pool élargi, **CPU de l'API** (pic 307 % pour 3 CPU) ;
- coût mono-requête faible (22 ms `/auth/me/`, 35–90 ms pages, 162 ms export CSV) : la lenteur est une **file d'attente CPU** ;
- surcoût fixe ≈ 20 ms CPU/requête : 7 `BaseHTTPMiddleware` (3,2–4,7 ms), routage sur 91 routeurs (0,6–3,9 ms), auth en base 2,8 ms.
Conséquence : le gain principal vient de la **réduction du CPU Python par requête** et du **retrait des exports du chemin interactif**, pas d'index seuls.

## 2. Constat par endpoint (code)

| # | Endpoint | Constat | Preuve | Statut |
|---|---|---|---|---|
| E1 | `GET /payments/export/` | Synchrone ; jusqu'à 5 000 lignes chargées, CSV entier construit en mémoire puis `StreamingResponse` d'un seul bloc (pas de vrai flux) ; `log_audit` + `commit` ; connexion tenue tout du long. 122 ms CPU/appel mesurés | `finance/payments.py:290-357` ; `PHASE3_AUDIT.md:137` | Lourd, borné |
| E2 | `GET /payments/invoices/export/` | Même schéma ; `ORDER BY i.due_date` sans index `(tenant_id, due_date)` | `finance/payments.py:782-862` | Lourd, borné |
| E3 | `GET /payments/overview/` | 2 agrégats plein-tenant ; `SCHEDULE_JOIN_SQL` agrège **tous** les échéanciers du tenant (`GROUP BY invoice_id`) à chaque appel ; 2 appels `parent_student_filter` + 2 `student_scope_and` (requêtes doublées pour parent/compte restreint) | `finance/payments.py:167-216` ; `services/debt_reminders.py:23-46` | Coût O(volume tenant), non mis en cache |
| E4 | `GET /analytics/dashboard-kpis/` | 5 requêtes séquentielles ; `AVG(score/max_score)` sur **toutes** les notes du tenant (toutes années) ; somme factures plein-tenant ; présence 30 j (index `ix_attendance_tenant_date` présent) | `core/analytics.py:704-776` | O(volume historique), non mis en cache |
| E5 | `GET /attendance/stats/` | Aucune période par défaut : `COUNT … FILTER` sur toutes les présences du tenant (60 360 lignes en REC) | `academic/attendance.py:292-364` | O(historique) |
| E6 | `GET /attendance/` | `ORDER BY a.date DESC, st.last_name, a.id` : clé secondaire sur table jointe, arrêt anticipé sur index non garanti (tri incrémental possible, **à vérifier par EXPLAIN**) ; `limit` sans `ge=1`, `offset` non borné ; `total = len(rows)` (faux total, pas de COUNT) | `academic/attendance.py:185-186,264-289` | P2 |
| E7 | `GET /grades/` | `query.count()` sur toutes les notes du tenant à chaque page ; tri servi par `ix_grades_tenant_created_at` (#739) | `crud/grade.py:77-78` ; `models/grade.py:12` | COUNT coûteux |
| E8 | `GET /students/` | `query.count()` + `ILIKE '%…%'` sur 4 colonnes (pas d'index trigramme ; recherche non utilisée par la charge) | `crud/student.py:62-85` | COUNT ; recherche non indexée |
| E9 | `GET /parents/children/` | **N+1** : `response_model=List[ParentStudent]` sérialise `student` et `parent`, relations paresseuses par défaut → 1 + 2N requêtes | `operational/parents.py:312-319` ; `schemas/parent.py:44-50` ; `models/parent_student.py:14-15` | N+1 confirmé (petit N) |
| E10 | `GET /parents/dashboard/` | 7 requêtes séquentielles ; `SELECT *` (factures avec JSON `items`, événements, notifications, passages) ; `student_check_ins` filtré par `student_id` + tri `checked_at` sans index adapté (seuls `tenant_id`, `session_id`) | `operational/parents.py:505-638` ; `alembic/versions/20260224_0915_…:103`, `20260926_0001_…:44` | Index manquant (volume kiosque) |
| E11 | `GET /parents/grades/` | 5 jointures ORM + `count()` en sous-requête ; borné à 100 | `operational/parents.py:1554-1605` | Acceptable |
| E12 | `GET /payments/invoices/` (comptable) | `ORDER BY i.created_at DESC LIMIT 50` + `COUNT` : aucun index `(tenant_id, created_at)` sur `invoices` (seuls `tenant_id`, `student_id`, `invoice_number`) → tri top-N de toutes les factures du tenant | `finance/payments.py:712-776` ; `alembic/versions/20260221_0921_…:110-112` | Index manquant |
| E13 | `GET /payments/payments/` + E1 | `ORDER BY p.payment_date DESC` ; index `(tenant_id,status)`, `(tenant_id,student_id)` mais pas `(tenant_id,payment_date)` | `finance/payments.py:219-287` ; `20260424_0001_…:109-116` | Index manquant |
| E14 | PDF unitaires (bulletin, certificat, relevé, reçu famille) | WeasyPrint **dans la requête** (`def` → pool de threads), connexion tenue pendant le rendu ; rendu CPU long qui concurrence les autres threads du processus (GIL) | `school_life.py:3257,3700` ; `parents.py:1755` ; `family_account.py:361` | Synchrone |
| E15 | `POST /auth/login/` | `async def` + `bcrypt` (`pwd_context.verify`) et SQL synchrones **dans la boucle d'événements** : chaque connexion fige tout le processus ≈ coût bcrypt (non mesuré ici) | `core/auth.py:305-307,385` ; `core/security.py:28-31` | Non couvert par la campagne (jetons pré-obtenus) |
| E16 | 103 endpoints `async def` avec `Session` synchrone | Toute requête SQL y bloque la boucle (tenants 28, auth 12, public_pages 12, platform 9…) ; non mesuré par les parcours | script de comptage sur `app/api/v1/endpoints/**` (résultat : 103) | Risque latent |

## 3. Configuration

| Élément | Valeur constatée | Preuve | Commentaire |
|---|---|---|---|
| Processus API | gunicorn + UvicornWorker, `WORKERS` défaut 2 ; **4 en prod/REC** (déclaré) ; `--timeout 120`, `--max-requests 1000` | `backend/start.sh:165-174` ; `PHASE3_AUDIT.md:58` | Valeur réelle de `.env.docker` non lue (règle) |
| Limites CPU | **aucune** clé `cpus` dans les compose ; mémoire API 1,5 Gio, PG 1 Gio, worker 512 Mo, Redis 256 Mo | `deploy/vps/docker-compose.vps.yml:19,32,50,59` | En prod l'API peut prendre tout l'hôte mutualisé |
| Pool principal | `pool_size=5`, `max_overflow=10`, `pool_pre_ping=True`, `pool_timeout` défaut 30 s, pas de `pool_recycle` | `core/database.py:31-33` ; `core/config.py:178-179` ; `.env.docker.example:59-60` | `.env.example:29-30` propose 20+40 : dangereux si recopié |
| Pool auth dédié | 2 + 2 | `core/database.py:80-84` ; `config.py:183-184` | DB-POOL-DEADLOCK-01 |
| Budget connexions | API 4 × (15 + 4) = 76 ; worker ARQ (même moteur importé) jusqu'à 19 ; sauvegarde/migrations ≥ 1 → **≈ 96 pour `max_connections=100`** (3 réservées superuser) | `deploy/vps/docker-compose.vps.yml:26` | Config « B » 10+10 testée le 15-12 ⇒ 4×24 + 19 = 115 > 97 : **ne pas l'appliquer en prod sans PgBouncer ou baisse ailleurs** |
| Pool de threads | 40 jetons AnyIO par processus (défaut, non surchargé — grep sans résultat) pour 15 connexions | — | Jusqu'à 25 threads/processus attendent 30 s une connexion → erreurs @100 |
| Emprunt de connexion | `get_db` appelle `_set_rls_context(..., begin=True)` → connexion empruntée **dès la résolution des dépendances**, tenue jusqu'à la fin (rendu PDF/CSV compris) ; le commentaire « begin=False (get_db) » ne correspond pas au code | `core/database.py:139-142,277-283` | Allonge la tenue de connexion |
| RLS par requête | 1 `set_config(...,true)` par transaction (listener `after_begin`) ; politique « une fois par requête » (InitPlan) pour 5 tables seulement (`attendance, grades, invoices, payments, students`) ; mesure 96 → 14 ms sur stats de présence | `database.py:113-126` ; `alembic/versions/20261213_0002_…:27-33` ; `WAVE-…-13:63` | **Prod encore au schéma `20261213_0001`** (relevé du 15-12, `phase4/01_AUDIT_INITIAL.md:22`) : gain non encore en prod |
| PostgreSQL | `shared_buffers=256MB`, `work_mem=4MB`, `effective_cache_size=1GB`, `log_min_duration_statement=500` | `docker-compose.vps.yml:20-27` | Pas de `pg_stat_statements` déclaré |
| Redis | 128 Mo, `noeviction`, AOF ; cache applicatif **non utilisé** (seul `RedisClient` async ; aucun appel métier) ; 3 lectures Redis par requête authentifiée (liste noire, session, version de jeton) | `docker-compose.vps.yml:37` ; `core/cache.py` ; `core/security.py:315-357` | Un cache dans ce Redis doit avoir TTL + taille bornée (sinon blocage ARQ/révocations) |
| Middleware quota | Sur POST de création : 2 sessions supplémentaires + `COUNT(*)` élèves, refait ensuite par `enforce_student_quota` | `middlewares/quota.py:126-235` | Mineur |

## 4. Exports (P507) — inventaire

| Export | Mode | Borne | Suivi/retry/idempotence/expiration | Permission / tenant |
|---|---|---|---|---|
| Bulletins groupés `POST /school-life/generate-report-cards/batch/` | **ARQ** (`generate_report_cards_batch_job`) ; repli **en ligne dans la boucle d'événements** si Redis absent | classe | Statut seulement (RUNNING/SUCCESS/FAILED), pas de progression ; pas de retry voulu (renvoie l'erreur) ; résultat = HTML base64 dans `jobs.result` **sans purge** (aucun `DELETE FROM jobs`) | `grades:write`, refus enseignant, `require_class_in_scope` ; lecture `GET /school-life/jobs/{id}/` filtrée tenant + créateur | 
| Imports élèves/parents/enseignants | ARQ + `_claim_job` (verrou, rejouable sans doublon) | — | Statut, idempotent | `students:write`, tenant |
| `/payments/export/`, `/payments/invoices/export/` | **Synchrone** | 5 000 lignes | Aucun ; audit `EXPORT_*` | `payments:read`, parent → ses enfants, périmètre cycle |
| `/analytics/ministry-export/csv/`, `/ministry/overview/export/` | Synchrone | agrégats | — | `analytics:read` / ministère |
| `/public-pages/.../submissions/export/` | Synchrone, `async def` + SQL bloquant | **aucune** (purge à 365 j) | — | staff, tenant |
| PDF bulletin/certificat/relevé/reçu famille | Synchrone (WeasyPrint) | 1 document | — | permissions et périmètre vérifiés |
| `/parents/invoices/pdf/`, reçus paiement | Données/HTML base64, rendu côté navigateur | 1 | — | parent → ses enfants |
| RGPD `POST /rgpd/export/` | Synchrone, limité 5/min | 1 utilisateur | historique | soi-même |

Constats worker : les tâches sont `async def` mais exécutent SQL et rendu **synchrones** dans la boucle ARQ (`workers/tasks.py:404-433`) : `max_jobs=10` est fictif, un lot de bulletins bloque e-mails/relances et le battement de cœur (`tasks.py:1495-1498`). `job_timeout=300` s pour tous.

## 5. Écarts classés

**P0** — aucun défaut d'isolation constaté ; aucun P0 de performance bloquant la démo à ≤ 25 utilisateurs (mesuré).

**P1**
1. Exports/tableaux de bord synchrones et non mis en cache (E1, E3, E4) : parcours le plus lent à tous les paliers ; 45 % du CPU du parcours pour le CSV (`WAVE-…-13:62`).
2. Agrégats O(historique) sans période par défaut (E4 moyenne des notes, E5 stats de présence) : la latence croîtra avec chaque année scolaire.
3. Budget de connexions à ≈ 96/100 en config actuelle ; la config « B » le dépasse (§3).
4. `POST /auth/login/` : bcrypt dans la boucle d'événements (E15) — pic du matin non mesuré.
5. Index manquants sur tris paginés : `invoices(tenant_id, created_at DESC)`, `payments(tenant_id, payment_date DESC)`, `student_check_ins(tenant_id, student_id, checked_at DESC)` (E10, E12, E13).
6. Migration RLS « une fois par requête » non encore en production (§3).

**P2** — N+1 `/parents/children/` (E9) ; COUNT à chaque page (E7, E8) ; `SELECT *` du tableau de bord parent ; `attendance` : `limit` sans minimum, faux `total` (E6) ; 103 `async def` + SQL synchrone (E16) ; jobs jamais purgés ; worker ARQ bloquant ; doublons de requêtes de périmètre (E3) ; `.env.example` 20+40 ; commentaire `begin=False` inexact.

## 6. Plan d'optimisation priorisé (aucune implémentation faite)

| Rang | Action | Gain attendu (hypothèse, à mesurer) | Risque | Fichiers | Changement important ? |
|---|---|---|---|---|---|
| 1 | Déployer en prod le schéma `20261214_0004` (inclut `20261213_0002`) avec la RC | stats présence 96→14 ms (mesuré en transaction annulée) | Faible (rétrocompatible, `backward_compatible=True`) | déploiement | Oui (déploiement + RLS) : décision propriétaire, déjà planifiée RC |
| 2 | Cache TTL court (30–60 s) des agrégats `dashboard-kpis` et `overview`, **uniquement comptes non restreints**, clé = (tenant, rôle-périmètre) ; en mémoire processus ou Redis avec TTL | supprime l'essentiel du coût exports_dashboards hors CSV ; ex. p95 @50 sous 1 s (à prouver) | Moyen : fraîcheur, fuite inter-tenant si clé mal faite → tests cross-tenant obligatoires | `core/analytics.py`, `finance/payments.py`, nouveau helper | Oui (2 fichiers + helper, finance) |
| 3 | Export CSV asynchrone au-delà d'un seuil (ex. > 1 000 lignes) : job ARQ, fichier dans le stockage objet (`core/storage.py`), lien signé expirant (24 h), statut + progression, `_job_id` = hash(tenant, filtres, jour) pour l'idempotence, audit conservé ; synchrone inchangé sous le seuil | retire 122 ms CPU/appel du chemin interactif ; protège p95 des autres parcours | Moyen : nouveau contrat d'API, purge, permissions du lien | `payments.py`, `workers/tasks.py`, `core/jobs.py`, front | Oui (nouvel endpoint, finance, > 3 fichiers) |
| 4 | Migration d'index `CREATE INDEX CONCURRENTLY IF NOT EXISTS` : `invoices(tenant_id, created_at DESC)`, `payments(tenant_id, payment_date DESC)`, `student_check_ins(tenant_id, student_id, checked_at DESC)`, éventuellement `attendance(tenant_id, date) INCLUDE (status)` | tri top-N → parcours d'index ; gain ms par requête, surtout à fort volume | Faible-moyen : écriture un peu plus chère ; `CONCURRENTLY` hors transaction Alembic (`autocommit_block`) | nouvelle révision `backend/alembic/versions/` | **Oui (migration)** — valider par `EXPLAIN (ANALYZE, BUFFERS)` en REC avant |
| 5 | Période par défaut (année scolaire courante) pour `attendance/stats` et moyenne de `dashboard-kpis` | coût borné dans le temps | Moyen : changement de sens des chiffres affichés | `attendance.py`, `analytics.py`, front | Oui (contrat API) — décision produit |
| 6 | Sortir le rendu PDF (WeasyPrint) et le repli « en ligne » du lot de bulletins du processus API ; dans le worker, exécuter le travail synchrone via `asyncio.to_thread`/processus ; purge des `jobs` > N jours | supprime les pics CPU/GIL dans l'API | Moyen | `school_life.py`, `parents.py`, `family_account.py`, `workers/tasks.py` | Oui (> 3 fichiers) |
| 7 | `login` : `verify_password` via `run_in_threadpool` (ou passage en `def`) | évite le gel du processus à chaque connexion | Faible techniquement mais **touche l'auth** | `core/auth.py` | Oui (auth) |
| 8 | `/parents/children/` : `selectinload(student, parent)` ; tableau de bord parent : colonnes explicites | −2N requêtes, payload réduit | Faible | `crud/parents.py`, `parents.py` | Non si ≤ 3 fichiers et contrat identique (vérifier les champs) |
| 9 | Dimensionnement : borner le pool de threads AnyIO à ≈ pool + overflow, `pool_timeout` 5–10 s (échec rapide 503 au lieu de 30 s), `cpus:` explicites pour api/postgres ; PgBouncer si l'on veut > 100 connexions | erreurs nettes au lieu d'attentes de 30 s ; protège les 5 autres produits | Moyen | `start.sh`/`main.py`, compose, `config.py` | Oui (infra/config) |
| 10 | Middlewares `BaseHTTPMiddleware` → ASGI pur (3,2–4,7 ms/req mesurés) | −15 à 20 % du surcoût fixe | Moyen-élevé (middlewares tenant/quota) | `app/middlewares/*` | Oui (middleware) |

Tests requis à chaque lot : unitaires ciblés, cross-tenant (cache, export, lien de téléchargement), rôle non autorisé (403), parent → enfant d'une autre famille, suite PostgreSQL en CI (RLS réelle), `alembic heads` = 1 pour l'index.

## 7. Protocole de mesure avant/après (identique)

1. **Environnement** : REC isolée (`gsp-rec-*`), jamais la prod ; même SHA d'image de référence, puis image candidate ; schéma identique sauf la migration évaluée ; noter SHA, digests, révision Alembic.
2. **Données** : restauration du même instantané avant chaque passage (graine #740 : 1 006 élèves, 20 120 notes, 60 360 présences) + compte enseignant **avec classes** (cause des mesures invalides du 14-12) + passages kiosque non vides ; `VACUUM ANALYZE` puis échauffement hors métriques.
3. **Outil** : `scripts/qualification/run_rec_business_load.py`, mêmes parcours et temps de réflexion, `--users 10 25 50 100`, durée fixe (≥ 60 s/parcours, ≥ 100 requêtes), ordre ABBA (avant, après, après, avant) comme le 14-12 ; 3 passages minimum, médiane et dispersion publiées.
4. **Budget VPS mutualisé** : API ≤ 3 CPU, PostgreSQL ≤ 2 CPU (`cpus` de la REC), priorité `nice` basse ; arrêt auto : erreurs > 1 %, p95 > 5 s, mémoire disponible < 1 Gio, CPU étranger > 40 % (mesure invalidée par l'outil), sonde de la prod lente 3 fois ; palier 100 uniquement en créneau calme et avec accord.
5. **Relevés** : p50/p95/p99, 4xx/5xx/429 par étape ; CPU cgroup API/PG ; `QueuePool` dans les journaux ; `pg_stat_activity` (attente de verrou, connexions) ; `pg_stat_statements` si activé en REC (décision) ; `EXPLAIN (ANALYZE, BUFFERS)` des 8 requêtes E3–E13 avant/après.
6. **Intégrité** après chaque passage : 0 fuite A/B, soldes et références identiques (`check_rec_campaign_consistency.py`).
7. **Critère** : un gain n'est retenu que s'il dépasse la dispersion observée (ex. 1 435–1 586 ms sur 5 passages, `WAVE-…-13:52`).

## 8. Décisions humaines requises

1. Ordre des lots 2 → 4 et validation des plans (tous « changement important »).
2. Seuil de bascule export synchrone/asynchrone, durée de rétention des fichiers d'export et des `jobs`.
3. Période par défaut des indicateurs (sens métier des chiffres).
4. Budget CPU/mémoire de la REC et créneau pour le palier 100 ; activation de `pg_stat_statements` en REC.
5. Dimensionnement prod (PgBouncer, `cpus`, serveur dédié) : dépense = décision du propriétaire.

## 9. Limites

- Analyse statique : aucun `EXPLAIN`, aucun profil nouveau ; les gains sont des **hypothèses** à mesurer.
- Valeurs réelles de `.env.docker` (WORKERS, pools) non lues ; « 4 processus, 5+10 » repris de `PHASE3_AUDIT.md:58`.
- Révision de schéma de la prod reprise du relevé du 15-12, non revérifiée.
- Journaux bruts de la campagne du 15-12 non versionnés : le détail par étape (ex. part de `/payments/export/` dans le parcours) n'est pas disponible.
- Charge des endpoints `async def` (E15, E16) et des PDF : jamais mesurée.
