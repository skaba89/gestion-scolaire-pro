# Statut actuel — source de vérité datée

**Dernière mise à jour : 2026-12-14 — production et REC en `42cd75e9` (#755), version lue sur l'API en service.
Performance sur données réalistes : objectif non atteint dès 25 utilisateurs
(`docs/readiness/2026-12-26/WAVE-2026-12-13-REC-EVIDENCE.md`, `WAVE-2026-12-14-RLS-EVIDENCE.md`).
(Mentions antérieures : « 2026-12-13, production en `e0e134b9` » ; « 2026-12-07, production en `97606892` » ; « 2026-12-03,
production en `bde342e2` » ; « 2026-12-02, production en `874e0575` » ; « 2026-11-23, production
en `61b9740` » ; « 2026-11-11, production en
`81eaf4a` ».) Le
tableau « vérifié comme implémenté » a été relu contre le code le 2026-09-14
(`73623a5`) ; seules ses lignes WhatsApp et RLS ont été revérifiées le 2026-10-06.**

Ce document existe parce que plusieurs documents stratégiques du dépôt
(`docs/PROJECT_ANALYSIS.md`, `docs/COMPETITIVE_ANALYSIS_2025.md`) ont pris
un retard important sur le code — voir les bandeaux d'avertissement ajoutés
en tête de ces fichiers. Il ne duplique pas le contenu détaillé des autres
docs : il pointe vers la source qui fait autorité pour chaque sujet, avec
une date de dernière vérification.

**Règle d'entretien** : toute PR qui livre une fonctionnalité listée
« non implémentée » dans un document stratégique existant doit soit
mettre à jour ce fichier, soit ajouter un bandeau d'avertissement au
document concerné (voir le format utilisé dans `PROJECT_ANALYSIS.md` et
`COMPETITIVE_ANALYSIS_2025.md`).

## Ce qui est vérifié comme implémenté (lecture directe du code, 2026-09-14)

| Domaine | État | Preuve dans le code |
|---|---|---|
| Paiement mobile money (Wave, Orange Money, MTN, CinetPay) | 🟡 Code présent et déployé ; **aucune transaction réelle qualifiée**, pas de remboursement (corrigé le 2026-12-18, FINAL99 phase 6 R7 — l'ancienne mention « En production » était inexacte) | `backend/app/services/payment_gateways.py`, `backend/app/api/v1/endpoints/finance/payments.py` |
| SMS (Android SMS Gateway, Africa's Talking) | 🟡 Code présent et déployé ; **aucun envoi réel qualifié** (corrigé le 2026-12-18, FINAL99 phase 6 — l'ancienne mention « En production » était inexacte) | `backend/app/services/notifications.py` |
| Génération de relevés de notes / transcripts | ✅ En production | `backend/app/api/v1/endpoints/academic/transcripts.py` |
| Jobs asynchrones WhatsApp (absence, note, bulletin) | 🟡 Code présent, **worker de production démarré** (2026-10-04, en `schoolflow_worker` depuis le 2026-10-05) ; envoi WhatsApp réel non vérifié en production | `backend/app/workers/tasks.py`, voir le journal 2026-10-06 ci-dessous |
| MFA (TOTP + codes de secours) | ✅ En production | `backend/tests/test_mfa_enforcement.py` |
| Row-Level Security PostgreSQL | ✅ Effective en production (rôles runtime NOBYPASSRLS, 117/117 tables à `tenant_id` en `ENABLE` + `FORCE`, audit lecture seule 2026-10-06) | Journal 2026-10-05 et 2026-10-06 ci-dessous |

## Ce qui reste non vérifié ou non résolu

Ne pas dupliquer ici — se référer directement à ces documents, qui restent
à jour et déjà écrits dans cet esprit :

- **Sécurité** (RLS/superutilisateur en prod, throttling par tenant) :
  `docs/SECURITY_MODEL.md`, section « Risques connus »
- **Scalabilité nationale** (charge testée, monitoring par tenant) :
  `docs/NATIONAL_SCALE_READINESS.md`
- **P0/P1/P2 de mise en production** : `docs/reports/FINAL_PRODUCTION_READINESS_AUDIT.md`
- **Cohérence permissions backend/frontend** : tous les modules listés ici
  auparavant comme "non encore audités" l'ont en fait déjà été (RH,
  messages, bulletins, parents, enseignants, élèves, finance, paiements,
  factures, journaux d'audit, imports/exports) — voir
  `docs/PERMISSIONS_MATRIX.md`, dont la section "Audit institutionnel
  2026-09" couvre chacun avec preuve de code. Cette ligne était elle-même
  périmée par rapport au reste du document qu'elle citait.

- **2026-10-04 — `require_plan` fail-closed** (`backend/app/core/security.py`) :
  tenant introuvable → 403 (`error: TENANT_NOT_FOUND` côté client) ; erreur
  base de données → 503 ; les autres exceptions se propagent (plus d'accès
  accordé par défaut). Tests de régression ajoutés. Points hors périmètre,
  à traiter en tickets séparés : essai sans `trial_ends_at` illimité ;
  `ai.py` sans `require_permission` ; `tenant.is_active` non contrôlé par
  `require_plan` ; `except Exception: pass` dans `security.py` (≈ l. 438-439) ;
  pas de gestion UI du 402 ; `http_exception_handler` (`core/exceptions.py`)
  ignore `exc.headers` (le `Retry-After` des 503 fail-closed de
  `require_plan` / `require_permission` n'atteint pas le client) et ne
  propage que la clé `error_code` d'un detail dict (`PLAN_REQUIRED` et les
  champs `required_plan` / `current_plan` / `upgrade_url` du 402 sont perdus).

- **2026-10-04 — production (App Service + Neon)** : base migrée de
  `20260921_0002` à `20260930_0001` (répétée sur branche Neon, sauvegarde
  `backup-pre-rls-remediation-20261004`) — l'API, en panne depuis au moins le
  2026-10-03 (image `:latest` exigeant ce schéma), a redémarré. Le **worker
  n'a jamais démarré** (journaux depuis le 2026-09-18) : `config.py` refusait
  de s'importer sans `BOOTSTRAP_SECRET`, que le worker n'a pas — corrigé par
  la PR de remédiation runtime (contrôle déplacé dans `app/main.py`, API
  seule). Restent **non résolus** : runtime en `neondb_owner` (BYPASSRLS,
  propriétaire des tables) via le pooler, images App Service en `:latest`
  (code `f464a42`, sans #264–#268), frontend en échec de démarrage, et un
  worker ARQ sur App Service sans port HTTP (sonde de démarrage à vérifier).
  *(Tous résolus depuis : images par digest et worker démarré le 2026-10-04,
  frontend et rôles runtime le 2026-10-05 — voir les entrées ci-dessous.)*

- **2026-10-04 — contexte tenant compatible pooler** (`app/core/database.py`) :
  le contexte RLS était posé une fois par session (`set_config(..., false)`) ;
  derrière un pooler en mode transaction (Neon `-pooler`) il fuyait d'un client
  à l'autre (reproduit sur branche Neon). Il est désormais mémorisé dans
  `Session.info` et reposé en `set_config(..., true)` au début de chaque
  transaction (hook `after_begin`). Tests : `tests/test_rls_tenant_context_pooling.py`.
  DDL runtime retiré (`user_presence`, bootstrap). Procédure du rôle runtime :
  `docs/runbooks/neon-runtime-role.md`.

- **2026-10-04 — durcissement avant bascule runtime** : `/auth/login-diagnostics/`
  (secret par en-tête `X-Bootstrap-Secret` en temps constant, plus aucune
  URL/exception/identifiant dans la réponse) ; `/metrics/` et `/health/deep`
  n'acceptent plus le secret en query string (`Authorization: Bearer` seul —
  adapter tout moniteur qui utilisait `?secret=`) ; jeton WhatsApp comparé en
  temps constant ; présence : anti-IDOR (un admin n'agit que sur son tenant) ;
  contexte RLS toujours posé (`''` par défaut) à chaque transaction ;
  webhooks sortants sous `worker_db_session` ; sonde HTTP optionnelle du worker
  (`WORKER_HEALTH_PORT`, App Service) ; workflow `deploy-appservice.yml`
  (manuel, par digest) ; plan de protection de `main`
  (`docs/runbooks/github-main-protection.md`, non appliqué).

- **2026-10-05 — image frontend App Service** : le frontend de production
  (`academy-guineenne-frontend`) ne démarrait plus — `:latest` venait du
  `Dockerfile` racine (docker-compose), dont nginx proxifie vers le nom d'hôte
  `api:8000`, introuvable sur App Service (nginx s'arrête au démarrage, code 1),
  et écoute sur 80 au lieu de 10000. Nouvelle image dédiée `Dockerfile.appservice`
  (`schoolflow-frontend-appservice`) : statique sans proxy, `0.0.0.0:${PORT}`,
  non-root, URL de l'API fournie au démarrage (`SCHOOLFLOW_API_URL` ou
  `VITE_API_URL`, échec explicite si absente), `/healthz` avec la révision.
  Construite, poussée et testée par digest dans `build-images.yml`
  (`frontend_appservice` du manifeste), vérifiée en PR
  (`frontend-appservice-image.yml`), déployée par `deploy-appservice.yml`.
  En production depuis le 2026-10-05 05:49 UTC (`release-6820abbe…`).

- **2026-10-05 — RLS réellement appliquée en production** : l'API tourne en
  `schoolflow_api` et le worker en `schoolflow_worker` (NOSUPERUSER,
  NOBYPASSRLS, pooler Neon) au lieu de `neondb_owner` (BYPASSRLS). Répété sur
  branche Neon jetable (isolation cross-tenant, pooler), rôles créés puis
  bascules API et worker validées sans rollback. Restent : retrait des
  `POSTGRES_*` de l'API, rotation du mot de passe `neondb_owner`,
  `REVOKE TEMPORARY … FROM PUBLIC`, audit des 15 tables à contournement
  plateforme. Détails : `docs/runbooks/neon-runtime-role.md`.

- **2026-10-06 — audit lecture seule de la production (après la bascule runtime)** :
  API en `schoolflow_api`, worker en `schoolflow_worker` (NOSUPERUSER,
  NOBYPASSRLS, pooler Neon), `neondb_owner` absent des réglages App Service et
  plus aucune variable `POSTGRES_*` côté API ; 117/117 tables à `tenant_id` en
  `ENABLE` + `FORCE ROW LEVEL SECURITY` ; test négatif sous contexte tenant
  étranger : 0 ligne visible ; images épinglées par digest (release `70e2827`).
  Jobs : `purge_old_public_form_submissions` (03:30) et `check_inactive_tenants`
  (04:00) en succès ; **à 03:00 UTC, le worker s'arrêtait chaque nuit** (05/10
  et 06/10) : après `purge_expired_idempotency_keys` (travail en base effectué),
  l'écriture du résultat dans Redis dépassait le délai de connexion par défaut
  d'Arq (1 s, résolution DNS) et l'exception tuait le processus — redémarrage
  ~3 min, job marqué en échec, sans double exécution. Corrigé par #273 (délai
  10 s + relances exponentielles, **worker uniquement** — l'API garde l'échec
  rapide de `enqueue_job`) ; à confirmer sur le run de 03:00 UTC suivant son
  déploiement. Le même jour : ruleset GitHub `protect-main` actif (PR
  obligatoire, 5 checks CI requis en mode strict, historique linéaire,
  suppression et force-push interdits ; 0 approbation — mainteneur unique) et
  suppression des 4 secrets GitHub orphelins du Deployment Center Azure
  (aucun workflow ne les utilisait ; authentification « basic » SCM/FTP déjà
  désactivée sur les trois App Services). Restent, par décision : rotation du
  mot de passe `neondb_owner`, `REVOKE TEMPORARY … FROM PUBLIC` et l'audit des
  15 tables à contournement plateforme.

- **2026-10-07 — nuit de jobs vérifiée (#273 confirmé)** : les trois crons
  (03:00 `purge_expired_idempotency_keys`, 03:30, 04:00 `check_inactive_tenants`)
  en succès, `j_failed=0`, **aucun redémarrage du worker** — le crash nocturne
  Redis est corrigé en production. Aucune erreur permission / RLS / contexte
  tenant / PostgreSQL / Redis entre 02:45 et 05:20 UTC.

- **2026-10-07 — `REVOKE TEMPORARY ON DATABASE neondb FROM PUBLIC`** appliqué
  (vérifié avant COMMIT : `schoolflow_api` / `schoolflow_worker` sans
  TEMPORARY, `neondb_owner` le conserve) ; API et worker sains ensuite.
  Rollback : `GRANT TEMPORARY ON DATABASE neondb TO PUBLIC`.

- **2026-10-07 — régression RLS des routes exemptées du middleware (corrigée)** :
  depuis la bascule runtime du 05/10, les routes que `TenantMiddleware`
  exempte de son contexte JWT tournaient **sans contexte tenant** ; les
  politiques strictes masquaient alors toutes les lignes (constaté en
  production : `/tenants/slug/uls/levels/` renvoyait `[]` pour un tenant à
  5 niveaux). Touchés : pages et statistiques publiques, portail public
  d'admission, scan kiosque, webhooks CinetPay/PayTech (paiement jamais
  trouvé), onboarding, création de tenant, `register-school` (500 RLS),
  statistiques super-admin. Échec fermé (aucune fuite). Corrigé par #277
  (`enter_tenant_context_or_404()` après résolution authentique du tenant ;
  aucune politique modifiée), déployé (release `1498e22`) et vérifié en
  production (5 niveaux, année courante 200). Couvert par
  `tests/test_public_routes_rls_restricted_role.py` (rôle NOBYPASSRLS réel).
  **Même classe, routes SUPER_ADMIN plateforme** (rapprochement des
  abonnements Mobile Money, métriques SaaS, santé d'un tenant — 500,
  impersonation, vérification de domaine) : corrigées par #278,
  couvertes par `tests/test_platform_routes_rls_restricted_role.py`.
  `ministry.py` n'est pas concerné (n'agrège que `tenants`, sans RLS).

- **2026-10-07 — audit des politiques RLS de production** : 117 tables à
  `tenant_id` — 102 strictes, 12 à contournement plateforme sans contexte
  (`NULLIF(...) IS NULL`, migration `20260929_0001`), 3 exposant aussi leurs
  lignes `tenant_id IS NULL` (`jobs`, `notification_preferences`,
  `payment_webhook_events`), et 13 politiques permissives dormantes
  `superadmin_bypass_*` (rien ne pose `app.is_superadmin` — à supprimer).
  Le contexte tenant vient du JWT signé (`X-Tenant-ID` réservé au
  SUPER_ADMIN). Reste : rotation du mot de passe `neondb_owner` (console Neon,
  par l'administrateur) ; suivi P1 — les webhooks de paiement retrouvent la
  référence en parcourant les tenants (coût linéaire par appel non
  authentifié : à remplacer par une recherche à coût constant avant la
  montée en charge).

- **2026-10-07 — webhooks à coût constant et politiques dormantes supprimées**
  (#280, release `6929008`, schéma `20261007_0002`) : fonction
  SECURITY DEFINER `resolve_payment_tenant(text)` (une requête au lieu d'un
  parcours des tenants) et suppression des 13 politiques
  `superadmin_bypass_*`. Readiness 503 ~10 min entre migration et
  déploiement (contrôle de schéma strict) → runbook corrigé (#281), puis P2.

- **2026-10-08 — P2 : plus de fenêtre 503 pendant les migrations** (#282,
  release `cdee25b`, schéma `20261008_0001`, point de restauration Neon
  `2026-10-08T07:07:11Z`). Chaque migration déclare `backward_compatible` ;
  le hook Alembic l'enregistre dans `schema_migration_compat` ; une base en
  avance uniquement via des migrations compatibles est servie
  (`schema: ahead_compatible`, readiness 200), tout le reste bloque
  (`app/core/schema_compat.py`, coupe-circuit `SCHEMA_COMPAT_MODE=strict`).
  Dernière fenêtre 503 : 07:07 → 07:21 UTC (migration appliquée sous l'ancien
  contrôle strict). Vérifié après déploiement : readiness 200, `up_to_date`,
  RLS active, rôles runtime inchangés. Restent : rotation du mot de passe
  `neondb_owner` (hygiène — il a figuré dans les réglages runtime jusqu'au
  2026-10-05 ; non bloquant), ACR sans compte admin (OIDC + identité
  managée), droits d'écriture des rôles runtime sur `schema_migration_compat`
  (privilèges par défaut — à restreindre à SELECT).

- **2026-10-08 — `schema_migration_compat` en lecture seule pour le runtime**
  (#285, schéma `20261008_0002`, point de restauration `2026-10-08T11:41:23Z`,
  release `3aa8421`). Seul le propriétaire écrit la table ; `schoolflow_api` /
  `schoolflow_worker` n'ont plus que SELECT. **Première preuve de P2** : après
  la migration, l'API `cdee25b` encore en place est restée à 200
  (`ahead_compatible`) jusqu'au déploiement — aucune fenêtre 503.

- **2026-10-08 — registre d'images sans mot de passe (ACR, étapes A et B)**.
  A (#284) : `build-images.yml` pousse par OIDC avec l'identité dédiée
  `github-gestion-scolaire-pro-acr-build` (identifiant fédéré limité à
  `refs/heads/main`, AcrPush + Reader sur le registre seulement) — prouvé par
  les builds `b10beee` et `3aa8421`. B : api, worker et frontend tirent leurs
  images par **identité managée système** (AcrPull sur le registre,
  `acrUseManagedIdentityCreds=true`) ; `DOCKER_REGISTRY_SERVER_USERNAME/PASSWORD`
  supprimés des trois App Services ; preuve de pull d'un nouveau digest au
  déploiement de `934f230` (api + worker). Reste C : régénérer puis désactiver
  le compte admin du registre et supprimer les secrets `ACR_USERNAME` /
  `ACR_PASSWORD` (après observation).

- **2026-10-08 — garde-fous Claude Code** (#286) : détection des lectures de
  secrets par segment de commande (fin des faux positifs `.env`, globs et
  substitutions désormais bloqués), validation limitée à sa session et 12 h,
  journal local des transitions, 42 tests `node --test`.

- **2026-10-08 — recherches pré-authentification à coût constant** (#287,
  schéma `20261009_0001`, point de restauration `2026-10-08T16:22:04Z`,
  release `934f230`). Login, inscription, réinitialisation, MFA et création de
  tenant résolvent l'établissement propriétaire par trois fonctions SECURITY
  DEFINER (`resolve_user_tenants_by_login|by_email_ci|by_id`, tenant ids
  uniquement) puis lisent l'utilisateur sous la RLS stricte : nombre de
  requêtes constant au lieu de 2N+1 (N = établissements). `saas-metrics` en
  un parcours, demandes d'abonnement sans chargement par ligne, parcours lents
  (> 500 ms) journalisés. Migration sans 503 (`ahead_compatible`). Restent :
  test de connexion réel en production (par l'administrateur), unicité de
  l'email sensible à la casse (`ix_users_email`) alors que l'inscription
  vérifie `lower(email)` — à traiter séparément ; rotation `neondb_owner`.

- **2026-10-08 — email unique sans tenir compte de la casse, sur toute la
  plateforme** (#289, schéma `20261010_0001`, point de restauration
  `2026-10-08T17:31:07Z`, release `6524c27`). Index UNIQUE
  `uq_users_email_lower` (pré-contrôle : aucun doublon en production),
  emails stockés en minuscules (`User._normalize_email`), connexion par email
  insensible à la casse (nom d'utilisateur exact). Les contrôles de doublon
  faits dans une requête d'établissement ne voyaient que ce tenant (RLS
  stricte) : création/liaison de compte, parent, imports CSV et ajout d'admin
  SUPER_ADMIN passent par `find_user_by_email_in_any_tenant()` → 409/400
  explicites, ligne d'import en erreur au lieu d'un import entier en échec
  ou d'une 500. `POST /tenants/{id}/create-admin/` écrit désormais sous le
  contexte RLS du tenant cible. Migration sans 503 (`ahead_compatible`).
  Restent : test de connexion réel en production (par l'administrateur, y
  compris email en majuscules), ACR étape C, rotation `neondb_owner`.

- **2026-10-08 — registre d'images : compte admin désactivé (ACR, étape C)**.
  Vérifié avant (noms seulement) : aucune référence dans le dépôt, les 3 App
  Services en identité managée sans identifiant de registre, aucune
  Container App. Mots de passe admin régénérés (anciennes valeurs, qui
  avaient figuré dans les réglages App Service, invalidées), compte admin
  désactivé, secrets GitHub `ACR_USERNAME` / `ACR_PASSWORD` supprimés. API,
  worker et frontend sains ensuite. Plus aucun mot de passe de registre :
  push CI par OIDC (AcrPush + Reader), pull par identités managées
  (AcrPull). Secours : `az acr update --admin-enabled true`.

- **2026-10-08 — écran plateforme d'un établissement (#292, release
  `08e04f3`)** : signalé par l'administrateur — impossible de supprimer une
  université, de réinitialiser le mot de passe de son admin, admin absent de
  la liste. Même famille que #277/#278 : l'écran n'envoie pas d'`X-Tenant-ID`,
  les 5 routes (liste/réinitialisation admin, suppression, activation,
  modification par SUPER_ADMIN) tournaient sans contexte tenant sous le rôle
  NOBYPASSRLS (liste vide, 404, 500 par audit refusé). Corrigé par
  `enter_tenant_context_or_404` ; tests de régression sous rôle restreint.

- **2026-10-09 — pages adaptées à l'écran (#293, frontend `ed67ada`)** :
  barre latérale collante pleine hauteur (le menu admin faisait défiler les
  pages vides sur ~2,5 écrans), repliable en rail de 72 px sur tous les
  portails, conteneur plus dense, un seul bouton d'assistant, tableau de bord
  enseignant sans doublons. Mesuré avant/après (Playwright, 3 tailles
  d'écran). Constat ouvert : `npm run type-check` ne vérifie aucun fichier
  (`tsconfig.json` à `"files": []`) — 546 erreurs strictes préexistantes.

- **2026-10-09 — audit isolé et trace plateforme (#294, schéma
  `20261011_0001`, point de restauration `2026-10-09T05:15:17Z`)** :
  `log_audit` insère l'audit dans un SAVEPOINT (un audit refusé est signalé —
  ERROR + Sentry — sans annuler l'opération ; les erreurs de l'appelant
  remontent toujours). Table `platform_audit_logs` (sans tenant, ajout seul
  pour les rôles runtime) : suppression / activation / création
  d'établissement — la trace d'une suppression survit au tenant. Migration
  sans 503.

- **2026-10-09 — INCIDENT worker : quota Redis épuisé (05:17 → 08:20 UTC)**.
  Le worker ne démarrait plus (`max requests limit exceeded. Limit: 500000`,
  lu dans le journal du conteneur — journalisation des conteneurs du worker
  activée et conservée). Cause : ARQ interrogeait la file toutes les 0,5 s
  (~350 000 requêtes/jour à vide) sur l'offre Upstash plafonnée ; l'ancienne
  image échouait de même (cause d'environnement, pas de code). API et
  frontend restés en service ; tâches de fond arrêtées ~3 h, file vide (rien
  perdu). Le passage d'Upstash au paiement à l'usage n'a pas levé le plafond
  appliqué. Résolution : **Azure Managed Redis** `academy-guineenne-redis`
  (Balanced B0, France Central, sans HA, `EnterpriseCluster`, TLS port 10000,
  ~13 $/mois, sans plafond de requêtes — « Azure Cache for Redis » n'accepte
  plus de créations) ; `REDIS_URL` remplacée sur l'API et le worker (clé non
  encodée dans l'URL : ARQ ne décode pas les `%XX`). Prévention (#295,
  release `77cbae2`) : `WORKER_POLL_DELAY_SECONDS` (5 s par défaut, 1–60,
  réglage App Service sans redéploiement ; 30 s si une offre plafonnée
  devait revenir), battement de cœur 60 s — −90 % de requêtes à vide.
  Restent : supprimer la base Upstash `regular-duckling-284924` (console
  Upstash), test de connexion réel en production.

- **2026-10-11 — imports CSV robustes face aux données invalides** (#301,
  #302). Un e-mail ou une valeur trop longue acceptés par l'import, mais
  refusés par le schéma de lecture, faisaient répondre `GET /students/` en
  500 pour tout l'établissement ; une ligne trop longue faisait perdre tout
  un fichier enseignants/parents ; le 500 et le statut du job recopiaient
  la requête SQL. Désormais : validation par ligne (`StudentCreate`,
  longueurs des colonnes `users`, e-mail selon `EmailStr`), point de
  sauvegarde par ligne, message d'erreur générique. #301 déployé (api +
  worker) ; #302 fusionné. Restent : `str(exc)` dans le statut des autres
  jobs du worker, paramètres SQL (PII) dans les journaux d'échec d'import.
- **2026-10-11 — pages d'administration sans backend retirées des routes** :
  `early-warnings`, `success-plans`, `electronic-signatures`,
  `sponsorships` appelaient des routes API inexistantes et n'étaient
  liées à aucun menu. Les fichiers restent dans `src/pages/admin/`
  (`EarlyWarnings`, `SuccessPlans`, `ElectronicSignatures`,
  `Sponsorships`) ; les réactiver dans `src/routes/AdminRoutes.tsx` une
  fois leur backend livré.

- **2026-10-12 — parcours E2E sur vraie stack** (#304, #305, #306 ; voir
  `docs/E2E_JOURNEYS.md`). Job CI `e2e-journeys` (RLS réelle, rôle
  NOBYPASSRLS ; pas encore contrôle obligatoire). Bugs trouvés et corrigés :
  case d'inscription et lignes empilées (page Inscriptions) ; enseignant
  bloqué sur ses propres classes et évaluations (périmètre
  `teacher_assignments`, voir `PERMISSIONS_MATRIX.md`) ; évaluations
  jamais listées (`class_id` absent) ; onglet Frais toujours vide ;
  Mobile Money reçu impossible à saisir (« Mobile Money (reçu) » distinct
  de « Payer en ligne »).
- **2026-10-12 — constats mineurs des parcours** : numéro de facture avec
  l'année en double ; méthode de paiement et genre affichés bruts (le genre
  était même FAUX dans la fiche classe : « Fille » pour tous les garçons) ;
  date de paiement saisie ignorée (désormais transmise, jamais dans le
  futur) ; frais homonymes (409) ; facture sans échéance en 500 (échéance =
  date d'émission) ; bouton de note sans libellé accessible. Reste : renvoi
  d'un admin vers son propre établissement quand il ouvre l'URL d'un autre
  (aucune donnée exposée, API 403/404).
- **2026-10-13 — dette TypeScript, lot 1 (vrais bugs)** : sur 230 erreurs
  `tsc`, celles qui cachaient un bug visible sont corrigées (230 → 214,
  `ts-baseline.json` abaissé). Régénérer les codes de secours MFA invalidait
  les anciens sans jamais afficher les nouveaux (« Afficher les codes »
  plantait) ; l'import CSV d'élèves côté navigateur s'arrêtait à la première
  ligne refusée sans enregistrer la séquence de matricules ; le nombre
  d'étudiants de la page de connexion et la carte « En cours » des alumni
  lisaient un champ inexistant ; une redirection sans rôle n'utilisait pas
  `replace`. Restent surtout des paramètres non typés (TS7006) et du code
  mort (`features/*/…List`, 4 pages masquées en #303).
  Lot 2 : cartes, listes et formulaire de `features/{grades,students,attendance}`
  supprimés (aucun écran ne les affichait ; hooks, services et types gardés) :
  214 → 192. Les 4 pages masquées sont conservées en attendant leur backend.
- **2026-10-13 — SÉCURITÉ : périmètre PARENT sur les listes financières.**
  Un parent connecté pouvait lister les factures (alias `/invoices/`), les
  paiements, l'export CSV et les échéanciers de toutes les familles de son
  établissement (pas d'un autre établissement). Corrigé et testé (voir
  `docs/PERMISSIONS_MATRIX.md`) ; la page Factures du parent utilise
  désormais `/payments/invoices/` (le choix « Tous » plusieurs enfants ne
  fonctionnait pas). Exploitation éventuelle non vérifiée (journaux de
  production non consultés).
- **2026-10-24 — MFA de bout en bout (constaté sur un déploiement VPS sous
  rôle restreint)** : la page de connexion d'un établissement
  (`/:slug/auth`) ignorait `mfa_required` (« Aucun établissement associé »,
  aucun écran de code) ; avec `ENFORCE_MFA=true` un admin sans MFA était
  bloqué à vie (403 sans session) ; un SUPER_ADMIN ne pouvait pas activer sa
  MFA (pas de page profil, activation TOTP « réussie » sans rien écrire sous
  le contexte d'un tenant consulté, OTP email en 500 et codes de secours
  inutilisables à cause des politiques RLS). Corrigé : étape MFA partagée
  (`components/auth/MfaLoginStep.tsx`) sur `/auth` et `/:slug/auth`,
  enrôlement forcé à la connexion (`/mfa/setup/*`), contexte RLS du compte
  dans `mfa.py`, migration `20261024_0001`, page `/super-admin/profile`.
  L'étape de connexion accepte aussi les codes de secours `XXXX-XXXX` (le
  champ ne gardait que 6 chiffres). Code par email : voir l'entrée suivante.
- **2026-10-24 — code de vérification par email réellement envoyé.**
  `POST /mfa/otp/request/` répondait « succès » sans jamais envoyer
  l'email ; et `/mfa/otp/verify/` refusait tout code (comparaison d'une date
  sans fuseau à une date UTC → exception masquée en « code invalide ») : la
  fonction n'avait donc jamais marché. Désormais envoyé via `EmailSender`
  (Gmail SMTP en production) à l'adresse du compte en base, jamais à celle
  fournie par le client ; échec d'envoi → 503 sans rien conserver.
- **2026-10-24 — npm audit (PR #315)** : Security Scan échouait sur `main`
  (6 avis HIGH/CRITICAL). Corrigés : dompurify 3.4.17, follow-redirects
  1.16.1, vite 8.3.5 (copie interne de vitest). Acceptés jusqu'au
  2026-12-31 dans `scripts/ci/npm_audit_severity_gate.py` (aucun correctif
  dans la version majeure utilisée) : GHSA-587h (vite 5.4, serveur de dev
  sous Windows uniquement) et GHSA-mrhx (zod 3, validation de formulaires
  dans le navigateur uniquement). À traiter : migrations vite 5 → 6+ et
  zod 3 → 4 (+ `@hookform/resolvers` 5).
- **2026-10-24 — production déplacée sur un VPS OVH ; Azure abandonné.**
  L'abonnement Azure a pris fin : les entrées « App Service + Neon »
  ci-dessus décrivent un environnement qui n'existe plus. Production :
  VPS unique, Docker Compose + Caddy, PostgreSQL sous rôle restreint
  `schoolflow_app` (RLS réellement appliqué), `ENFORCE_MFA=true`, emails
  Gmail SMTP, dump quotidien + copie chiffrée Backblaze B2 (restauration
  testée). Configuration et procédure de remise en route versionnées dans
  `deploy/vps/` (sans secret ; `.env.docker` reste hors dépôt).
  `build-images.yml` n'est plus déclenché par les push (le registre ACR
  n'existe plus : échec à chaque commit depuis le 2026-10-23). Corrigés en
  même temps : `docker/nginx.conf` (en-têtes de sécurité perdus dans les
  `location` ; IP de l'API mémorisée au démarrage → 502 après recréation du
  conteneur api), image MinIO introuvable (`quay.io` → Chainguard, par
  digest), commande Redis de `docker-compose.prod.yml` qui démarrait sans
  mot de passe, noms SMTP de `.env.production.template`. Domaine
  définitif : **academy-guineenne.org** (DNS IONOS, A → VPS, pas d'AAAA) ;
  `www.` et l'ancienne adresse provisoire `51-75-248-4.sslip.io`
  redirigent vers lui (`VPS_REDIRECT_HOSTS`).
- **2026-10-24 — audit des routes exemptées sous rôle restreint.**
  Modifier les paramètres ou la sécurité d'un établissement
  (`PATCH /tenants/settings/`, `/tenants/security-settings/`) ne laissait
  **aucune ligne dans `audit_logs`** : sans contexte RLS sur ces routes
  exemptées, l'insertion était refusée et `log_audit` l'abandonnait
  (paramètres pourtant enregistrés). Corrigé + tests. Onboarding et upload
  vérifiés sans défaut. Aucune occurrence dans les journaux de production
  (aucune modification de paramètres depuis la mise en service).
- **2026-10-25 — routes IA bornées.** `POST /ai/audit` était appelable par
  tout compte d'un établissement « pro » (élève compris), avec des données de
  taille illimitée envoyées à Groq ; il exige désormais `ai:audit` (direction).
  `POST /ai/chat` reste ouvert à tous les rôles, mais message ≤ 4 000
  caractères, historique tronqué à 20 tours et limite de débit comptée par
  compte (et non plus par IP, partagée par toute une école). Voir
  `docs/PERMISSIONS_MATRIX.md` § IA.
- **2026-10-25 — sessions bornées, établissement désactivé coupé.**
  `/auth/refresh/` rafraîchissait un jeton expiré depuis n'importe quand :
  désormais 8 h d'inactivité et 7 jours depuis la connexion au maximum
  (`SESSION_IDLE_TIMEOUT_HOURS` / `SESSION_MAX_AGE_DAYS`). Un établissement
  désactivé est refusé à chaque requête et au rafraîchissement, plus
  seulement à la connexion. Les erreurs HTTP transmettent enfin
  `Retry-After` / `WWW-Authenticate` et les champs du 402 ; le
  `except Exception: pass` de `get_current_user` est supprimé. Tickets du
  2026-10-04 restants : essai sans `trial_ends_at` illimité (règle métier
  à trancher), pas de gestion UI du 402 ; `ai.py` sans `require_permission`
  réglé le même jour (entrée précédente).
- **2026-10-25 — zod 4.6.6 + @hookform/resolvers 5.9.1.** Corrige
  GHSA-mrhx-c7xc-m3w5 (aucun correctif en 3.x) ; l'exception temporaire du
  contrôle `npm audit` est retirée. Messages d'erreur des formulaires
  inchangés (`invalid_type_error` / `errorMap` → `error`).
- **2026-10-25 — vite 5.4 → 7.3.7.** Corrige GHSA-587h-7wmj-h5pm et
  GHSA-fx2h-pf6j-xcff (serveur de dev) ; leurs exceptions du contrôle
  `npm audit` sont retirées — il n'y a plus aucune vulnérabilité high/critical
  (`npm audit` : 15 avis modérés/faibles, contre 17 dont 1 high). Plugins
  inchangés (tous compatibles vite 7), `build.target` reste `es2020`.
- **2026-10-26 — nouvelle grille tarifaire, plus d'offre gratuite.**
  Standard 49,99 €/mois (≤ 500 élèves), Medium 99,99 € (501–999), Premium
  499,99 € (≥ 1 000, un établissement), Entreprise sur devis (plusieurs
  établissements) ; annuel = 10 mois ; prix en euros payés en GNF au taux du
  jour (montant reçu saisi à la confirmation). Toutes les fonctionnalités
  dans toutes les offres. Catalogue : `backend/app/services/plan_catalog.py`
  (miroir d'affichage `src/lib/pricing.ts`), migration `20261026_0001`.
  Essai de 30 jours aux limites Standard à toute création d'établissement ;
  **l'essai sans `trial_ends_at` n'est plus illimité** (ticket du 2026-10-04
  clos) ; à l'expiration, l'offre est conservée et le statut passe à
  `expired` (plus de repli sur Starter gratuit). La migration bascule les
  essais et l'ancienne offre gratuite en essai Standard (30 jours de grâce
  si aucune date de fin) ; les abonnements payants actifs sont inchangés.
  Corrigés au passage : une offre « illimitée » était plafonnée à 1 000
  élèves par le `QuotaMiddleware` ; une offre trop petite pour l'effectif
  pouvait être souscrite. Le 402 des assistants IA affiche un message
  d'abonnement (PR #328) — ticket « pas de gestion UI du 402 » clos. Reste :
  un établissement expiré ne perd que l'IA et l'import (blocage complet à
  décider séparément — fait, entrée « abonnement échu » ci-dessous).
- **2026-10-26 — incident : /api envoyé à MineFleet (≈ 3 min).** Le
  frontend est aussi sur le réseau Docker partagé « edge » du proxy commun
  (`~/vps-proxy`) ; l'API MineFleet y a rejoint ce réseau sous son nom de
  service « api ». Au redémarrage du frontend (déploiement de 09:55 UTC),
  `http://api:8000` a résolu vers elle : tout `/api` d'academy-guineenne.org
  répondait 404. Mesure immédiate (09:57) : `minefleet-api-1` rebranché sur
  « edge » avec le seul alias `minefleet-api`. Une seule requête mal routée
  dans les journaux MineFleet (un contrôle de santé) : aucune requête
  utilisateur ni identifiant transmis. Correctif durable : nginx joint l'API
  et MinIO par les alias `gsp-api` / `gsp-minio` (`docker-compose.yml`), test
  `backend/tests/test_nginx_unique_upstream_names.py`. Règle pour le proxy
  commun : une application sur « edge » n'est jointe que par un alias propre.
- **2026-10-26 — dette i18n des pages d'abonnement soldée.** Tarifs, grille
  de l'accueil, Facturation, `PlanGate`, widget IA global et tableau de bord
  SaaS : plus aucun texte en dur, 207 clés (`plans.*`, `pricing.*`,
  `billing.*`, `planGate.*`, `aiChat.*`, `saasDashboard.*`) dans les 5
  locales ; prix et dates au format de la langue. `src/lib/pricing.ts` ne
  porte plus de textes (`planLabel(t, slug)`). Au passage : le widget IA
  transmet la langue de l'utilisateur à l'API (toujours `fr` auparavant) et
  le graphique MRR n'indique plus « USD ». `SuperAdminDashboard` (liste
  des établissements du super-admin) traduit à son tour (122 clés
  `superAdminTenants.*`) ; le nom d'établissement inséré dans les phrases
  `Trans` est échappé (test de non-interprétation du balisage).

## Documents à considérer avec prudence

| Document | Problème | À faire avant de le citer |
|---|---|---|
| `docs/PROJECT_ANALYSIS.md` | Décrit une architecture Supabase/Kong abandonnée | Ne pas utiliser — voir le bandeau en tête du fichier |
| `docs/COMPETITIVE_ANALYSIS_2025.md` | 3 gaps « critiques » listés comme non implémentés sont en fait résolus (voir tableau ci-dessus) ; le reste (LMS, timetable auto, biométrie…) n'a pas été re-vérifié | Revérifier les gaps restants avant tout usage commercial ou institutionnel du document |

## Pour une présentation institutionnelle (ministère, partenaire, bailleur)

Avant de citer un chiffre ou une fonctionnalité de ce dépôt devant un tiers
externe, vérifier qu'il provient d'un document **daté après 2026-08** ou de
ce fichier — pas d'un document de 2025 non révisé.
- **2026-10-26 — abonnement échu : lecture seule 15 jours, puis blocage.**
  Décision produit (pas d'offre gratuite). Contrôle dans `get_current_user`
  (`backend/app/core/security.py`), règle dans `plan_catalog.subscription_access` :
  essai terminé, période payée écoulée ou annulation → lecture seule pendant
  `SUBSCRIPTION_READ_ONLY_DAYS` (15), écritures refusées en 402
  `SUBSCRIPTION_READ_ONLY` ; ensuite 402 `SUBSCRIPTION_EXPIRED` sur tout, hors
  `/auth/`, `/billing/`, `/mfa/` et lectures d'interface (profil, configuration
  de l'établissement). SUPER_ADMIN et impersonation non concernés ;
  `SUBSCRIPTION_ENFORCEMENT=false` coupe le contrôle. Écran de blocage / bandeau
  « lecture seule » : `src/components/SubscriptionGate.tsx` (page Facturation
  toujours accessible). **Corrigé au passage : l'expiration des abonnements
  payés n'était planifiée nulle part** (`app.scripts.expire_subscriptions`
  jamais lancé) — tâche ARQ quotidienne `expire_subscriptions_job` (02:30), qui
  horodate aussi le début du délai des établissements échus sans date. Tout
  établissement créé reçoit par défaut 30 jours d'essai (`Tenant.trial_ends_at`).
- **2026-11-02 — sessions serveur et audit des connexions (P0-1/P0-2 de
  `docs/audit/`).** La page « Sécurité & sessions » affichait toujours zéro
  session et « Session terminée » sans rien révoquer ; le serveur n'écrivait
  aucun événement d'authentification et l'historique lisait un champ absent
  (toujours vide). Désormais : registre serveur des sessions (`sid` stable au
  refresh, révocation effective sur requêtes et refresh, 5 sessions max — la
  plus ancienne est fermée), routes `GET/DELETE /auth/sessions/` et
  `/users/{id}/sessions/` (`users:write`), 8 événements d'authentification
  écrits par le serveur, page branchée sur l'API et traduite (5 langues).
  Comportement modifié : un 6e appareil n'est plus refusé en 429. Voir
  `docs/SECURITY_MODEL.md` § 2 et § 6.
- **2026-11-02 — « Insights IA » : plus aucune donnée inventée (SIM-AI-01 de
  `docs/audit/`).** La page affichait des tendances sur 6 mois tirées au
  hasard (non affichées mais calculées), deux axes de radar aléatoires, une
  présence de 100 % pour chaque élève, des « confiances » de 70 à 88 %, un
  taux de réussite plancher de 60 %, des impacts chiffrés (« +25 % de
  l'engagement ») sans mesure, un bouton « Appliquer » sans action, des
  moyennes sur 20 affichées en pourcentage, et « Actualiser » invalidait des
  requêtes inexistantes avant d'annoncer « Analyse mise à jour ». L'assistant
  IA recevait « moyenne 0 % / présence 0 % » comme faits. Désormais :
  indicateurs actuels lus sur l'API (« Non disponible » sinon), graphiques
  sur les seuls élèves signalés, contexte IA sans chiffre absent, 5 langues.
  Reste (backend) : les endpoints `/analytics/*-kpis/` renvoient des zéros
  en cas d'erreur au lieu d'échouer, et `students-at-risk` ne fournit ni
  classe ni présence par élève.
- **2026-11-03 — encaissements atomiques et idempotents.** Deux encaissements
  simultanés sur une facture lisaient le même solde : tous deux passaient le
  contrôle de trop-perçu et la facture n'en comptait qu'un (mise à jour
  perdue). Le client rejouait un `POST` sur 502/504 — y compris quand le
  serveur avait déjà validé — et créait un second paiement. Deux annulations
  simultanées décrémentaient la facture deux fois ; une référence Mobile
  Money déjà saisie donnait une 500. Désormais : `POST /payments/register/`
  met à jour la facture par un `UPDATE` conditionnel (verrou de ligne, jamais
  au-delà du total, refus des factures annulées), accepte
  `X-Idempotency-Key` (clé écrite dans la même transaction : un rejeu, même
  simultané, reçoit la réponse du premier envoi) ; l'annulation est atomique ;
  référence en double → 409. Côté client, une mutation n'est rejouée que si
  elle porte une clé ; l'écran d'encaissement en envoie une par paiement.
  Tests de concurrence sur PostgreSQL (`tests/test_payment_integrity.py`).
  Trouvé par le parcours E2E : `X-Idempotency-Key` manquait dans
  `allow_headers` CORS — depuis une autre origine (app Capacitor, front
  séparé), le navigateur bloquait la requête au pré-vol, y compris les
  présences de la file hors-ligne. Ajouté (`tests/test_cors_idempotency_header.py`).
  Non vérifié : écritures existantes en production déjà incohérentes
  (`paid_amount` ≠ somme des paiements) — aucune requête de contrôle lancée.
- **2026-11-03 — exports comptables justes (API-02 de `docs/audit/`).**
  L'écran « Exports comptables » (FEC, Sage, Ciel) appelait une route
  inexistante pour les paiements et recevait, pour les factures, les 50
  premières toutes dates confondues (filtres ignorés par le serveur) : les
  journaux exportés étaient faux, sans message d'erreur. Corrigés aussi :
  montant pris sur le total de la facture, dates d'émission, brouillons et
  annulations exclus, période « 3 derniers mois », protection contre
  l'injection de formule dans les CSV. Routes : `date_from` / `date_to`
  facultatifs sur `GET /payments/payments/` et `/payments/invoices/` (sans
  eux, comportement inchangé). **Nouveau contrôle CI** : tout appel du
  frontend vers une route inexistante fait échouer le job `Backend`
  (référence `scripts/audit/api-route-gaps-baseline.json`, 79 connus).
- **2026-11-03 — exercice de restauration outillé (OPS-01 / P0-3).**
  `deploy/vps/scripts/exercice-restauration.sh` restaure le dernier dump de
  B2 dans un PostgreSQL jetable sans réseau et contrôle révision, RLS
  forcée, volumes, relations, cohérence des paiements et isolation sous le
  rôle `schoolflow_app` ; mesure RPO/RTO ; rapport sans donnée personnelle.
  Testé sur dumps au format du VPS (5 cas, dont 4 pannes détectées).
  **Pas encore exécuté sur le VPS** : la restauration de la production
  reste à démontrer (procédure : `deploy/vps/README.md`).
- **2026-11-03 — suite pytest hermétique (QA-01 de `docs/audit/`).** Relancer
  les tests sur la même base faisait échouer 19 tests (SQLite) et les règles
  de paiement (PostgreSQL) : identifiants fixes soumis à une contrainte
  d'unicité dans 6 fichiers de test. Suffixes uniques par exécution ; deux
  exécutions successives sont vertes (SQLite 1 596/0, PostgreSQL 74/74).
  Tests uniquement, aucun code applicatif modifié.
- **2026-11-03 — annulation réservée aux paiements encaissés (FIN-02).**
  Annuler un paiement en attente, échoué ou déjà remboursé retirait de la
  facture un montant jamais reçu : refusé (400, statut cité). L'historique
  des paiements affichait « Validé » pour tout paiement non annulé, y
  compris en attente ou échoué : il affiche désormais le statut réel.
- **2026-11-03 — pré-inscription par les parents réparée (API-03).** La page
  `/parent/pre-registration` appelait trois routes inexistantes : aucun
  parent ne pouvait réinscrire son enfant. Elle proposait en outre l'année
  scolaire **précédente** au lieu de la suivante (ordre de tri). Nouvelles
  routes authentifiées `GET /admissions/reenrollments/mine/` et
  `POST /admissions/reenrollments/` (permission `admissions:reenroll`, rôle
  PARENT) : seulement ses propres enfants, année et niveau du même
  établissement, une demande par enfant et par année, coordonnées prises
  sur le compte du parent, audit. Les demandes arrivent dans la liste des
  admissions comme celles du portail public. Constaté, non corrigé :
  `POST /admissions/public/reenroll/` ne vérifie pas le demandeur (SEC-ADM-01).
- **2026-11-03 — réinscription publique : sécurisée et réparée (SEC-ADM-01,
  ADM-02).** La 1re étape du portail public de réinscription
  (`verify-student`) échouait en erreur 500 pour tout parent (jointure sur
  deux colonnes inexistantes). La 2e (`reenroll`) acceptait n'importe quel
  e-mail pour n'importe quel élève : elle exige désormais matricule +
  e-mail d'un parent rattaché, revérifiés par le serveur. Les dossiers de
  candidature n'acceptent plus une année ou un niveau d'un autre
  établissement. Exploitation éventuelle non vérifiée (journaux de
  production non consultés).
- **2026-11-04 — restauration de la production démontrée (P0-3 / OPS-01).**
  Exercice exécuté sur le VPS depuis Backblaze B2 : dump de la nuit
  déchiffré et restauré dans une base jetable sans réseau, révision et 122
  tables RLS forcées identiques à la production, rôle restreint
  fail-closed. **RPO 5 h, RTO technique 19 s.** Rapport :
  `docs/audit/preuves/restauration-b2-20261104.md`. Réserve : la production
  ne contient encore aucun élève ; à refaire chaque trimestre et dès les
  premières données réelles. La 1re tentative avait échoué à cause du
  script (schéma `public`), corrigé.
- **2026-11-04 — messagerie : présence, « en train d'écrire » et recherche
  fonctionnent (MSG-01).** Chaque contact apparaissait toujours « hors
  ligne », l'indicateur de saisie ne s'affichait jamais et la recherche ne
  trouvait rien : ces fonctions appelaient des routes inexistantes. Trois
  routes de lecture ajoutées (`/communication/presence/{id}/`,
  `/communication/conversations/{id}/typing/`,
  `/communication/messages/search/`) avec une règle de confidentialité :
  on ne voit la présence que des personnes avec qui l'on échange, et l'on ne
  cherche que dans ses propres conversations. Compteur de non-lus du parent
  réparé ; 732 lignes de code mort retirées.
- **2026-11-04 — règles académiques réellement appliquées (RULES-01) ;
  bulletin falsifiable supprimé (BUL-01).** L'établissement règle sa moyenne
  de passage et ses seuils de mention (par niveau si besoin) dans un
  formulaire ; bulletins (unitaires, PDF, par lot) et relevés les
  appliquent. Sans réglage : 10/20 et mentions à 12, 14, 16, 18, comme
  avant. Auparavant la page n'enregistrait rien et les seuils étaient
  écrits en dur. Supprimé : `POST /school-life/generate-report-card/`, qui
  produisait un bulletin d'apparence officielle à partir de notes saisies
  par le navigateur, sans permission (aucun écran ne l'utilisait).
- **2026-11-04 — cartes QR des élèves reconnues au pointage (BADGE-01).**
  La page « Badges », l'impression par lot et la présence en direct
  fabriquaient un code que ni la borne ni le scanner enseignant ne lisaient,
  et l'enregistraient à des adresses inexistantes ou qui le jetaient :
  aucune carte imprimée ne fonctionnait. Désormais un seul code, celui de la
  fiche élève : émission, réémission en cas de perte (l'ancienne carte cesse
  de fonctionner) et retrait, réservés au personnel (`students:write`). Les
  listes de badges n'étaient protégées que par la connexion : réservées au
  personnel.
- **2026-11-04 — gamification retirée (GAME-01).** Badges de récompense,
  classement et notifications de déblocage : aucun backend, aucun écran
  affiché ne les utilisait — 1 916 lignes supprimées (décision du
  propriétaire : masquer en attendant un vrai module). Distinct des **badges
  QR des élèves** (`/admin/badges`), conservés : leur création, leur
  suspension et leur suppression n'ont pas de route (BADGE-01, ouvert).
- **2026-11-04 — score qualité recalculé : 57 / 100** (47 le 2026-11-03).
  Mesures sur `a9c17a8` : aucun P0 ouvert ; appels du frontend vers une route
  inexistante 94 → 53 (contrôle CI bloquant) ; écrans défectueux 22 → 18 ;
  PostgreSQL en CI 2 433 tests, couverture 72 % ; suite SQLite hermétique
  (1 629 ×2) ; TypeScript 184 → 178 ; ESLint 2 027 → 1 949. Détail et preuves
  par axe : `docs/audit/QUALITY_SCORECARD.md`. Restent bloquants pour 99 :
  E2E non obligatoires, charge non mesurée, hors-ligne non testé, recette pilote.

- **2026-11-09 — page « Bulletins » : liste complète, moyenne et rang
  officiels (REPORT-CARDS-ROSTER-01, REPORT-CARDS-SUMMARY-01).** Au-delà de
  100 élèves dans l'établissement, des inscrits disparaissaient de la liste
  (#498). La colonne « Moy. estimée », recalculée dans le navigateur sur
  toutes les périodes, est remplacée par la moyenne et le rang du bulletin
  officiel de la période : nouvelle route en lecture
  `GET /school-life/report-cards/class-summary/` (`grades:write`, refusée à
  l'enseignant à périmètre limité comme l'export groupé), même calcul que le
  PDF. Corrigé au passage : le nom de fichier des PDF de bulletin et
  d'attestation contenait les accents bruts du prénom (« Fodé ») dans
  l'en-tête HTTP ; désormais ASCII + `filename*` UTF-8. Code mort divergent
  `_compute_class_ranks_batch` supprimé. Un test PostgreSQL compare
  synthèse, métadonnées v2 et texte du PDF (`pypdf`, dépendance de test).
- **2026-11-09 — recette automatisée des portails par rôle (B7).** Le job
  « E2E Journeys » connecte désormais 9 rôles d'établissement (direction,
  secrétariat, comptabilité, chef de département, étudiant, parent, ancien
  étudiant, en plus de l'admin et de l'enseignant) et ouvre chaque entrée de
  leur menu (196 au total). **Défauts réels trouvés, non encore corrigés** :
  portail parent entièrement en erreur dès qu'un enfant est rattaché
  (`ReminderSystem`) ; tableau de bord étudiant en 500 sur PostgreSQL ;
  portail chef de département en 500 (tableau de bord, classes, emploi du
  temps) ; anciens étudiants et secrétariat renvoyés vers la page publique ;
  appel à une route bibliothèque inexistante. Ils sont listés dans
  `tests/e2e/journeys/role-portals.baseline.json` (tout nouveau défaut fait
  échouer la CI) et dans `docs/audit/REMAINING_WORK.md` (R1–R5).
- **2026-11-09 — portail parent rétabli (R1).** Tout le portail parent
  plantait (« invoiceData.forEach is not a function ») dès qu'un enfant était
  rattaché : le composant de rappels traitait la réponse paginée de
  `GET /invoices/` comme un tableau. Corrigé ; rappels limités aux factures
  impayées (PENDING, PARTIAL, OVERDUE) avec le reste à payer. La recette E2E
  parcourt désormais les 8 entrées du portail parent sans défaut.
- **2026-11-09 — tableau de bord étudiant rétabli (R2).** `GET
  /students/dashboard/` répondait 500 sur PostgreSQL pour tout élève (jointure
  sur une colonne `enrollments.level_id` inexistante) ; il comparait aussi le
  statut à `active` (stocké `ACTIVE`, donc jamais d'inscription trouvée) et ne
  filtrait pas l'établissement. Corrigé, avec un test PostgreSQL ; la recette
  E2E parcourt le portail étudiant sans défaut.
- **2026-11-09 — portail chef de département rétabli (R3).** Tableau de
  bord, classes et emploi du temps répondaient 500 sur PostgreSQL (colonnes
  `attendance.class_id` et `classes.section`, table `schedules` inexistantes) ;
  six requêtes comparaient le statut d'inscription à `active` (stocké
  `ACTIVE`) : liste des élèves et rapports toujours vides. Les « activités
  récentes » affichaient les notes de tout l'établissement : limitées aux
  élèves du département. Tests PostgreSQL ; recette E2E du portail sans
  défaut. Les trois défauts P0 trouvés par la recette des portails sont
  corrigés.
- **2026-11-09 — chaque rôle arrive sur son portail (R4).** Les anciens
  étudiants et le secrétariat étaient renvoyés vers la page publique lors d'un
  accès refusé ; le chef de département passait par l'espace admin après la
  connexion. Une seule règle (`src/lib/roleRedirect.ts`) sert désormais aux
  gardes de route et à la connexion. Vérifié en E2E pour les 9 rôles.
- **2026-11-09 — « Marketplace Éducatif » retirée (R5).** L'entrée de menu
  admin appelait une API inexistante (page toujours vide) et la case
  « Partager sur le Marketplace global » ne partageait rien. Retirées tant
  qu'un partage entre établissements n'est pas cadré (produit, sécurité,
  RLS). La recette E2E des 9 portails tourne désormais avec une référence
  vide : 0 défaut connu sur les 202 entrées de menu parcourues.
- **2026-11-09 — plus aucune donnée hors ligne après déconnexion (O1).** La
  page Présences de l'enseignant met en cache les élèves de la classe pour la
  saisie hors ligne ; ce cache (noms de mineurs), les présences et notes en
  attente restaient dans le navigateur après la déconnexion, lisibles par
  l'utilisateur suivant d'un poste partagé. Toutes les bases hors ligne sont
  désormais vidées ; avant, l'application tente d'envoyer les saisies en
  attente et annonce celles qui seront perdues. Parcours E2E 10.
- **2026-11-09 — saisies hors ligne : plus de perte silencieuse (O2–O5).**
  Un envoi interrompu (onglet fermé, coupure en plein envoi) n'était jamais
  repris ; au-delà de 200 saisies, les plus anciennes étaient effacées même
  non envoyées ; celles d'un autre établissement étaient supprimées. Désormais
  : reprise avec la même clé d'idempotence, refus visible quand la file est
  pleine, conservation des saisies d'un autre établissement ou utilisateur
  (jamais envoyées sous une autre identité). Parcours E2E 11 : pointage sans
  réseau, retour du réseau, une seule présence au dernier statut.
- **2026-11-09 — hors ligne : bonne liste d'élèves et indicateur fiable (O6).**
  Sans réseau, la liste d'une classe montrait la première page des élèves de
  tout l'établissement (paramètre de classe ignoré par l'API) : elle vient
  désormais des inscriptions de la classe. L'indicateur global « en attente »
  comptait une file que rien n'alimentait (toujours 0) et son bouton
  supprimait sans envoyer : il compte maintenant les vraies saisies et les
  envoie. Code hors ligne mort retiré (usePWA, useOfflineStorage, lib/db).
- **2026-11-09 — « Analyse des résultats » alignée sur le bulletin.** L'onglet
  de la page Bulletins recalculait ses statistiques dans le navigateur sur
  toutes les notes de toutes les périodes, note par note, avec un taux de
  réussite au seuil 10 écrit en dur. Il affiche désormais les valeurs
  officielles de la période (même calcul que le PDF), le seuil de réussite
  réglé pour le niveau et les moyennes de classe par matière, fournies par
  `GET /school-life/report-cards/class-summary/` (champs `passing_grade` et
  `subjects` ajoutés).
- **2026-11-09 — admission : la conversion en élève fonctionne (A1, P0).**
  Sur PostgreSQL, valider l'inscription d'un candidat accepté échouait
  toujours (erreur 500 : élève inséré sans identifiant). Corrigé, avec
  verrou contre la double validation, matricule automatique qui saute ceux
  déjà pris (y compris par une autre école) et date de naissance exigée au
  lieu d'être remplacée par la date du jour. Parcours E2E 12 : candidature →
  élève → inscription. La production n'a pas été vérifiée directement
  (lecture refusée) ; elle applique les mêmes migrations, donc très
  probablement concernée tant que ce correctif n'est pas déployé.
- **2026-11-09 — réinscription sans doublon (RE-01).** Valider la demande de
  réinscription d'un élève existant (formulaire public) créait un second
  élève, avec un nouveau matricule, au lieu de réinscrire le premier. La
  demande est désormais rattachée à l'élève existant (vérifié dans
  l'établissement) ; l'écran Admissions affiche « Réinscription » et
  « Valider la réinscription ». Transfert de classe et changement d'année
  vérifiés sains. Parcours E2E 13. Déployé le 2026-11-09 (`7ad5379`).
- **2026-11-09 — finances : un parent ne peut plus solder lui-même une facture
  (F1, P0).** La route de paiement parent acceptait les méthodes « espèces »
  et « virement » et créditait aussitôt la facture : un parent pouvait, par
  un appel d'API, marquer la facture de son enfant comme payée. Réservé
  désormais au personnel habilité. Aussi corrigé : deux confirmations
  Mobile Money simultanées faisaient perdre un paiement du solde de la
  facture (F2) ; échec masqué lors de la préparation d'un paiement en ligne
  (F3) ; données de paiement complètes dans les journaux (F4). Déployé le
  2026-11-09 (`a40d276`) ; contrôle en production : aucun paiement
  espèces/virement enregistré par un compte parent.

- **2026-11-10 — changement de classe en une seule opération (A5).**
  `POST /enrollments/{id}/transfer/` et action « Changer de classe » : un
  échec ne laisse plus l'élève sans classe active. Le choix de classe de la
  fiche élève en modification, sans effet jusqu'ici, est désactivé.

- **2026-11-10 — matricule unique par établissement (A2, migration
  `20261110_0001`).** Un index unique global oublié en 2026-04 empêchait une
  école d'utiliser un matricule pris par une autre (erreur 500 qui révélait
  son existence), et l'import CSV ignorait ces élèves en les comptant
  « créés ». Migration non rétrocompatible (`backward_compatible = False`) :
  la version précédente de l'import ne fonctionne plus sur ce schéma ;
  readiness 503 pendant les quelques secondes entre la migration et le
  redémarrage dans `deploy.sh`. Retour arrière : `alembic downgrade
  20261108_0001` (refusé avec la liste des matricules si des écoles en
  partagent un). Déployé le 2026-11-10 (`23f4870`).

- **2026-11-10 — conversion d'une candidature : le parent est rattaché (A3).**
  Compte parent de l'établissement trouvé par e-mail, sinon compte en attente
  à activer dans « Utilisateurs en attente » ; le parent voit ensuite
  l'enfant dans son portail. Réservé aux rôles qui gèrent déjà les comptes
  (`settings:write`). Déployé le 2026-11-11 (`81eaf4a`, sans migration).

- **2026-11-11 — parcours E2E obligatoires avant fusion (C1).** Le ruleset
  `protect-main` exige désormais « E2E Journeys (real stack) » en plus des
  5 contrôles existants. Le job tourne sur toute PR vers `main` (aucun filtre
  de chemins) ; un échec E2E bloque donc la fusion. Retour arrière : retirer
  ce contrôle du ruleset (voir `docs/runbooks/github-main-protection.md`).

- **2026-11-11 — rappels de devoirs de l'élève (R6).** Le bloc « Rappels »
  de l'accueil élève n'affichait jamais de devoir : il lisait `GET /students/`
  (paginé, refusé à l'élève) comme un tableau. Il utilise désormais les
  devoirs à venir de `GET /students/dashboard/`, déjà chargés par l'accueil.

- **2026-11-11 — couleurs des moyennes de la page Bulletins.** Elles
  utilisaient des seuils fixes (10 et 14) alors que le seuil de réussite et
  la mention « Bien » se règlent par niveau. `GET /school-life/report-cards/class-summary/`
  renvoie désormais `items[].color` (champ ajouté, rétrocompatible), la
  couleur du bulletin PDF selon les règles du niveau ; la page l'affiche.

- **2026-11-11 — PayTech : vérification des notifications conforme au
  fournisseur (F5).** Le contrôle attendait une signature que PayTech
  n'envoie pas (HMAC de `ref_command` seul dans `hash` / `x-paytech-hash`) :
  toute vraie notification aurait été rejetée et aucun paiement PayTech
  crédité. Désormais `hmac_compute` = HMAC-SHA256(api_secret,
  `montant|ref_command|api_key`) (documentation PayTech, docs.intech.sn,
  relue le 2026-11-11 : le texte signe `item_price`, ses exemples PHP/Node
  `final_item_price` — les deux sont acceptés, et le montant signé doit
  couvrir le paiement attendu) ; repli par hachages fixes des clés refusé
  (rejouable). Production vérifiée en lecture seule le 2026-11-10 : aucune
  école sur PayTech, aucune notification reçue — aucun impact passé.
  Premier paiement réel à faire avec un établissement pilote.

- **2026-11-11 — rendez-vous parents-enseignants fonctionnels.** La fonction
  n'avait jamais marché de bout en bout : création de créneau refusée,
  réservation en échec sur PostgreSQL, génération de semaine / confirmation /
  annulation vers des routes absentes, double réservation possible, liste du
  parent toujours vide, et tout enseignant voyait les rendez-vous de tout
  l'établissement. Nouveau service `app/services/appointments.py` ; nouvelles
  routes `POST /school-life/appointment-slots/bulk/`,
  `PATCH /school-life/appointment-slots/appointments/{id}/`,
  `POST /parents/appointments/{id}/cancel/` ; réservation sur `slot_id`
  (enseignant, date, heure lus dans le créneau verrouillé) ; aucune migration
  ni nouvelle permission. Appels frontend sans route : 29 → 25.

- **2026-11-11 — pages jamais construites côté serveur retirées.**
  Parrainages, plans de réussite, signatures électroniques, tableau de bord
  exécutif (prévisions de trésorerie) : pages sans route ; visioconférences :
  route sans lien de menu ; `utils/cashFlowForecasting.ts` et
  `utils/pedagogicalEngine.ts` : importés nulle part. Toutes appelaient des
  API inexistantes. Retrait comme la Marketplace (R5) ; une réintroduction
  demande une décision produit (tables, migration, endpoints, permissions).
  Appels frontend sans route : 25 → 9.

- **2026-11-11 — exports avancés et portail carrières / mentorat réparés.**
  Exports : l'export Enseignants appelait `/hr/staff/` (inexistant) ; Élèves,
  Notes, Présences et Finances lisaient des pages `{ items }` comme des
  tableaux avec des paramètres ignorés ; colonnes Tuteur toujours vides ;
  Emploi du temps non implémenté — données désormais lues sur les routes
  réelles (`src/lib/export-data.ts`). Carrières : candidatures et demandes de
  mentorat écrivaient l'identifiant du COMPTE dans `student_id` (clé
  étrangère vers `students`) et échouaient pour tout vrai compte ; une
  demande de mentorat pouvait naître « ACTIVE » (statut du client) ; statuts
  en minuscules non reconnus par les pages. Nouvelle route
  `PATCH /alumni/admin/mentorship-requests/{id}/` (`users:write`) : la page
  Mentors alumni appelait `PUT /hr/mentorship-requests/{id}/` (404).

- **2026-11-11 — historique des commandes : reçu et annulation de vente.**
  Le reçu d'une vente s'affichait sans article (`GET
  /inventory/orders/{id}/items/` absent) et la corbeille de l'historique
  n'avait aucune action. Nouvelle route `POST /inventory/orders/{id}/cancel/`
  (`inventory:write`) : la vente passe à « Annulée », ses articles sont remis
  en stock, une trace d'audit est écrite ; elle n'est jamais supprimée (trace
  financière, même règle que l'annulation des paiements).

- **2026-11-11 — e-learning : plus de faux contenu IA, limites affichées.**
  `POST /ai/generate/` renvoyait un résumé et un QCM fictifs que la page
  présentait comme générés par IA : route et boutons retirés. Les modules et
  leçons de la page admin ne sont enregistrés nulle part (aucune table,
  état local du navigateur) : un avertissement visible le dit désormais.
  Composant `CourseDiscussions` (jamais affiché) retiré ; la liste des
  discussions de l'accueil élève lit enfin l'auteur et le cours
  (`top_level`, `author`, `course`) et les erreurs ne sont plus avalées.
  Persistance des leçons : chantier produit séparé (voir `REMAINING_WORK.md`).

- **2026-11-11 — parcours de toutes les routes GET (stack RLS réelle).**
  Stack locale jetable identique à la CI E2E (API sous rôle NOBYPASSRLS,
  comptes de recette) : 296 routes GET × 9 rôles = 2 168 appels — 1 284 × 200,
  649 × 403, 139 × 404, 94 × 422, aucun 401, **une seule erreur 500** :
  `GET /school-life/event-registrations/` pour un enseignant ou un chef de
  département (liste `IN` vide typée INTEGER comparée à un UUID). Corrigée,
  avec test de régression. Le risque « SQL brut divergeant du schéma » de la
  grille de score n'a pas révélé d'autre défaut sur les lectures.

- **2026-11-11 — parcours de toutes les routes GET dans la CI.** Le job
  « E2E Journeys (real stack) » (contrôle requis sur `main`) appelle, après
  les parcours Playwright, chaque route GET avec les 9 rôles de recette
  (connexion réelle, API sous rôle NOBYPASSRLS) et chaque route à paramètre
  avec un identifiant inexistant ; toute réponse 5xx fait échouer la fusion
  (`scripts/ci/crawl_get_routes.py`, rapport en artefact `get-routes-crawl`).
  Vérifié localement : 2 112 appels, 0 erreur 5xx sur `main` ; une panne
  injectée est détectée (code de sortie 1). Coût : quelques minutes de job.

- **2026-11-11 — identifiants d'un autre établissement refusés en écriture
  (sécurité).** Un parcours exploratoire des 365 routes d'écriture (stack
  locale jetable) a montré qu'une contrainte de clé étrangère, vérifiée sans
  RLS, laissait passer l'identifiant d'un autre établissement : une salle
  était rattachée au campus d'un autre établissement (`POST /rooms/` → 201).
  Corrigé sur salles (deux routes), départements (`head_id`, `faculty_id`),
  facultés (`dean_id`), périodes, matières (`semester_id`), contrats, congés
  et bulletins de paie (`employee_id`), clubs (`advisor_id`), ressources de
  bibliothèque (`category_id`), créneaux d'emploi du temps (`POST`/`PUT
  /schedule/` : corps typé, classe, matière, salle et enseignant vérifiés,
  créneau complet renvoyé, audit), candidatures (`POST`/`PATCH /admissions/`),
  cours e-learning (`subject_id`, `level_id`), articles d'inventaire
  (`category_id`), ventes (`student_id`), conversations (destinataire d'un
  autre établissement : n'importe quel compte pouvait en ouvrir une), et les
  écritures de `/school-life/`
  (évaluations, notes, présences, pointages, séances de pointage) : 404
  « … introuvable dans cet établissement » (`app/core/tenant_refs.py`).
  Les routes `/school-life/grades|attendance/` (doublons sans appelant
  frontend) appliquent aussi le périmètre enseignant de `/grades/` et
  `/attendance/`, et une séance de pointage ne vise que les classes de
  l'enseignant. Test de régression : `tests/test_cross_tenant_fk_refs.py`
  (22 cas rouges avant le correctif ; un identifiant mal formé donne 422). Impact réel : intégrité des données
  (la RLS masque déjà la donnée de l'autre établissement en lecture).

- **2026-11-11 — trois écritures qui répondaient 500 (parcours CRAWL-W, lot B).**
  `PATCH /platform/branding/me/` répondait 500 à chaque enregistrement réussi
  (relecture appelée sans `request`) : corrigé. `PATCH /users/profiles/{id}/`
  visait une colonne `bio` inexistante, produisait un `UPDATE` vide avec
  seulement `email`, et laissait un identifiant non UUID atteindre la base :
  un champ non enregistrable par cette route est désormais refusé en 422
  (champs acceptés : prénom, nom, avatar, téléphone), l'identifiant est typé.
  `POST /subject-preferred-rooms/` lisait un dictionnaire (`KeyError` → 500)
  : corps typé, 422. Test : `tests/test_write_route_failures.py` (6 cas
  rouges avant le correctif).

- **2026-11-11 — saisies mal formées : 422 au lieu de 500 (parcours CRAWL-W,
  lot C).** Une vingtaine de routes d'écriture laissaient un identifiant non
  UUID ou une date illisible atteindre PostgreSQL et répondaient 500. Une
  `sqlalchemy.exc.DataError` (SQLSTATE classe 22) devient une 422
  `INVALID_DATA` globale, sans écho de la valeur saisie ; une erreur de
  programmation (colonne inexistante, SQL invalide) reste une 500. Là où un
  `except Exception` avalait l'erreur, les identifiants sont typés `UUIDStr`
  (`app/schemas/types.py` : ajustement de stock, inscription à un événement,
  bulletins et attestation PDF). Corps des forums typé (titre obligatoire,
  404 sur un forum inconnu) ; `POST /classrooms/` convertit le refus d'un
  niveau d'un autre établissement en 404. Test :
  `tests/test_write_input_validation.py` (9 cas rouges avant le correctif).

- **2026-11-12 — l'assistant de configuration ne supprime plus rien (perte
  de données évitée).** Trouvé par le parcours des routes d'écriture en CI
  (#536) : `POST /tenants/onboarding/subjects/` commençait par
  `DELETE FROM subjects WHERE tenant_id = …`. Rejouer l'étape « Matières »
  de `/admin/onboarding` (page toujours accessible à TENANT_ADMIN, DIRECTOR,
  DEPARTMENT_HEAD) effaçait toutes les matières de l'établissement et, par
  cascade, toutes ses évaluations et notes, les associations classe–matière
  et les inscriptions des élèves aux matières. `…/onboarding/levels/` faisait
  de même et répondait 500 dès qu'une classe utilisait un niveau. Les deux
  routes n'ajoutent plus que les éléments absents (nom comparé sans casse),
  corps typé (422), audit. Production vérifiée en lecture seule le
  2026-11-12 avant correctif : un seul établissement, 0 classe, 0 évaluation,
  0 note — aucune perte. Test : `tests/test_onboarding_never_deletes.py`
  (7 cas rouges avant le correctif).

- **2026-11-12 — parcours de toutes les routes d'écriture dans la CI
  (CRAWL-W, lot D).** Le job « E2E Journeys (real stack) » appelle, après le
  parcours des lectures, chaque route POST/PUT/PATCH/DELETE avec le compte
  administrateur de recette (API sous rôle NOBYPASSRLS) : corps vide, puis
  corps généré depuis l'OpenAPI avec des UUID inexistants dans les champs
  `*_id` et les chemins (rien d'existant n'est modifié). Toute réponse
  500/501/504 absente de `scripts/ci/write-crawl-known-failures.json` fait
  échouer la fusion ; une entrée de cette liste qui ne répond plus 5xx aussi
  (cliquet). Les 502/503 (dépendance externe non configurée en CI) sont
  comptés sans bloquer. Exclus : authentification, MFA, amorçage, webhooks,
  envois externes, IA, abonnement, réglages de sécurité. Vérifié localement
  sur le code de #533 + #534 + #535 : 305 opérations, 515 appels, 0 erreur
  serveur ; une entrée corrigée restée dans la liste est détectée. En CI, sur
  la base peuplée par les parcours, il a en plus trouvé l'effacement des
  matières par l'assistant de configuration (#537).

- **2026-11-12 — leçons e-learning enregistrées et suivies par les élèves
  (ELN-PERSIST).** Les modules et leçons de `/admin/elearning` restaient dans
  le navigateur (aucune table de leçons, aucune route d'écriture des modules)
  et aucun élève n'y avait accès. Migration `20261112_0001` : `tenant_id` +
  RLS sur `elearning_modules`, nouvelles tables `elearning_lessons` et
  `elearning_lesson_progress` (RLS FORCE). Routes du personnel (programme,
  modules, leçons ; un enseignant ne gère que ses propres cours, règle
  appliquée aussi à la modification et à la suppression de cours) et de
  l'élève (`/me/elearning/` : cours publiés de son niveau, leçons publiées,
  « terminée », progression). Nouvelle page élève « Mes cours »
  (`/student/courses`). Contenu en texte brut, liens `https://` seulement.
  Tests : `tests/test_elearning_lessons.py` (PostgreSQL), Vitest (page admin,
  page élève, programme), parcours E2E 17. Production vérifiée en lecture
  seule avant la migration : 0 cours, 0 module.

- **2026-11-12 — statistiques e-learning réelles, inscriptions isolées par
  établissement.** Les statistiques de `/admin/elearning` (inscriptions,
  élèves actifs, inscrits par cours) lisaient `elearning_enrollments`,
  qu'aucune route n'alimente : elles restaient à 0. Elles sont désormais
  déduites de la progression (un élève participe à un cours dès qu'il y a
  terminé une leçon ; avancement = leçons publiées terminées). Migration
  `20261112_0002` : `tenant_id` + RLS (FORCE) sur `elearning_enrollments`,
  conservée pour une future inscription explicite (0 ligne en production).

- **2026-11-12 — audit de recette par rôle (navigateur, stack réelle).** Les
  9 comptes de recette ont ouvert chacune de leurs pages (129 pages) après
  les 49 parcours E2E, en relevant erreurs de console, appels API refusés et
  textes anormaux (undefined, NaN, dates invalides, clés de traduction
  brutes) : aucun texte anormal ; constats corrigés :
  - **élève** : « Pré-inscription » affichait toujours « profil introuvable »
    (route `/students/detailed-profile/` inexistante) et n'aurait pas pu
    soumettre (`POST /admissions/` réservé à l'administration) ;
    « Carrières & Stages » ne chargeait jamais « mes candidatures / événements
    / mentorat » (`/students/profile/` inexistante). Nouvelles routes
    `GET /students/me/`, `POST /students/me/reenroll/` (mêmes règles que la
    réinscription par un parent, doublon 409, audit) et
    `GET /students/me/reenrollment/` ;
  - **comptable** : aucun destinataire dans la messagerie (liste réservée à
    `users:read`) → `GET /communication/messaging/recipients/`
    (`communications:write` : personnel et parents, sans e-mail ; liste
    complète avec e-mails pour `users:read`) ; onglet « E-mail externe »
    réservé à `users:read` ; la page Élèves n'appelle plus `/departments/`
    tant que le formulaire de création est fermé ;
  - **rapport ministériel par niveau** : les effectifs comptaient des notes
    (jointure), et les élèves sans niveau formaient deux lignes ;
  - **présence en direct** (`/admin/live-attendance`) : appelait
    `/students/enrollments/`, inexistante (422), et plantait → `/enrollments/` ;
  - avertissements React : clé en double, `div` dans `tbody` (élèves,
    enseignants), `div` dans `p`.
  Test : `tests/test_audit_findings_2026_11_12.py` (8 cas rouges avant).
  Second passage de l'audit sur le code corrigé : 0 constat pour 8 rôles sur 9.
  Reste (plan à part) : 17 appels frontend vers des routes inexistantes que
  ni le contrôle de contrat ni le parcours 09 ne voient (segment littéral
  capturé par une route à identifiant, ex. `/students/classes/` →
  `/students/{id}/`) : Certificats, Listes de classe, Statistiques
  d'inscription, risque de décrochage, soumissions de devoirs.

- **2026-11-12 — appels vers des routes inexistantes « capturées » (AUD-ROUTES).**
  L'audit de recette avait trouvé des appels frontend comme
  `/students/classes/` que le serveur prenait pour `/students/{id}/` (422) :
  invisibles du contrôle de contrat (le chemin « correspondait » à la route à
  paramètre) et du parcours 09. **Certificats**, **Listes de classe** et
  **Statistiques d'inscription** étaient vides ou inutilisables ; ils lisent
  désormais `/infrastructure/classrooms/`, `/levels/`, `/campuses/`,
  `/academic-years/`, `/enrollments/` (par lots de 100 classes) et
  `/admissions/stats/` (`src/lib/academic-structure.ts`) ; les statistiques
  comptent tous les élèves (toutes les pages, et non plus les 50 premiers) et
  affichent le genre MALE/FEMALE traduit. Code mort retiré : moteur de risque
  côté navigateur (`riskAssessment.ts`, jamais appelé ; seuls ses types
  restent) et `studentsService.getSubmissions`. Le contrôle de contrat signale
  désormais un segment littéral capturé par un paramètre (et ne coupe plus
  `${a?.b}` au « ? ») : 0 appel sans route, référence vide.
- **2026-11-12 — audit de recette permanent en CI (parcours 09).** Le
  parcours 09, requis avant fusion, applique désormais à chaque entrée de menu
  des 9 rôles les contrôles de l'audit de recette : appel API refusé (403) ou
  rejeté (422) sur une page du menu du rôle, erreur de console (React,
  exception non interceptée ; message normalisé, « Failed to load resource »
  ignoré car déjà classé par statut HTTP), texte anormal affiché (`undefined`,
  `NaN`, `Invalid Date`, `[object Object]`) et clé de traduction brute
  (espace de noms présent dans `fr.json`). Même cliquet
  `role-portals.baseline.json`, qui reste vide.
  Premier passage : 3 refus réels corrigés dans la même PR — page Clubs du
  directeur (`GET /clubs/memberships/` exigeait `clubs:read`, désormais
  accordé à `DIRECTOR`), « Carrières & Stages » et « Listes de classe »
  affichées au comptable sans les droits nécessaires (gardes du menu
  passées à `users:read` et `enrollments:read`).
- **2026-11-13 — audit des langues ; la langue choisie survit au
  rechargement.** Audit local des 9 rôles en anglais et en arabe (117 pages).
  Défaut corrigé : la langue choisie dans l'en-tête revenait au français à
  chaque rechargement (`lng: 'fr'` forcé à l'initialisation d'i18next, puis
  langue de l'établissement appliquée par-dessus) et l'arabe perdait le sens
  droite-à-gauche (posé seulement au clic). Désormais : choix explicite
  mémorisé (`schoolflow:language`), prioritaire sur la langue de
  l'établissement, qui reste la langue par défaut ; `lang`/`dir` du document
  suivent chaque changement de langue. Reste (lots suivants) : ≈ 700 textes
  écrits en dur en français (≈ 40 dans menus et en-têtes, ≈ 215 dans les
  portails enseignant/département/étudiant/parent/ancien, ≈ 560 dans les
  pages admin) ; 68 fichiers de page sur 166 n'utilisent pas i18n.
- **2026-11-13 — menus, en-têtes et vocabulaire traduits (lot 2 de l'audit
  des langues).** Les 7 layouts de portail, le sélecteur de thème et celui de
  langue n'ont plus de libellé écrit en dur : ≈ 50 clés `nav.*`, `portal.*`,
  `theme.*` dans les 5 langues. Le vocabulaire élève/étudiant,
  trimestre/semestre, matière/UE… (`useTerminology`, `useStudentLabel`) vient
  désormais de `terminology.school.*` / `terminology.higherEd.*` et suit la
  langue de l'interface. Garde Vitest
  (`src/components/layouts/navigation-i18n.test.ts`) : aucun libellé de menu
  en dur, toute clé utilisée présente dans les 5 langues. Traductions
  rédigées par l'assistant, relecture par des locuteurs natifs à prévoir.
  Reste : textes des pages (portails, puis admin).
- **2026-11-13 — portails étudiant, parent et ancien étudiant traduits (lot
  3a de l'audit des langues).** Les 21 pages de ces portails et leurs
  composants (tableaux de bord, analyses parent, badge, notes, devoirs,
  rendez-vous, factures, pré-inscription, carrières, demandes de documents),
  ainsi que la messagerie, les rappels, l'historique de présence et des
  pointages, la remise de devoir, les notes partagées et outils collaboratifs
  et les recommandations de l'analyse parent (partagés avec d'autres
  portails), n'ont plus de texte écrit en dur : ≈ 380 clés (`alumniPortal.*`,
  `parentPortal.*`, `studentPortal.*`, `messenger.*`, `reminders.*`,
  `attendanceHistory.*`, …) dans les 5 langues. Dates et nombres suivent la
  langue de l'interface (`src/lib/locale.ts` : `intlLocale`,
  `dateFnsLocale`, `formatDate`). Garde Vitest
  `src/i18n/__tests__/no-hardcoded-text.test.ts` : aucun texte d'interface
  en dur dans les dossiers déjà traduits (liste à étendre à chaque lot).
  Reste : portails enseignant et département, puis pages admin.
- **2026-11-13 — portail enseignant traduit (lot 3b de l'audit des
  langues).** Les 8 pages enseignant et leurs composants (notes, évaluations,
  présences, pointage QR, créneaux de rendez-vous, devoirs, emploi du temps),
  plus la présence hors ligne, le lecteur QR, les graphiques du tableau de
  bord, les annonces et la liste des devoirs (`src/features/homework`, qui
  était en anglais en dur, même en français) : ≈ 170 clés dans les 5 langues.
  Garde `no-hardcoded-text` étendue à ces dossiers. Reste : portail
  département (lot 3c), puis pages admin.
- **2026-11-13 — portail département traduit (lot 3c de l'audit des
  langues).** Les 11 pages du chef de département (tableau de bord, classes,
  étudiants, enseignants, examens, calendrier des examens, présences,
  emploi du temps, messagerie, rapports et exports CSV/PDF, historique des
  alertes) et les graphiques du tableau de bord : ≈ 190 clés
  `departmentPortal.*` dans les 5 langues ; notifications des examens
  (`useDepartment`) traduites ; jours du calendrier et en-têtes des exports
  CSV dans la langue de l'interface. Tous les portails hors administration
  sont désormais traduits ; reste : pages admin (≈ 560 textes).
- **2026-11-13 — administration, lot 1 traduit (tableau de bord et
  analyses).** Tableau de bord admin, analyses (onglets assiduité, notes,
  finances, IA), analyse IA (assistant, liste des élèves à risque, actions),
  aide à la décision et reporting institutionnel : ≈ 140 clés dans les
  5 langues ; l'assistant IA répond dans la langue de l'interface. Restent en
  français, délimités par des marqueurs reconnus par la garde
  (`i18n-official-*`, `i18n-ignore-*`) : la déclaration statistique
  officielle du MEN guinéen et le contenu du rapport PDF d'analyse IA (les
  polices par défaut de jsPDF n'ont ni l'arabe ni le chinois). Constat hors
  traduction : le bouton « Alerter parents » de l'analyse IA simule l'envoi
  (aucun message n'est réellement envoyé) — à corriger ou retirer.
- **2026-11-14 — administration, lot 2a traduit (admissions, élèves,
  inscriptions).** Pages Admissions, Élèves, Listes de classe et Inscriptions
  et leurs composants (tableau et filtres d'élèves, fiche détaillée et ses
  onglets, formulaire, import/export CSV, liaison des parents, dossier de
  candidature et sa frise, gestion des inscriptions), plus la pagination
  partagée (`DataTablePagination`) : ≈ 250 clés dans les 5 langues. Les
  libellés de statut et d'étapes d'admission envoyés par l'API sont traduits
  à partir de leur code. Reste de l'administration : lot 2b (enseignants,
  notes, bulletins, certificats, scan, bornes), puis structure,
  planification, finances, vie étudiante et administration, guides en dernier.
- **2026-11-16 — i18n administration, lot 2b.** Enseignants, notes (y
  compris le rattachement LMD aux sessions d'examen), bulletins, analyse des
  résultats, certificats, scan QR et bornes suivent la langue de
  l'interface : ≈ 170 clés dans les 5 langues, dossiers ajoutés à la garde
  `no-hardcoded-text`. Reste de l'administration : structure, planification,
  finances, vie étudiante et administration, guides en dernier.
- **2026-11-16 — personnel par cycle, lot B1 (enregistrement seul).** Un
  administrateur peut limiter un directeur, chef de département, secrétariat,
  personnel ou comptable à certains cycles d'un établissement mixte
  (Paramètres → Cycles). Modèle opt-in : sans cycle attribué, aucun compte ne
  perd d'accès. **Les données ne sont pas encore filtrées** : l'écran et l'API
  l'affichent, et `cycle_policy_available` reste `false`. Application côté
  serveur (refus par défaut des routes non classées pour un compte restreint,
  listes, agrégats, exports, recherche) : lot B2 ; modules par cycle, menus et
  activation de l'indicateur : lot B3. Migration additive `20261116_0001`
  (table `staff_cycle_assignments`, RLS FORCE, downgrade sans effet). Fusionné
  ≠ déployé : la production reste sur sa révision précédente tant que
  `deploy/vps/deploy.sh` n'a pas été lancé.

- **2026-11-16 — personnel par cycle, lot B2a (refus par défaut).** Un compte
  du personnel auquel un administrateur a attribué des cycles (lot B1) est
  désormais **restreint côté serveur** : `get_current_user` relit ses
  affectations et refuse (`403`, `error_code=CYCLE_SCOPE_DENIED`) toute route
  qui n'est pas classée `INDEPENDENT` dans `backend/app/core/cycle_routes.py`
  (**registre = source exacte** ; en résumé : authentification et sessions,
  MFA, profil, notifications et appareils propres, consentements propres,
  `/billing/subscription/`, lectures de structure, `tenants/settings*` en
  lecture, `education/catalog|configuration|cycles`). La WebSocket temps réel
  refuse aussi ces comptes (`4003`). Un compte multi-rôles restreint
  (DIRECTOR+TEACHER, SECRETARY+PARENT) perd ses portails enseignant / parent
  jusqu'à B2b–e.
  Les écrans de données (élèves, notes, présences, finances, agrégats, RH,
  communication…) sont **refusés à ces comptes jusqu'aux lots B2b à B2e**, qui
  les rendront accessibles en les filtrant. Sans affectation, aucun changement ;
  TENANT_ADMIN / SUPER_ADMIN ne sont jamais restreints ; élèves et parents
  ne déclenchent aucune requête supplémentaire. Briques de filtrage livrées
  et testées (`cycle_scope.py` : `allowed_class_ids`, `student_scope_clause`,
  `require_student_in_scope`…), pas encore utilisées par les routes.
  `cycle_policy_available` reste `false`. Aucune migration, aucune permission
  ajoutée. Test de classification : toute nouvelle route authentifiée doit
  être classée (`test_cycle_route_classification.py`). Fusionné ≠ déployé : la
  production reste sur sa révision précédente tant que `deploy/vps/deploy.sh`
  n'a pas été lancé.
- **2026-11-16 — personnel par cycle, lot B2b (élèves, classes, inscriptions).
  Non déployé.** Premières routes de données rendues à un compte restreint par
  cycle, **filtrées côté serveur** : liste / fiche / modification / suppression
  des élèves, classes, inscriptions (liste, compteurs, création, transfert,
  retrait), liens parents, matières d'élève et recherche (élèves du périmètre,
  sans paiements jusqu'à B2d). Hors périmètre ou inexistant : `404`, sans effet
  en base. Un élève sans inscription active n'appartient à aucun cycle : son
  inscription reste réservée aux comptes non restreints. Restent refusées :
  création d'élève, écritures de classe, `/students/dashboard/`. Aucun
  changement pour les comptes non restreints, admins, enseignants, parents.
  Aucune migration ni permission. Détail : `docs/PERMISSIONS_MATRIX.md`
  (lot B2b). Tests : `test_cycle_scope_students.py`. Lot bâti sur B2a (#565,
  non fusionné à la rédaction). Constats hors lot, non corrigés : la recherche
  globale (SQL brut) référence une colonne `student_number` absente du modèle
  `Student` (le type `students` y échoue, non vérifié sur PostgreSQL ; le chemin des comptes restreints utilise l'ORM) et
  `GET /infrastructure/enrollments/counts/` compare le statut en minuscules
  (`'active'`) alors qu'il est stocké en majuscules (compteurs vides).
- **2026-11-16 — fuite des secrets d'établissement corrigée (TENANT-SECRETS-03).**
  `GET /tenants/{tenant_id}/` renvoyait `tenant.settings` sans masquage à tout
  compte de l'établissement (parents et élèves compris) : clés de paiement,
  mot de passe SMTP, jetons WhatsApp/OneSignal/SMS. Même masquage que
  `/tenants/settings/` et `/tenants/INFOS/`, désormais factorisé
  (`_settings_visible_to`) ; seuls les titulaires de `settings:write`
  voient les valeurs. **Déployé en production le 2026-11-16 (`efff465`,
  migrations jusqu'à `20261116_0001`)** : changer les secrets réellement
  configurés reste recommandé, ils ont pu être lus avant ce déploiement.
- **2026-11-17 — recherche d'élèves et effectifs par classe (SEARCH-STUDENTS-01,
  COUNTS-STATUS-01).** La recherche globale d'élèves échouait (colonne
  `student_number` inexistante, remplacée par `registration_number`) et son
  échec faisait aussi échouer les types suivants sous PostgreSQL (un SAVEPOINT
  par type désormais). Le type « élèves » est réservé au personnel (élève,
  parent et ancien élève exclus, 403 s'il était le seul demandé). Les effectifs
  de `/infrastructure/enrollments/counts/` étaient toujours vides (`status =
  'active'` au lieu de `ACTIVE`). Non déployé.
- **2026-11-17 — personnel par cycle, lot B2c-1 (évaluations, notes, présences,
  devoirs, relevés). Non déployé.** Un compte restreint par cycle accède à ces
  données, **filtrées côté serveur** : notes, présences, rendus, relevés et
  moyennes suivent l'élève (l'historique d'un élève du périmètre reste visible,
  même passé dans une classe d'un autre cycle) ; évaluations, devoirs, séances
  suivent la classe. Écriture : élève et classe/évaluation vérifiés avant toute
  écriture ; un lot (`/grades/bulk`, `/attendance/bulk/`) est refusé en entier
  (404) dès qu'un élément est hors périmètre. 36 routes (canoniques et alias)
  passées en `FILTERED`, `PUT /presence/` en `INDEPENDENT`, écritures de
  `/exam-sessions/` toujours refusées ; la vie scolaire (`/school-life/...` :
  bulletins, certificats, incidents) reste refusée jusqu'à B2c-2. Aucun
  changement pour les comptes non restreints, admins, enseignants, parents.
  Aucune migration ni permission. Détail : `docs/PERMISSIONS_MATRIX.md` (lot
  B2c-1). Tests : `test_cycle_scope_schooling.py`. Constats hors lot : l'alias `GET /grade-history/` sans filtre élève/parent et
  `GET /grades/history/` masquée par `GET /grades/{grade_id}/` sont **corrigés par
  #568** ; `grade_history` n'a pas de colonne `student_id` ; `POST /grades/bulk`
  insère une colonne `comment` inexistante (`grades.comments`) et échoue (400) ;
  `/class-sessions/` répondait toujours `[]` (lecture corrigée le 2026-11-21) ;
  l’ancien alias `/student-check-ins/` masquait une erreur SQL et renvoyait `[]`
  (historique de pointage corrigé le 2026-11-21).
  Écrans encore affectés pour un compte restreint jusqu'à B2c-2 : fiche élève
  (`StudentDetail`, notes/présences lues via `/school-life/*`, vides) ;
  `LiveAttendance`, `Badges`, `QrScanPage`, `ReportCards` (403).
- **2026-11-17 — personnel par cycle, lot B2c-2 (vie scolaire, bulletins,
  incidents, alertes, badges, rendez-vous). Non déployé.** 65 routes jusque-là
  refusées à un compte restreint : 51 `FILTERED` (jumelles
  `/school-life/{assessments,grades,attendance}/`, pointages et séances,
  cartes/badges/élèves sans badge, bulletins et attestations, alertes précoces,
  incidents, rendez-vous, inscriptions aux événements, création et suppression
  de ses propres créneaux de rendez-vous : 404 pour ceux d'un autre enseignant),
  5 `INDEPENDENT` (calendrier, ressources, réservations et créneaux en
  lecture), 9 `DENY`
  (écritures événements/ressources/réservations, `gamification/stats/`). Élève /
  classe / séance / incident vérifiés avant toute écriture et **avant la mise en
  file ARQ** (hors périmètre : 404, aucune tâche créée) ; `jobs/{id}` limité
  aux tâches créées par le compte (`payload.user_id`) ; incident visible
  seulement si tous ses élèves sont dans le périmètre. Aucune migration ni
  permission ; comptes non restreints, admins, enseignants, parents inchangés
  (un compte restreint cumulant PARENT ou TEACHER reste soumis au périmètre :
  enfant hors cycle = 404, pas d'union).
  Détail : `docs/PERMISSIONS_MATRIX.md` (lot B2c-2). Tests :
  `test_cycle_scope_school_life.py`. Défauts préexistants relevés : la modification
  des notes a été corrigée le 2026-11-21 ; la création multi-élèves et la
  résolution des incidents ont été corrigées en DEV le 2026-11-22 ; `POST
  /student-badges/` déclare `body: dict` mais le code attend aussi une liste
  (422) ; `GET /student-badges/` n'a que `get_current_user` et aucun filtre
  d'appartenance (constat à la lecture du code, non testé) : un élève ou un
  parent semble pouvoir lister les badges de tout l'établissement (`student_id`,
  nom du badge) ; `DELETE /student-badges/{id}/` répond 204 même si le badge
  n'existe pas (ces routes, `GET /school-life/assessments/` (permission),
  `gamification/stats` et `GET /school-life/check-ins/` (enseignant) sont traités
  par une PR séparée) ; `POST /school-life/check-ins/` est ouvert à un élève ou un
  parent (à confirmer côté métier). Écrans de B2c-1 (fiche élève, `LiveAttendance`,
  `Badges`, `QrScanPage`, `ReportCards`) : routes principales filtrées, écrans non
  vérifiés un par un ; appels encore refusés à un compte restreint : `StudentDetail`
  (`GET /payments/invoices/`, `GET /parents/students/{id}/parents/`,
  `DELETE /parents/link/{id}/`), `Gamification.tsx` (`gamification/stats`),
  `SchoolCalendar` et `admin.ts` (création/suppression d'événement), `Bookings.tsx`
  (réservations, y compris réserver une salle). `Incidents.tsx` n'envoie jamais
  `student_ids` : création impossible pour un compte restreint, incidents sans
  élève invisibles (compteurs partiels) ; inscriptions aux événements : compteurs
  partiels.
- **2026-11-17 — fuites de l'historique des notes et des remises de devoirs
  corrigées (GRADE-HISTORY-LEAK-01, HOMEWORK-SUBMISSIONS-LEAK-01).**
  `GET /grade-history/` et `GET /homework-submissions/` ne filtraient que par
  établissement : un élève, un parent (et pour les notes un ancien élève)
  lisaient l'historique des notes ou les remises (contenu, note,
  appréciation) de tout l'établissement. L'alias de l'historique délègue à
  `/grades/history/`, qui filtre désormais par la note (`grades.student_id`,
  `grade_history` n'ayant pas de colonne élève) et n'est plus masquée par
  `/grades/{grade_id}/`. Les remises suivent la même règle que les notes.
  Présent en production jusqu'au déploiement. Autres défauts relevés, non
  corrigés : voir SCHOOLING-ALIASES-01 dans le registre des risques.
- **2026-11-18 — accès de la vie scolaire resserrés (BADGES-ACCESS-01,
  SCHOOL-LIFE-ACCESS-01, CHECKINS-TEACHER-SCOPE-01).** `GET /student-badges/`
  n'exigeait qu'un compte connecté : élève, parent, ancien élève ou enseignant
  listaient les badges de tout l'établissement ; elle exige désormais
  `students:write` (comme `/school-life/badges/`, le front ne l'appelle pas) et
  n'avale plus les erreurs. `POST` vérifie `classroom_id` dans l'établissement
  et ne renvoie plus l'erreur de base ; `DELETE` répond 404 (badge inexistant,
  autre établissement ou identifiant mal formé) au lieu de 204.
  `GET /school-life/assessments/` exige `settings:read` (comme `/assessments/`),
  `GET /school-life/gamification/stats/` exige `school_life:read`, et
  `GET /school-life/check-ins/` ne montre à un enseignant que les pointages des
  élèves de ses classes (et de ses propres séances). Présent en production
  jusqu'au déploiement. Reste à confirmer côté métier : `POST
  /school-life/check-ins/` ouvert à l'élève et au parent (CHECKINS-SELF-01).
  Interface : l'entrée de menu « Gamification » exige désormais
  `school_life:read` (ajoutée à `src/lib/permissions.ts` pour les rôles qui la
  détiennent déjà côté serveur : SUPER_ADMIN, TENANT_ADMIN, DIRECTOR,
  DEPARTMENT_HEAD, SECRETARY, STAFF, TEACHER). Le comptable ne la voit plus ;
  il recevait 403 sur l'écran depuis le correctif des statistiques.

- **2026-11-20 — notation des rendus de devoirs, lot partiel SCHOOLING-ALIASES-01.**
  Les deux routes de notation appliquent le filtre de cycle puis la règle de
  classe de l’enseignant : affectation ou emploi du temps dans l’établissement.
  Un devoir sans classe vérifiable reste hors périmètre de cet enseignant.
  Les contrats des deux réponses et la règle des comptes à rôles cumulés sont
  conservés. Tests : `test_homework_submission_grading.py`,
  `test_cycle_scope_schooling.py`. Le dialogue `HomeworkGradingDialog`
  utilise l’alias mais la page `TeacherHomework` ne le monte pas.
  Le parcours de notation depuis le portail reste à raccorder et à recetter.
  Aucune migration ; déploiement non attesté.

### Portail enseignant — notation des rendus (DEV, 2026-11-20)

Depuis la fiche d’un devoir, l’enseignant peut ouvrir les rendus, saisir une note
et un commentaire, puis les relire. Le dialogue consulte les inscriptions actives
de la classe avant de charger les copies. Il présente les rendus rattachés au
devoir, à l’établissement et aux élèves inscrits. L’API attribue la correction au
compte connecté. Le test de parcours est
`tests/e2e/journeys/21-teacher-homework-grading.spec.ts`.
La validation en recette et le déploiement de ce lot restent à établir.

### 2026-11-21 — Modification des notes de vie scolaire

Un directeur autorisé pouvait lire une note de 15/20, mais sa correction à
16/20 via `PUT /school-life/grades/{id}/` échouait avec HTTP 500. La route
utilise désormais l’élève et l’évaluation de la note existante, vérifie les
affectations de l’enseignant et applique le barème aux modifications partielles.
Une session clôturée refuse l’écriture avec HTTP 409 sur PostgreSQL et SQLite.
Le contrôle partagé de session utilise le type d’identifiant du modèle sur les
deux bases. Le format de réponse conserve les détails de l’évaluation.

Les tests de `backend/tests/test_cycle_scope_school_life.py` relisent la valeur
enregistrée et vérifient les refus sans modification en base. La recette sur
l’environnement dédié et le déploiement de ce correctif restent à établir.

### 2026-11-21 — Lecture des séances de classe

Les deux routes de compatibilité `GET /class-sessions/` et
`GET /class-sessions/active/` lisent les séances créées par la vie scolaire.
Le test PostgreSQL démarre une séance avec le compte enseignant, la retrouve
par classe et matière, puis la clôture. La séance quitte la liste active et
reste dans l’historique. Les tests vérifient les deux cycles d’un établissement
mixte, un second établissement et la distinction entre liste vide et erreur SQL.
La règle métier de l’auto-pointage reste à valider.

- **2026-11-21 — historique des pointages, onglet Badges.** L’écran charge les entrées
  et sorties de la journée civile sélectionnée, avec recherche par matricule et export CSV.
  La lecture respecte établissement, cycle, classes de l’enseignant, séances propres
  et liens familiaux. Une erreur de lecture propose une nouvelle tentative.
  La saisie des pointages et la décision métier CHECKINS-SELF-01 restent indépendantes.
  Recette et production à vérifier après déploiement.

- **2026-11-21 — tablette devant la classe, visibilité enseignant/secrétariat.**
  Un scan effectué sur une borne liée à une salle rejoint désormais la séance de
  pointage active qui correspond au créneau (établissement, classe, matière et,
  lorsqu’il est renseigné, enseignant). L’enseignant voit donc le mouvement dans
  sa séance et la présence en direct du secrétariat relit l’historique borné de la
  journée toutes les cinq secondes. Une séance d’une autre classe n’est jamais
  associée. Le mode entrée/sortie du scanner administratif est transmis au backend
  au lieu d’être silencieusement ramené à une entrée. Vérifié en DEV sur PostgreSQL
  par les tests kiosque et sur Vitest par le contrat de requête. Il s’agit d’une
  actualisation automatique bornée à cinq secondes, pas encore d’un flux WebSocket.
  La file hors ligne et l’anti-double-scan de la borne restent à livrer dans un lot
  séparé avant un pilote avec connexion instable. REC et PROD non déployées.

- **2026-11-22 — borne de classe hors ligne et rejeu sans doublon.** La page
  kiosque place chaque scan dans la file IndexedDB existante avant l’envoi. Une
  coupure conserve le code scanné, la direction, l’établissement logique et une
  clé d’événement stable, mais jamais le jeton de l’appareil. Au retour du réseau,
  la file est rejouée automatiquement avec le même identifiant et l’écran indique
  le nombre restant. Le backend enregistre l’appareil et la clé sur le mouvement ;
  la contrainte unique `(tenant_id, kiosk_device_id, client_event_id)` garantit
  qu’un accusé perdu ou deux requêtes concurrentes ne créent pas deux pointages.
  Une même clé avec un autre élève ou une autre direction répond 409 ; la même clé
  générée par deux tablettes reste isolée. Migration additive `20261121_0001`,
  aucun pointage existant transformé. Vérifié en DEV ; REC et PROD non déployées.

- **2026-11-22 — création et résolution des incidents (INCIDENTS-SCHEMA-01).**
  Une migration additive crée `incident_parties`, ajoute `incidents.resolved_at`,
  pose deux index et force une policy RLS stricte. La création vérifie tous les
  élèves dans l'établissement avant la première écriture, conserve le premier
  lien dans `incidents.student_id` pour les données historiques, puis écrit les
  participants dans la même transaction. Pour un compte limité à des cycles,
  un incident multi-élèves est visible et modifiable uniquement si tous ses
  participants sont dans le périmètre. L'écran accepte plusieurs élèves,
  reconnaît les statuts existants sans dépendre de leur casse et appelle la
  route métier de résolution avec conclusion et action prise. Tests rouges
  ajoutés avant le correctif dans `test_cycle_scope_school_life.py` et
  `Incidents.test.tsx`. Vérifié en DEV ; REC et PROD non déployées.

- **2026-11-23 — reprise après #583 : état vérifié (lecture seule).** `main` en
  `1aeb97f` (#583, CI 6/6). Production en `61b9740` (conteneur API du 2026-11-18,
  `alembic_version = 20261116_0001`) : #572 à #583 et les migrations
  `20261121_0001` puis `20261122_0001` sont fusionnées, **non déployées**.
  Suite backend sur `1aeb97f` : 2709 réussis, 1094 ignorés (PostgreSQL seul),
  0 échec ; tests Vitest des PR #574–#583 : 35/35. Aucune recette REC ni tablette
  réelle. Statuts « non déployé » corrigés dans `audit/SECURITY_RISK_REGISTER.md`,
  `audit/REMAINING_WORK.md` et `audit/NATIONAL_DEPLOYMENT_READINESS.md` pour les
  correctifs réellement en production (#548–#570). Dernier score formel :
  60/100 (2026-11-09), non certifié ; aucun nouveau score n'est attribué ici.
  Alerte picomatch : toujours aucune version corrigée (4.0.7), exception
  inchangée jusqu'au 2026-12-18.

- **2026-11-23 — personnel par cycle, lot B2d (finances), écrit le 2026-11-18 et repris sur `1aeb97f`. Non déployé.** 45
  routes jusque-là refusées à un compte restreint : 27 `FILTERED` (factures
  `/payments/invoices/` et `/invoices/`, paiements, reçu, annulation, intention
  de paiement, export, aperçu, échéanciers, envoi de facture, relances,
  indicateurs analytiques `financial-kpis`, `revenue-trend`, `revenue-by-category`,
  `debt-aging`), 3 `INDEPENDENT` (`GET /payments/fees/`, `GET /payments/sequence/`,
  `GET /billing/plans/`), 12 `DENY` (écritures des frais, abonnement `/billing/*`,
  portail parent finances : lot B2e). Une donnée financière suit son élève ;
  identifiants vérifiés avant toute écriture, envoi ou mise en file (relance en
  lot refusée en entier : 404, rien envoyé) ; `DELETE` de facture : condition
  de périmètre dans la requête `FOR UPDATE` de #554 ; `register` : condition
  reprise dans l'`UPDATE` atomique. Agrégats calculés sur le seul périmètre.
  Aucune migration ni permission ; comptes non restreints, admins, comptable
  non restreint et parents inchangés. Détail : `docs/PERMISSIONS_MATRIX.md`
  (lot B2d). Tests : `test_cycle_scope_finance.py` (+ `"_cycle_ids": None` dans les
  tests existants qui surchargent `get_current_user`). Défauts préexistants
  relevés, **non corrigés** (lecture du code, sauf mention) : `POST /payments/invoices/`
  (`payments.py` ~l.780) et `POST /invoices/` (`aliases.py` ~l.336) n'exigent pas que
  `student_id` appartienne à l'établissement pour un compte non restreint (la clé
  étrangère l'accepte : un élève d'un autre établissement peut être facturé) ;
  `POST /payments/send-invoice-email/` n'exige que `payments:read` (PARENT et
  DIRECTOR inclus), accepte n'importe quelle facture de l'établissement et un
  destinataire libre, sans vérifier l'appartenance de l'enfant : aucun courriel
  n'est réellement envoyé (audit seul), mais la trace est trompeuse ; `PUT` des deux
  URL de facture écrit `due_date = NULL` si elle est omise (colonne NOT NULL : 500) ;
  `send-reminders` joint `parent_students` sans filtre d'établissement et avale
  l'erreur d'insertion de la notification (`except Exception: pass`, peut
  invalider la transaction PostgreSQL) ; les quatre indicateurs analytiques
  renvoient des zéros sur toute erreur (`except Exception`) et
  `outstandingByClass` compte une facture dans chaque classe où l'élève a
  eu une inscription, quel qu'en soit le statut (double comptage).

- **2026-11-23 — CHECKINS-SELF-01 : pointage réservé au personnel et aux bornes. Non
  déployé.** Décision humaine du 2026-11-23 : `POST /school-life/check-ins/` exige
  `school_life:write`. Un élève (pour lui-même) ou un parent (pour son enfant) recevait 200 et
  pouvait ainsi apparaître présent dans la vue en direct du professeur ; il reçoit désormais
  403, sans écriture. Badges, scan QR, séance de l'enseignant et bornes inchangés. Tests :
  2 rouges avant correctif, verts après.

- **2026-11-23 — défauts finance préexistants corrigés (FIN-IDOR-01, FIN-PUT-01,
  FIN-REMIND-01, FIN-EMAIL-01, FIN-KPI-01). Non déployé.** Relevés pendant B2d (entrée
  ci-dessus) : une facture ne peut plus viser l'élève d'un autre établissement ; un `PUT`
  sans échéance ni numéro garde les valeurs existantes au lieu d'un 500 ; les relances ne
  lisent que les liens parent-élève de l'établissement et un échec de notification est
  journalisé et compté sans invalider la transaction ; l'envoi de facture par courriel, qui
  n'envoyait rien en annonçant « envoyée », répond 501 (`payments:write`) et disparaît de
  l'écran ; `outstandingByClass` compte le reste à payer une seule fois, dans la classe de
  l'inscription active. Tests : `test_finance_preexisting_defects.py` (12 rouges avant,
  verts après, PostgreSQL), `InvoiceActions.test.tsx` (2 rouges avant). Reste ouvert
  (B2e) : indicateurs financiers à zéro en cas d'erreur (ANALYTICS-ZERO-01).

- **2026-11-23 — personnel par cycle, lot B2e-1 (indicateurs académiques). Non déployé.**
  Neuf indicateurs (`academic-kpis`, `academic-stats`, `students-at-risk`,
  `operational-kpis`, `attendance-trend`, `grades-distribution`, `dashboard-kpis`,
  `risk-scores`, `risk-scores/summary`), jusque-là refusés à un compte restreint, sont
  calculés sur son seul périmètre (élèves, classes, enseignants affectés à ses classes).
  Comptes non restreints inchangés ; aucune migration ni permission. Tests :
  `test_cycle_scope_analytics.py` (16 tests PostgreSQL, 10 rouges sans le filtrage).
  Défauts relevés, non corrigés : ANALYTICS-MOCK-01 (prévision de trésorerie fictive,
  heures d'enseignants à 0), RISK-SCORES-01 (table de scores jamais alimentée),
  ACADEMIC-STATS-01 (notes comptées dans les anciennes classes) — voir le registre.

- **2026-11-23 — indicateurs indisponibles affichés comme tels (ANALYTICS-ZERO-01,
  lot B2e-2). Non déployé.** Les routes `/analytics/` renvoyaient des zéros sur toute
  erreur et le tableau de bord remplaçait lui aussi chaque échec par des zéros : une panne
  s'affichait « 0 élève, 0 GNF ». Elles répondent désormais 503 « indicateur indisponible »
  (erreur journalisée, aucun détail technique) et les écrans affichent un état
  « indisponible » avec « Réessayer ». L'export ministériel n'écrit plus le texte des
  erreurs SQL dans le fichier remis à l'administration. Le tableau décisionnel n'affiche
  plus de valeurs inventées (score d'efficacité 8,4 par défaut, répartition des risques
  fabriquée) : DECISION-FAKE-01. Reste ouvert : EXPORT-NOOP-01 (boutons d'export sans
  effet). Tests : 14 rouges backend et 3 rouges frontend avant correctif.

- **2026-11-23 — score de maturité recalculé : 68/100, non certifié** (60/100 le
  2026-11-09), même grille, preuves dans `audit/SCORE_MISSION_20261123.md`. Gains : parcours
  E2E (+2), sécurité multi-tenant (+1), fiabilité (+2), frontend (+1), non-régression (+2).
  Inchangés faute de preuve nouvelle : production (19 commits de retard), performance,
  hors ligne sur appareil réel, préparation commerciale. NO-GO national maintenu.

- **2026-11-23 — statistiques d'admission par cycle (lot B2e-3). Non déployé.**
  `GET /admissions/stats/` compte, pour un compte restreint, les seules candidatures dont le
  niveau demandé appartient à ses cycles (Q-E1). Portail de département et e-learning restent
  refusés aux comptes restreints : leur périmètre (département, cours) ne recoupe pas le cycle
  — lot dédié à prévoir avant B3 (CYCLE-PORTAL-GAP-01).

- **2026-11-23 — plus d'indicateur inventé ni de bouton sans effet (lot S1 :
  ANALYTICS-MOCK-01, ACADEMIC-STATS-01, EXPORT-NOOP-01, DECISION-FAKE-01). Non déployé.**
  Retirés : la « prévision de trésorerie (IA) » de l'écran Finances (constantes inventées :
  +2 % de croissance par mois, dépenses = 60 % des recettes sans module de dépenses) et sa
  route serveur codée en dur (retirée) ; le panneau « Aide à la décision » du tableau
  décisionnel (constats fictifs : 25 % d'impayés, −15 % en mathématiques, 98 % d'assiduité
  des enseignants) ; les boutons d'export qui n'exportaient rien. Corrigés : heures des
  enseignants lues dans `teacher_work_hours` (auparavant 0) ; présence des enseignants
  « Non mesuré » (aucune donnée, auparavant 0 % en rouge) ; gamification : nombre réel
  d'élèves badgés, plus de « points » inexistants ; `academic-stats` ne compte plus une note
  dans les anciennes classes de l'élève. Tests : 4 rouges backend et 3 rouges frontend avant.

- **2026-11-23 — portail de département par cycle (CYCLE-PORTAL-GAP-01) et fuite de
  classes corrigée (DEPT-CLASS-IDOR-01). Non déployé.** Un chef de département limité à des
  cycles recevait 403 sur tout son portail ; il voit désormais l'intersection département ∩
  périmètre (17 routes classées). En chemin : le filtre `classroom_id` des pages élèves,
  présences et notes n'était pas vérifié dans le département — tout membre listait n'importe
  quelle classe de l'établissement (présent en production) — et l'e-mail d'alerte n'échappait
  pas les saisies du client. Tests : 9 rouges avant correctif.

- **2026-11-23 — personnel par cycle, lot B3 : écrans adaptés, `cycle_policy_available`
  activé. Non déployé.** Un compte limité à des cycles ne voit plus dans le menu que les
  écrans de son périmètre (accès déduit côté serveur du classement des routes, nouvelle route
  `GET /education/my-scope/`) ; un écran hors périmètre ouvert par son adresse affiche un
  message clair au lieu d'erreurs 403. Comptes non restreints inchangés. L'avertissement
  « filtrage non actif » de Paramètres → Cycles est remplacé par la liste des modules encore
  indisponibles (messagerie en premier à ouvrir, décision Q-B3-2). Parcours E2E 23 : un
  secrétariat limité à un cycle parcourt tout son menu sans aucun refus de l'API.

- **2026-11-24 — messagerie ouverte aux comptes limités à des cycles (Q-B3-2). Non
  déployé.** Un directeur ou un secrétariat limité à des cycles retrouve sa messagerie : il
  écrit à tout le personnel et aux familles de ses cycles (jamais à celles des autres), lit ses
  conversations et les fils WhatsApp de ses élèves. La publication d'annonces reste réservée
  aux comptes non restreints. En chemin, le parcours E2E 23 (B3) avait révélé que le badge des
  messages non lus renvoyait 403 sur chaque écran d'un compte restreint : corrigé dans B3.

- **2026-11-24 — messagerie enseignant : parents retrouvés, liste réservée au personnel
  (TEACHER-RECIPIENTS-STATUS-01). Non déployé.** La liste des destinataires d'un enseignant
  comparait le statut d'inscription en minuscules (stocké en majuscules) : aucun parent n'y
  figurait. Elle ne filtrait pas l'établissement sur les liens parent-élève, et tout compte, élève
  ou parent compris, obtenait la liste de tous les enseignants avec leurs e-mails. Corrigé
  (`users:read`). Tests : 3 rouges avant correctif.

- **2026-11-24 — emploi du temps et enseignants pour les comptes limités à des cycles ;
  liste des enseignants fermée aux familles (TEACHERS-LIST-01). Non déployé.** Une direction ou
  un secrétariat limité à des cycles voit et modifie l'emploi du temps et les affectations des
  classes de ses cycles ; un conflit avec un créneau d'un autre cycle reste refusé, sans en
  révéler le détail. En chemin : `GET /teachers/` était lisible par les élèves et les parents
  (affectations et e-mails des enseignants) : réservé au personnel.

- **2026-11-24 — admissions pour les comptes limités à des cycles. Non déployé.** Un
  secrétariat limité à des cycles voit et traite les candidatures des niveaux de ses cycles ;
  « Inscrire » choisit la classe de l'élève (obligatoire pour lui, facultative sinon) et l'y
  inscrit dans la même opération. En chemin : la fiche d'un élève converti depuis une candidature
  sans e-mail de parent renvoyait une erreur (ADM-CONVERT-EMAIL-01), corrigé.

- **2026-11-25 — site public : la page de chaque établissement est de nouveau accessible
  (PUBLIC-DOMAIN-01). Non déployé.** Sur academy-guineenne.org, `/ecole/<slug>` affichait
  « Établissement introuvable » : le nom d'hôte de la plateforme était pris pour le domaine propre
  d'une école. L'identifiant de l'URL fait désormais toujours foi. Les domaines personnalisés
  restent à durcir (vérification, unicité, TLS) dans un lot dédié.

- **2026-11-25 — site public : durcissement. Non déployé.** La résolution par domaine
  personnalisé est désactivée (une école pouvait revendiquer le domaine d'une autre :
  CUSTOM-DOMAIN-CLAIM-01) ; les chiffres masqués par un établissement ne sont plus publiés par
  l'API (PUBLIC-STATS-01) ; erreurs du profil public journalisées ; annuaire plafonné et sans
  écoles fictives. Audit, architecture et maturité du site public : `docs/public-site/AUDIT.md`.

- **2026-11-25 — annuaires publics, étape 1. Non déployé.** L'annuaire des établissements se
  filtre par région et préfecture (côté serveur) et affiche la localisation ; chaque établissement
  a une page « Formations et implantations » (`/ecole/<slug>/offre` : cycles et niveaux, filières,
  facultés et départements, campus seulement si l'établissement les publie). Aucune migration.

- **2026-11-25 — site public : lien « Formations et implantations » dans le menu des 7 modèles
  d'accueil (`src/lib/publicOffer.ts`). Non déployé.**

- **2026-11-25 — site public : parcours candidat traduit en 5 langues (sous-lot T1). Non
  déployé.** Informations d'admission, candidature, portail d'inscription, suivi, réinscription et
  contact ; sélecteur de langue sur chaque page ; français inchangé. Repéré : la page
  `/contact/:slug` simule l'envoi du message (CONTACT-FAKE-SEND-01, non corrigé dans ce lot).

- **2026-11-25 — site public : la page contact envoie vraiment les messages, et les
  établissements y répondent depuis « Messages reçus ». Non déployé. Migration
  `20261125_0001`.** `/contact/<école>` simulait l'envoi (CONTACT-FAKE-SEND-01) : corrigé. Réponse
  par e-mail au visiteur, historique et statut (envoyée / échec), filtre « Sans réponse » ;
  e-mail et téléphone de contact publics modifiables dans l'éditeur du site (l'e-mail sert
  d'adresse de réponse).

- **2026-11-25 (soir) — production sur `12d26b4`.** Tous les lots notés « Non déployé » ci-dessus
  jusqu'à cette date sont en production : déploiement `adf327a` le matin (cycles : emploi du temps,
  enseignants, admissions ; site public : PUBLIC-DOMAIN-01, durcissement), puis `12d26b4` le soir
  (annuaires, lien « Formations », parcours candidat en 5 langues, page contact et réponses aux
  messages ; migration `20261125_0001`). Statuts du registre des risques mis à jour.

- **2026-11-25 — site public : plus de promesses inventées sur les admissions
  (ADMISSION-EMAIL-PROMISE-01). Non déployé.** La page « Informations d'admission » liste les mêmes
  pièces que le formulaire, n'annonce plus de délai ni de chèque, et renvoie au suivi en ligne au
  lieu de promettre des e-mails qui ne sont pas envoyés ; l'écran de confirmation aussi. L'envoi
  réel d'e-mails d'admission reste à planifier.

- **2026-11-25 — e-mails d'admission réellement envoyés. Non déployé.** Accusé de réception au
  parent ou tuteur (candidature en ligne, réinscription publique ou depuis le portail parent), puis
  e-mail « dossier accepté » ou « dossier refusé » à la décision ; au nom de l'établissement,
  réponse vers son e-mail de contact publié ; tâche ARQ `send_admission_email` tracée dans `jobs`
  (échec = job FAILED) ; une file indisponible n'empêche pas l'enregistrement (journalisée).
  Nécessite le redémarrage du worker au déploiement (fait par `deploy.sh`).

- **2026-11-25 — décision : la RH reste réservée aux comptes non limités à des cycles (option A).
  Non déployé.** Un employé n'est rattaché à aucun cycle et la paie concerne tout
  l'établissement ; Paramètres → Cycles et l'écran RH le disent explicitement (5 langues). Ouvert au
  registre : HR-PERMS-01 (secrétariat et personnel lisent les bulletins de paie et l'IBAN).

- **2026-11-26 — site public : annuaire, page de connexion et inscription d'une école traduits en
  5 langues (sous-lot T2). Non déployé.** Français inchangé. Reste : T3 (modèles d'accueil et
  sections premium), T4 (pages légales).

- **2026-11-26 — site public : les 3 modèles premium et leurs sections traduits en 5 langues
  (sous-lot T3a). Non déployé.** Textes de l'interface seulement : le contenu saisi par chaque
  établissement reste tel quel. Reste : T3b (4 modèles historiques), T4 (pages légales).

- **2026-11-30 — imports CSV sans doublon ni donnée inventée (LOT-01 : IMPORT-DUP-01,
  IMPORT-DOB-01, IMPORT-LIMIT-01, IMPORT-REPLAY-01, JOB-SCOPE-01). Non déployé.** Réimporter un
  fichier recréait chaque élève sous un nouveau matricule : la ligne est désormais refusée et
  expliquée. Sans matricule, un élève de mêmes nom, prénom et date de naissance est refusé (un
  homonyme s'importe en indiquant un matricule). Une date de naissance absente ou invalide n'est
  plus remplacée par 2000-01-01, même avec « ignorer les erreurs ». Un import rejoué n'écrit ses
  lignes qu'une fois ; 5 Mo au plus à la confirmation aussi. Aucune migration ni permission
  ajoutée. Non vérifié : doublons et dates inventées déjà présents en production. Reste : le
  texte de l'écran « l'import s'arrête sur la première erreur » est inexact (les lignes en erreur
  sont ignorées dans tous les cas).

- **2026-12-02 — production sur `874e0575` (depuis `dfe81dd`, 33 commits, #609 à #641).** Tous les
  lots notés « Non déployé » ci-dessus jusqu'à cette date sont en production, ainsi que les
  constats corrigés du registre `docs/public-site/AUDIT.md` (site public, CMS-1a à 1d, réglages
  protégés, exports CSV, consentement, paiements CinetPay, RH, imports, TENANT-CONTEXT-01,
  STAFF-CYCLES-LOCK-01, `tar` 8.0.5). Migrations `20261130_0001` (table `public_page_versions`, RLS
  `ENABLE` + `FORCE`, une politique) et `20261130_0002` (`public_pages.archived_at`), additives.
  Sauvegarde avant déploiement : `infra/backups/predeploy-20261202T1434Z-dfe81dd.dump` (sur le
  VPS). Vérifié après déploiement : `/api/health/ready` `healthy` en `874e0575` (schéma à jour, RLS
  active), site public 200 depuis l'extérieur, 7 conteneurs sains ; seul message d'erreur des
  journaux : l'avertissement connu « (trapped) error reading bcrypt version » (passlib), sans
  effet. Relecture CMS et relance CinetPay restent désactivées par défaut.

- **2026-12-03 — production sur `bde342e2` (depuis `874e0575`, 3 commits : #642 à #644).**
  Dépendances npm : plus aucun avis `npm audit` (20 la veille, dont 19 MODERATE) ; #643 met à
  jour les dépendances vulnérables sans version majeure (typescript-eslint 8.74, overrides
  `glob` 14.0.7 et `postcss-selector-parser` 6.1.6), #644 passe i18next en 26.7.2
  (`initImmediate` → `initAsync`). Ni migration, ni configuration, ni dépendance Python.
  Sauvegarde avant déploiement : `infra/backups/predeploy-20261203T0628Z-874e0575.dump` (sur le
  VPS). Vérifié après déploiement : `/api/health/ready` `healthy` en `bde342e2`, accueil 200
  depuis l'extérieur, bundle servi avec `initAsync` (plus de `initImmediate`), 7 conteneurs
  sains, aucune erreur dans les journaux hors l'avertissement passlib connu. Non vérifié dans un
  navigateur : l'affichage des 5 langues (couvert par la CI).

- **2026-12-07 — P0 Mobile Money : réservation avant l'appel opérateur (plan approuvé le jour même).**
  Les deux points d'initiation (`POST /payments/intent/`, `POST /parents/payments/create/`) passent
  par `app/services/mobile_money_initiation.py` : réservation `payment_initiations` + paiement
  `PENDING` validés avant l'appel HTTP, une seule initiation active par facture (index unique
  partiel), clé d'idempotence, issue inconnue classée `UNCERTAIN` (504, aucune nouvelle initiation),
  refus explicite `FAILED`. Migration additive `20261207_0001` (RLS ENABLE + FORCE). 25 tests sur
  PostgreSQL 16 réel (20 initiations simultanées → 1 appel opérateur, y compris sous rôle
  NOBYPASSRLS ; crash avant/après HTTP ; webhook rejoué et concurrent après délai dépassé). Aucun
  opérateur réel activé : décision distincte (P0-E). Détail :
  `docs/readiness/2026-12-26/P0-MOBILE-MONEY-IDEMPOTENCY-APPROVAL-PLAN.md`.

- **2026-12-07 — production sur `2de4de8a`, `b50bfb7b`, `0d469dfd` puis `97606892` (#698 à #706).**
  Quatre déploiements le même jour, chacun avec l'accord du mainteneur, `deploy/vps/deploy.sh`,
  `pg_dump` et images de retour arrière préalables (`*:rollback-bde342e2`, `*:rollback-2de4de8a`,
  `*:rollback-b50bfb7b`, `*:rollback-0d469dfd`). En production : Mobile Money idempotent (#698, migration additive
  `20261207_0001`, `payment_initiations` en RLS ENABLE + FORCE), pool d'authentification dédié
  (#700, DB-POOL-DEADLOCK-01), `PAYTECH_ENV` (#704, défaut `test` ; aucun établissement de
  production n'a de clé PayTech, aucune initiation enregistrée), quota d'élèves revérifié sous
  verrou transactionnel PostgreSQL (#705), relecture du compte d'une socket temps réel hors boucle
  d'événements, sur le pool d'authentification (#706). Vérifié après le dernier déploiement :
  `/api/health/ready` `healthy` en `97606892`, Alembic `20261207_0001 (head)`, 7 conteneurs
  sains, `PAYTECH_ENV=test` dans l'API, aucune erreur dans les journaux hors l'avertissement
  passlib connu. Preuves REC, charge et restauration :
  `docs/readiness/2026-12-26/WAVE-2026-12-07-REC-EVIDENCE.md`.

- **2026-12-08 — production sur `3851e579` puis `e0e134b9` (#709, #710).**
  Deux déploiements avec l'accord du mainteneur, `deploy/vps/deploy.sh` et `pg_dump` préalable
  (`~/backups/gsp-predeploy-20261208T060918Z`, `~/backups/gsp-predeploy-20261208T080008Z` sur le
  VPS). En production : connecteurs directs Wave (Checkout API, signature `Wave-Signature`) et
  Orange Money (Web Payment, statut relu chez Orange, la notification n'est qu'un déclencheur),
  CinetPay et PayTech conservés (#709) ; garde-fous `WAVE_ENABLED=false` et
  `ORANGE_MONEY_ENV=test` vérifiés dans l'API ; retour du parent après paiement vers
  `/<établissement>/parent/invoices` (#710). Défaut préexistant corrigé par configuration :
  `BACKEND_URL` absent en production rendait les URL de notification des opérateurs
  inatteignables ; `BACKEND_URL` pointe désormais vers `/api-proxy` et les quatre webhooks publics
  répondent 200. Défaut préexistant non corrigé : `https://<domaine>/api/v1/...` renvoie 401
  (nginx `location /api/` retire `/api`) ; le SPA et les opérateurs passent par `/api-proxy`.
  Aucun compte marchand Wave ni Orange Money configuré. Constat du 2026-12-12 : le serveur a
  redémarré vers le 2026-12-09 et les 7 conteneurs sont repartis sains ; sauvegardes locale et
  hors site quotidiennes OK ; les images de retour arrière `*:rollback-*` ne sont plus présentes
  sur l'hôte — un retour arrière passerait par reconstruction depuis git et les dumps ci-dessus.

- **2026-12-09 — GSP-AI-01 : passerelle IA DSIG comme fournisseur exclusif (DEV, plan approuvé le jour même).**
  Constat : `/ai/chat` et `/ai/audit` envoient aujourd'hui messages et données d'établissement à
  Groq, puis à OpenRouter, Gemini ou GLM en repli (fournisseurs externes, dont un hors UE/US) —
  sujet RGPD ouvert pour des données de mineurs. Nouveau mode `AI_PROVIDER_MODE=dsig_only`
  (défaut `external` : comportement inchangé) : seule la passerelle IA DSIG (inférence locale,
  `POST /v1/chat`) est appelée, **aucun client externe n'est construit, aucun repli**. Tout échec
  (indisponible, occupé, quota, clé refusée, délai) donne un message d'erreur explicite ; le prompt
  système et le dernier message ne sont jamais tronqués (données d'audit > 6 000 caractères
  refusées sans appel) ; la clé n'est jamais journalisée. Refus de démarrer si `dsig_only` est
  incomplet (URL, clé de 32+ caractères) ou sans `DSIG_AI_SYNTHETIC_DATA=1` : la passerelle
  n'accepte Gestion Scolaire Pro que sur données synthétiques tant que la **DPIA** n'est pas
  validée. Aucune dépendance ajoutée (`httpx` déjà présent), aucun endpoint, RBAC, RLS ni
  migration modifié. Tests : `backend/tests/test_dsig_gateway_provider.py` (transport simulé).
  **Non activé** en production ni en REC ; activation réelle subordonnée à la qualification OVH
  de la passerelle (étape 2) et à la DPIA. Retour arrière : `AI_PROVIDER_MODE=external`.

- **2026-12-26 — P15, badges scolaires (DEV et démonstration ; production inchangée).**
  Lots L1 à L8 et L6b fusionnés (#885 à #894) : cycle de vie des cartes, impression CR80, badges du
  personnel et des visiteurs, retards, correction auditée, scans hors connexion, vérification,
  notification facultative des parents. Contrôle final, limites et points à connaître avant un
  déploiement : `docs/P15_BADGES_QA.md`. La démonstration contient L1 à L6.

- **2026-12-26 — production sur `649c6495` (badges P15 complets, migrations jusqu'à `20261226_0001`).**
  Interruption d'environ 15 s ; retour arrière par `images-rollback.sh restaurer 93ada99b`.
- **2026-12-26 — P16, absence automatique par badge (DEV, non déployée, désactivée par défaut).**
  Réglage `autoAbsenceFromBadge` : 30 min après la fin d'un cours, l'inscrit qui n'a pas badgé dans la salle est
  marqué absent. Règles et cas exclus : `docs/PERMISSIONS_MATRIX.md`. Aucune migration.
