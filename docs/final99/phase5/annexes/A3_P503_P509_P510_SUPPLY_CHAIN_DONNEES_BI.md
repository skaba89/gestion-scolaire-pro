# P503 / P509 / P510 — Supply chain, données, BI (GSP FINAL99 phase 5)

- **Date** : 2026-12-17 — **SHA** : `d270e3ec` (worktree `/home/ubuntu/gsp-p500`, origin/main)
- **Environnement** : analyse statique uniquement (grep/sed/python sur fichiers, `gh api` GET). Aucune installation, aucun build, aucun test exécuté, aucun accès base/HTTP. `business_check.py` lu (sans le modifier) dans `~/gsp-rec/tools/` car il n'est pas dans le dépôt.

## A. P503 — Supply chain

### Constat
| # | Sujet | Statut | Preuve |
|---|---|---|---|
| A1 | Alertes Dependabot ouvertes | **2 (medium)** : #1 semver 6.x (<6.3.2), #2 semver 7.x (<7.8.6), GHSA-rfgr-cjwv-66j6 / CVE-2026-137201, ReDoS sur l'analyse de *plages* de versions, CVSS 6.2, publiée le 2026-12-15 | `gh api .../dependabot/alerts` (scope `runtime`, relation `transitive`) ; `gh api /advisories/GHSA-rfgr-cjwv-66j6` |
| A2 | Chaînes semver 6.3.1 (6 copies) | `vite-plugin-pwa` (dependencies) › `workbox-build` › `@babel/core` / `@babel/preset-env` › helpers babel › semver ; + `eslint-plugin-import` (dev) | analyse de `package-lock.json` (lockfileVersion 3) par python |
| A3 | Chaîne semver 7.7.4 (racine) | `@capacitor/cli` (dependencies) ; `typescript-eslint`, `@vitest/coverage-v8` › `make-dir` (dev) | idem |
| A4 | Impact runtime | **Outillage de build/CLI uniquement** : aucun `import semver` dans `src/`, `server.mjs`, `scripts/` (grep vide) ; babel/workbox s'exécutent au build Vite, `@capacitor/cli` sur poste dev. Rien n'est servi au navigateur, rien côté API. Dependabot classe « runtime » car `vite-plugin-pwa` et `@capacitor/cli` sont en `dependencies` et non `devDependencies`. Exploitation = plage de version hostile passée à ces outils : improbable. | grep ; `package.json` |
| A5 | Correction minimale | **Aucun override nécessaire** : les plages déclarées (`^6.3.1`, `^7.5.3`, `^7.6.3`, `^7.7.3`) admettent déjà 6.3.2 et 7.8.6 → rafraîchir le lockfile (`npm update semver --package-lock-only --legacy-peer-deps`). Override seulement si le rafraîchissement échoue. **Non exécuté** (changement de dépendance = changement important). | `package-lock.json` (dépendances des paquets) |
| A6 | Gate npm audit en CI | Seuil HIGH/CRITICAL → ces 2 *medium* ne bloquent pas (normal). | `.github/workflows/ci.yml:651-683` |
| A7 | Python : épinglage | **Non épinglé** : 38 lignes en plages (`fastapi>=0.139.0,<0.140.0`, `weasyprint>=62.0,<71.0`…), pas de `==`, pas de hashes, aucun lockfile/constraints (`find` : seul `bun.lock`). Le build de l'image résout au moment du build → deux builds du même SHA peuvent différer. | `backend/requirements.txt` |
| A8 | Python : hygiène | `stripe>=8.0.0,<9.0.0` présent et importé (`app/services/saas_billing_service.py`, `core/billing.py`…) malgré la règle « pas de Stripe » ; `pytest`, `pytest-asyncio`, `pytest-cov` dans les dépendances de prod ; `prometheus-client` en double. | `backend/requirements.txt` ; grep `stripe` |
| A9 | Images de base | Frontend final `fholzer/nginx-brotli@sha256:139a…` (**digest**) ; MinIO `cgr.dev/chainguard/minio@sha256:ae73…` (**digest**). **Par tag seulement** : `node:22-slim` (Dockerfile:5), `python:3.11-slim` (backend/Dockerfile:3 et :14), `postgres:16-alpine`, `redis:7-alpine`, `prodrigestivill/postgres-backup-local:16-alpine` (docker-compose.yml:3,20,184). | `grep FROM`, `grep image:` |
| A10 | Actions GitHub | Majoritairement par tag (`actions/checkout@v4`, `anchore/sbom-action@v0`, `trivy-action@0.35.0`) ; une seule par SHA (`trivy-action@57a97c7…` dans image-scan.yml). | `grep uses:` |
| A11 | SBOM | Généré (SPDX, `anchore/sbom-action@v0`) **uniquement dans `build-images.yml`, devenu manuel et inactif** (registre Azure supprimé). La prod VPS construit ses images localement (`deploy/vps/deploy.sh:10`) : **aucun SBOM pour ce qui tourne en prod**. `image-scan.yml` (PR/push/hebdo) fait Trivy avec `exit-code: "0"` (non bloquant), sans SBOM. | `.github/workflows/build-images.yml:28-35,187-192,275-280` ; `image-scan.yml:13-35,95-124` |
| A12 | Reproductibilité npm | `npm ci --legacy-peer-deps` dans Dockerfile:23 et ci.yml ; `package-lock.json` v3 présent. Un second lockfile `bun.lock` (v1) coexiste, sans `semver` résolu (grep = 0) → probablement obsolète, source de confusion. | Dockerfile ; `bun.lock` |
| A13 | RELEASE_SHA | Backend : `ARG/ENV RELEASE_SHA` (backend/Dockerfile:50-51), exposé par `/health*` (main.py:828,859) et vérifié par deploy.sh (curl final). **Frontend (Dockerfile de prod) : pas d'ARG RELEASE_SHA** → l'argument passé par `deploy.sh` est ignoré ; seule `Dockerfile.appservice` (inactif) le porte. Version du frontend servi non traçable. | `grep RELEASE_SHA` |

### Méthode SBOM proposée (non exécutée)
- npm : `npm sbom --sbom-format cyclonedx --package-lock-only --omit dev > sbom-frontend.cdx.json` (intégré à npm ≥ 9.5, Node 22 de `.nvmrc` ; lit le lockfile, aucune installation).
- Python : en CI uniquement (installation requise) : `pip install cyclonedx-bom` puis `cyclonedx-py requirements backend/requirements.txt` — valable seulement si les versions sont épinglées (A7) ; sinon SBOM de l'image : `syft <image> -o cyclonedx-json` / `anchore/sbom-action` (épinglé par SHA) ajouté à `image-scan.yml`, qui construit déjà les images.
- Prod VPS : produire le SBOM de l'image réellement construite par `deploy.sh` (syft sur l'image locale) et l'archiver avec le RELEASE_SHA — **nécessite une commande docker sur le VPS : décision propriétaire**.

## B. P509 — Intégrité, audit, doublons, import, qualité

### Constat
| # | Sujet | Statut | Preuve |
|---|---|---|---|
| B1 | NUMERIC exact | 17 colonnes monétaires → `NUMERIC(14,2)` avec contrôle ligne à ligne (échec = rollback). Notes/coefficients restent `Float` (`grade.py:20-22`, `assessment.py:16,19`) : acceptable (pas de l'argent). Schémas API en `float` (`schemas/payment.py:19,73`) et KPI convertis en `float()` → exactitude perdue à la frontière JSON (sans effet pratique en GNF entier). | `alembic/versions/20261214_0004_exact_money_amounts.py` |
| B2 | CHECK métier | **Aucun CHECK sur montants des tables historiques** : pas de `payments.amount > 0`, `invoices.paid_amount BETWEEN 0 AND total_amount`, `grades.score BETWEEN 0 AND max_score`, `max_score > 0`, ni liste fermée pour `attendance.status` / `enrollments.status` (String libre). Seule `payment_initiations` a `amount > 0`. Validation uniquement Pydantic (`gt=0`). Déjà prouvé en base jetable par F16 : `UPDATE invoices SET paid_amount=9999` accepté. | grep `CheckConstraint`/`CHECK` ; `DATA_QUALITY_REPORT.md` §2 |
| B3 | UNIQUE | `students (tenant_id, registration_number)` ✓ ; `payments.reference` et `invoices.invoice_number` **uniques globalement** (pas par tenant) ; idempotence `(tenant_id,user_id,key)` ✓ ; `payment_initiations` : 1 initiation active par facture ✓. Pas d'unicité « une inscription ACTIVE par élève et par année ». | `models/student.py:27`, `payment.py:38,64`, `idempotency_key.py:25`, `payment_initiation.py:22-35` |
| B4 | FK | Présentes et prouvées (F16). `payments.student_id` / `invoices.student_id` en `ON DELETE CASCADE` : protégé côté appli (`StudentHasProtectedHistory` → 409, `students.py:671-676`) mais pas en base. `audit_logs.tenant_id` en CASCADE. | `models/payment.py:29,62` |
| B5 | `paid_amount` dénormalisé | Mis à jour à ≥5 endroits (`crud/payment.py:59`, `payments.py:504,670`, `parents.py:1059`, `family_account.py:168`) ; aucun trigger ni contrôle de rapprochement automatique. | grep |
| B6 | Audit trail | Table `audit_logs` (qui, action, ressource, détails JSON, IP, UA) via `log_audit` (échec journalisé + Sentry, `utils/audit.py`). Tracé : paiements (REGISTER/REVERSE/INITIATE/EXPORT), factures CRUD, imports, tenants, users, RGPD, saisie de notes/présences **en masse**. **Non tracé** : modification/suppression d'une **note** (`grades.py:455,520`), d'une **présence** (`attendance.py:544,608`), modification/suppression d'**élève** (`students.py:617-656`). | `grep log_audit(` par fichier |
| B7 | Inviolabilité de l'audit | `platform_audit_logs` : append-only (REVOKE hors SELECT/INSERT, migration 20261011_0001:36-52). `audit_logs` (tenant) : **pas** de REVOKE ; le script de rôle accorde `SELECT, INSERT, UPDATE, DELETE ON ALL TABLES` à l'appli (`infra/azure/sql/create_app_role.sql:91,104`) ; provisioning VPS réel **non vérifié**. Pas de politique de rétention (F16 backlog §5.3). | migrations, sql |
| B8 | Historisation | Seulement `public_page_versions` et colonnes `revision` (cycles, UE, sessions). Pas d'historique des notes, factures, statuts élèves. | grep `tablename` |
| B9 | Doublons élèves | Import : rejet par matricule **et** identité (prénom, nom, date de naissance ; casse/espaces ignorés, accents **non**) (`services/student_import.py:171-177,209-253`). Création manuelle (`students.py:601`) : **aucune** détection d'identité, seulement l'unicité du matricule. | lecture |
| B10 | Doublons paiements | Clé d'idempotence + `reference` unique ; pas de détection « même élève, même montant, même jour, même moyen » pour la saisie manuelle sans clé. | idem |
| B11 | Import sécurisé | CSV seul, 5 Mo max (`imports.py:91-101`), même lecture aperçu/confirmation, `require_permission` + `require_plan`, `resolve_current_tenant_id` en confirmation (221, 487, 676), date de naissance jamais inventée, e-mails validés, traitement asynchrone ARQ, audit IMPORT_*. **Écarts** : pas de plafond de lignes ni de `limiter` ; **le quota `max_students` n'est pas appliqué à l'import** (middleware sur préfixe `/api/v1/students` seulement, `quota.py:43-46,132-135` ; route `/api/v1/import/...` ; `enforce_student_quota` appelé seulement `students.py:601`) — statique, à confirmer par test ; e-mail d'alerte construit en HTML avec `filename` et nom d'établissement **non échappés** (`imports.py:76-83`). | lecture |
| B12 | `business_check.py` (« 20 contrôles ») | **Hors dépôt** (`~/gsp-rec/tools/`, 76 lignes). 20 = 8 connexions de rôles + 12 contrôles API : isolation des factures entre tenants, X-Tenant-ID falsifié, MAJ/paiement inter-tenant refusés, reçu, export interdit à l'enseignant, parent limité à son enfant, liste élèves, écriture + rejeu idempotent. Ce sont des **contrôles de sécurité/fonctionnels**, **pas des indicateurs de qualité de données** (aucun doublon, aucun rapprochement, aucun contrôle de cohérence). | lecture du fichier |

## C. P510 — KPI BI

Fichier principal : `backend/app/api/v1/endpoints/core/analytics.py` (préfixe `/api/v1/analytics`). Toutes les routes : `require_permission("analytics:read")` + `resolve_current_tenant_id` + périmètre par cycle (`student_scope_and`).

| KPI | Endpoint → requête source | Page | Test avec valeur attendue | Rapprochement SQL indépendant ? |
|---|---|---|---|---|
| Effectif actif | `/dashboard-kpis/` analytics.py:726 (`students.status='ACTIVE'`) ; `/ministry-kpis/` :818 | admin, ministère | test_cycle_scope_finance.py:853-858 (avant/après) | Non |
| Inscrits | `/academic-kpis/` :256 (`DISTINCT enrollments` actifs) | dashboard | test_cycle_scope_analytics.py:148-156 | Non |
| Réussite | `/academic-kpis/` :238-243 — **par note** (`score >= max/2`), non pondéré, pas par élève ; `passingStudents` compte en fait des notes | dashboard | idem (valeurs codées en dur) | Non |
| Moyenne | `/academic-kpis/` :241 (`NULLIF`) ; `/dashboard-kpis/` :759 et `/ministry-kpis/` :826 **sans `NULLIF`** | dashboard | test_no_fake_indicators.py:139-148 | Non |
| Absentéisme / présence | `/operational-kpis/` :504 ; `/attendance-trend/` :643 ; `/dashboard-kpis/` :750 (30 j) ; `/home/` dashboard_home.py:104 (jour J) — `LATE`/`EXCUSED` comptés comme non présents | Analytics, accueil | test_cycle_scope_analytics.py:190-202 | Non |
| Abandon | `/operational-kpis/` :514 compte `enrollments.status='DROPPED'` | dashboard | aucun sur la valeur | — |
| Facturé | `/financial-kpis/` :101-107 ; `/dashboard-kpis/` :737 ; `/home/` dashboard_home.py:79-88 ; `/revenue-trend/` :190 | FinanceDashboard, DecisionDashboard | test_cycle_scope_finance.py:807-816,825-832 | Non |
| Recouvré | `SUM(invoices.paid_amount)` (financial-kpis, dashboard-kpis, ministry) **vs** `SUM(payments.amount) COMPLETED` (`/payments/overview/` payments.py:200-206 ; `/home/` collectedByMonth dashboard_home.py:95-100) | idem | idem | **Non : deux sources jamais comparées** |
| Impayés | `/financial-kpis/` (`REMAINING_SQL` borné, exclut DRAFT/CANCELLED) ; `/dashboard-kpis/` total−payé non borné (peut être réduit par un trop-perçu) ; `/payments/overview/` payments.py:190-199 exclut PAID/CANCELLED **mais inclut DRAFT** ; `/debt-aging/` :570 | idem | test_cycle_scope_finance.py:477-483,839 | Non |
| Trésorerie | **Inexistante** (aucun module dépenses ; ancienne prévision inventée retirée, FinanceDashboard.tsx:90-93) | — | test_no_fake_indicators.py:65 | — |

Les tests (PostgreSQL en CI, job `backend-tests`, ci.yml:446-610) vérifient le périmètre et des valeurs **codées en dur** sur des données de test ; **aucun ne compare un KPI à une requête SQL de référence indépendante** ni deux KPI entre eux.

### Script de rapprochement proposé (recette, lecture seule, tenant fictif — NON exécuté, NON écrit dans le dépôt)
Principe : (1) requêtes de référence en `BEGIN READ ONLY` avec le rôle runtime de recette (RLS active, `SET LOCAL app.current_tenant_id`) ; (2) mêmes KPI lus par l'API avec un compte admin de recette ; (3) écart > 0,01 → FAIL. Contrôles d'intégrité (I*) : 0 ligne attendue.
```sql
-- kpi_reference.sql  (psql -v tid=<uuid tenant fictif> -f kpi_reference.sql)
BEGIN READ ONLY; SET LOCAL app.current_tenant_id = :'tid';
SELECT 'R_students_active' k, COUNT(*)::numeric v FROM students WHERE tenant_id=:'tid' AND status='ACTIVE'
UNION ALL SELECT 'R_invoiced', COALESCE(SUM(total_amount),0) FROM invoices WHERE tenant_id=:'tid' AND status NOT IN ('DRAFT','CANCELLED')
UNION ALL SELECT 'R_collected_payments', COALESCE(SUM(p.amount),0) FROM payments p JOIN invoices i ON i.id=p.invoice_id
  WHERE p.tenant_id=:'tid' AND p.status='COMPLETED' AND i.status NOT IN ('DRAFT','CANCELLED')
UNION ALL SELECT 'R_outstanding', COALESCE(SUM(GREATEST(total_amount-COALESCE(paid_amount,0),0)),0) FROM invoices
  WHERE tenant_id=:'tid' AND status NOT IN ('DRAFT','CANCELLED','PAID')
UNION ALL SELECT 'R_attendance_rate_30d', ROUND(100.0*COUNT(*) FILTER (WHERE status='PRESENT')/NULLIF(COUNT(*),0),2)
  FROM attendance WHERE tenant_id=:'tid' AND date >= CURRENT_DATE-30
UNION ALL SELECT 'R_success_rate_students', ROUND(100.0*COUNT(*) FILTER (WHERE m>=10)/NULLIF(COUNT(*),0),2) FROM
  (SELECT student_id, SUM(score*20.0/NULLIF(max_score,0)*COALESCE(coefficient,1))/NULLIF(SUM(COALESCE(coefficient,1)),0) m
   FROM grades WHERE tenant_id=:'tid' GROUP BY student_id) s;
-- Intégrité (0 ligne attendue)
SELECT 'I1_paid_vs_payments' c, i.id, i.paid_amount, COALESCE(SUM(p.amount) FILTER (WHERE p.status='COMPLETED'),0) s
  FROM invoices i LEFT JOIN payments p ON p.invoice_id=i.id WHERE i.tenant_id=:'tid'
  GROUP BY i.id HAVING COALESCE(i.paid_amount,0) <> COALESCE(SUM(p.amount) FILTER (WHERE p.status='COMPLETED'),0);
SELECT 'I2_overpaid_or_negative', id FROM invoices WHERE tenant_id=:'tid' AND (paid_amount<0 OR paid_amount>total_amount OR total_amount<=0);
SELECT 'I3_payment_nonpositive', id FROM payments WHERE tenant_id=:'tid' AND amount<=0;
SELECT 'I4_completed_without_invoice', id FROM payments WHERE tenant_id=:'tid' AND status='COMPLETED' AND invoice_id IS NULL;
SELECT 'I5_student_identity_dup', lower(btrim(first_name)), lower(btrim(last_name)), date_of_birth, COUNT(*)
  FROM students WHERE tenant_id=:'tid' GROUP BY 2,3,4 HAVING COUNT(*)>1;
SELECT 'I6_payment_probable_dup', student_id, amount, payment_date, payment_method, COUNT(*) FROM payments
  WHERE tenant_id=:'tid' AND status='COMPLETED' GROUP BY 2,3,4,5 HAVING COUNT(*)>1;
SELECT 'I7_grade_out_of_bounds', id FROM grades WHERE tenant_id=:'tid' AND (max_score<=0 OR score<0 OR score>max_score);
SELECT 'I8_multi_active_enrollment', student_id, academic_year_id, COUNT(*) FROM enrollments
  WHERE tenant_id=:'tid' AND UPPER(status)='ACTIVE' GROUP BY 2,3 HAVING COUNT(*)>1;
SELECT 'I9_status_vocab', 'attendance', status, COUNT(*) FROM attendance WHERE tenant_id=:'tid' GROUP BY status
  UNION ALL SELECT 'I9_status_vocab','enrollments', status, COUNT(*) FROM enrollments WHERE tenant_id=:'tid' GROUP BY status;
ROLLBACK;
```
Côté API (Python, `tools/kpi_reconcile.py` en recette, réutilisant `rec_api.call/login`) : lire `/analytics/dashboard-kpis/`, `/analytics/financial-kpis/`, `/payments/overview/`, `/analytics/debt-aging/`, `/analytics/home/`, `/analytics/academic-kpis/` puis comparer : `totalStudents↔R_students_active` ; `totalRevenue` (×2) et `finance.invoiced` ↔ `R_invoiced` ; `paidRevenue` et `received_amount` ↔ `R_collected_payments` ; `pendingRevenue`, `outstanding_amount`, `Σ debt-aging.amount`, `finance.outstanding` ↔ `R_outstanding` ; `attendanceRate` ↔ `R_attendance_rate_30d` ; `overallSuccessRate` affiché à côté de `R_success_rate_students` (écart **attendu** = différence de définition, à documenter). Sortie JSON + code 1 si écart, à archiver comme `business_check.json`. GET uniquement ; aucune écriture.

## Écarts classés
**P0** : aucun.

**P1**
1. **KPI « taux d'abandon » structurellement à 0** : compte `enrollments.status='DROPPED'` (analytics.py:514) alors que l'appli écrit `WITHDRAWN` (aliases.py:134) et que le statut élève est `DROPPED_OUT` (student.py:19). Statique, à confirmer par I9.
2. **Impayés incohérents entre écrans** : `/payments/overview/` inclut les factures DRAFT, `/dashboard-kpis/` n'est pas borné, `/financial-kpis/` exclut DRAFT et borne → 3 valeurs possibles pour « impayés ».
3. **Recouvré calculé sur deux sources** (`invoices.paid_amount` vs `SUM(payments COMPLETED)`) sans rapprochement ; `paid_amount` mis à jour à 5 endroits, aucun CHECK en base (B2, B5).
4. **Notes, présences et élèves modifiés/supprimés sans trace d'audit** ni historique (B6, B8) — données de mineurs à fort enjeu (bulletins).
5. **Aucun SBOM pour la prod** et dépendances Python non épinglées : la prod n'est pas reproductible ni inventoriable (A7, A11).

**P2**
6. Semver ReDoS (2 alertes medium, outillage de build seulement) — rafraîchissement du lockfile, sans override (A5).
7. Import élèves hors quota `max_students` ; pas de plafond de lignes ni de rate-limit ; HTML de l'e-mail d'alerte non échappé (B11).
8. `audit_logs` modifiable par le rôle applicatif (selon le script de rôle) et sans rétention (B7).
9. Division par zéro possible (`/dashboard-kpis/` :759, `/ministry-kpis/` :826) si `max_score=0` → indicateur 503.
10. « Taux de réussite » = part de notes ≥ moyenne, non pondérée, libellé `passingStudents` trompeur.
11. Images `python:3.11-slim`, `node:22-slim`, `postgres`, `redis`, backup par tag ; actions GitHub par tag ; Trivy non bloquant.
12. Frontend sans RELEASE_SHA ; `bun.lock` obsolète ; `stripe` et `pytest*` dans `requirements.txt` de prod ; références `payments.reference`/`invoice_number` uniques globalement.
13. Doublons d'élèves non détectés à la création manuelle ; accents ignorés dans la détection de l'import.

## Corrections proposées (aucune appliquée)
| Lot | Fichiers | Risque | Tests | Type |
|---|---|---|---|---|
| C1 semver | `package-lock.json` (rafraîchissement seul) | faible (build seulement) | CI frontend + build + `npm audit` | dépendances → **plan à valider** |
| C2 abandon | `analytics.py:514` → `status IN ('WITHDRAWN')` (+ définition validée) | faible | test PG : inscription retirée → `dropoutCount=1` | contrat KPI → **plan** |
| C3 impayés unifiés | un seul `OUTSTANDING_SQL` partagé (analytics, dashboard-kpis, payments overview, home) | moyen (chiffres affichés changent) | test croisé : 4 endpoints = même valeur sur jeu avec DRAFT + trop-perçu | finance → **plan** |
| C4 rapprochement | `tools/kpi_reconcile.py` + `kpi_reference.sql` (recette) ; test pytest PG « KPI = SQL de référence » | nul (lecture seule) | exécution sur recette fictive | outillage (petit) |
| C5 CHECK | nouvelle migration `NOT VALID` puis `VALIDATE` après I1–I3/I7 = 0 en prod : `amount>0`, `paid_amount BETWEEN 0 AND total_amount`, `max_score>0`, statuts fermés | moyen (écritures refusées) | migration up/down, tests existants | migration → **plan + accord prod** |
| C6 audit | `log_audit` sur PUT/DELETE note, présence, élève (valeur avant/après, sans PII superflue) ; REVOKE UPDATE/DELETE sur `audit_logs` | faible / moyen | tests : action → 1 ligne d'audit ; UPDATE refusé au rôle app | sécurité/RLS → **plan** |
| C7 quota import | appeler `enforce_student_quota` (par lot) dans `run_student_import` ; plafond de lignes ; `html.escape` dans l'alerte | faible | test 429 à l'import au-delà du quota | **plan** (>1 fichier, comportement) |
| C8 supply chain | lock Python (`pip-compile --generate-hashes` → `requirements.lock`), digests des images, actions par SHA, SBOM dans `image-scan.yml`, `ARG RELEASE_SHA` dans le Dockerfile frontend, retrait de `bun.lock` | moyen | CI complète + build | CI/Docker/deps → **plan** |

## Décisions humaines requises
1. Définitions officielles : abandon (WITHDRAWN ? élève DROPPED_OUT ?), réussite (par élève, moyenne pondérée ≥ 10 ?), présence (LATE = présent ?), impayés (DRAFT inclus ?).
2. Source de vérité du « recouvré » : `payments` (recommandé) ou `invoices.paid_amount`.
3. Autoriser une lecture des contrôles I1–I9 sur la **production** (lecture seule) avant de poser des CHECK.
4. Durée de rétention de `audit_logs` et caractère append-only (aspect juridique : au propriétaire).
5. Stripe : retirer la dépendance ou documenter une exception (billing SaaS).
6. SBOM sur le VPS (commande docker sur l'hôte partagé) : accord explicite.

## Limites
- Tout est **statique** : aucun KPI, contrôle ou SBOM n'a été exécuté ; les écarts P1-1, P2-7, P2-9 sont déduits du code et marqués « à confirmer par test ».
- Provisioning réel des droits du rôle `schoolflow_app` sur le VPS non vérifié (seul le script Azure a été lu).
- `business_check.py` lu dans `~/gsp-rec` (hors dépôt) ; `rec_api.py` (identifiants) volontairement non lu.
- Chaînes npm résolues par algorithme de résolution Node reproduit en Python sur le lockfile (pas `npm ls`).
