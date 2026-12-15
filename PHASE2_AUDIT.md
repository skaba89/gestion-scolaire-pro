# FINAL99 Phase 2 — Audit initial (preuves réelles)

Date de l'audit : 2026-12-15 (session Claude Code, exécution depuis un conteneur cloud éphémère — aucun accès SSH/VPS OVH, aucun accès production/recette distant).

## 0. Méthode

Toutes les affirmations ci-dessous sont adossées à une commande réellement exécutée dans cette session (PostgreSQL 16 et Redis locaux démarrés dans le conteneur, dépendances backend/frontend installées, `gh api` interrogé en direct). Rien n'est recopié tel quel depuis le brief sans revérification.

## 1. État GitHub réel (revérifié, pas supposé)

- `main` HEAD réel : `8fe22a2c1a105370a809d50be516f69addedde13` — PR **#783** "feat(ui): style de la production modernisé ; pages Badges et Carrières corrigées", mergée 2026-12-15T08:53Z.
- PR ouvertes : **0** (confirmé via `gh api .../pulls?state=open`).
- 15 dernières PR fermées cohérentes avec le brief (#764…#783), y compris la consolidation #779 ("regroupe #764, #767–#770, #772, #774–#776, #780 et #781").
- **99 branches distantes non-`main`** recensées. Comparées une à une à `main` via l'API `compare` : 95 affichent `ahead_by > 0`. Un échantillon de noms correspond exactement aux PR déjà intégrées via la consolidation #779 (squash-merge → le commit de la branche d'origine diffère du commit de squash sur `main`, d'où un `ahead_by` non nul même quand le contenu est déjà fusionné). **Aucune branche n'a été identifiée avec certitude comme du travail actif non soumis d'un autre agent (Codex/Cursor)** dans le temps imparti à cet audit — c'est une dette de ménage Git (branches à supprimer), pas un signal de conflit confirmé. Un contrôle plus fin (diff de contenu, pas seulement `ahead_by`) reste à faire avant suppression de masse.

## 2. CI sur `main` — **ROUGE**, cause root-causée

Contrairement à l'état documenté ("PR #783 fusionnée avec 6/6 contrôles CI réussis"), le run CI le plus récent sur `main` (`8fe22a2c`, run `49501874752`) est **en échec** :

| Job | Résultat |
|---|---|
| Backend | ✅ success |
| Backend Tests (PostgreSQL) | ✅ success |
| Browser Smoke (Playwright) | ✅ success |
| Security Scan | ✅ success |
| Frontend | ✅ success |
| **E2E Journeys (real stack)** | ❌ **failure** |

Seul **un** test échoue, sur 70 exécutés : `tests/e2e/journeys/08-early-warnings.spec.ts:12` ("Alertes précoces — direction scolaire"), avec `Error: locator.click: Test timeout of 60000ms exceeded` sur :
```
locator('aside nav').locator('a[data-nav-area]').filter({ hasText: /^(Étudiants|Élèves)$/ }).first()
```

**Root cause tracée (analyse statique du diff de #783, pas encore reproduite en direct)** : ce commit introduit à la fois le nouvel attribut `data-nav-area` (`SidebarLink.tsx`), le nouveau helper `openMenuArea()` (`tests/e2e/journeys/helpers.ts`) et son unique appelant (`08-early-warnings.spec.ts`). La rubrique « Étudiants » a 2 groupes / 9 pages (`src/components/layouts/AdminLayout.tsx` lignes ~167-194) — en mode normal (non réduit à l'icône), elle est donc rendue comme un `<button data-nav-area>` dépliable, **pas** comme un `<a data-nav-area>`. Le helper devrait alors utiliser sa branche `button`, ce qui fonctionne. Mais `SidebarLink.tsx` masque le texte du libellé quand le menu est réduit (`{!rail && <span>{label}</span>}`) : si l'état `collapsed` persisté dans le `storageState` Playwright réutilisé (`stateFile('admin')`) force le mode réduit, un lien `<a data-nav-area>` sans texte existe mais ne matche jamais `hasText`, et le helper reste bloqué en attente indéfiniment (c'est exactement le symptôme observé). Les autres parcours ("recette" — 65+54+30+… entrées de menu, 0 défaut) ne sont pas affectés car `collectMenuLinks` (même commit) a été réécrit pour lire `data-nav-area` par évaluation DOM directe, indépendamment du texte visible — seul `openMenuArea` dépend du texte.

**Mise à jour — reproduction live effectuée, hypothèse INFIRMÉE.** Stack réelle montée dans ce conteneur (PostgreSQL 16 + Redis locaux, rôle applicatif `e2e_app` NOBYPASSRLS, migrations + `scripts/ci/seed_e2e.py` + `scripts/seed_universite_la_source.py` exécutés à l'identique de la CI, API/worker démarrés, frontend via `webServer` de `playwright.journeys.config.ts`), puis :

```
npx playwright test -c playwright.journeys.config.ts tests/e2e/journeys/08-early-warnings.spec.ts --trace on
→ 2 passed (2.4m)
```

Le test passe systématiquement en local, y compris sur l'état `storageState` réel produit par `global-setup.ts` (donc l'état `collapsed`/`rail` réel de la fixture `admin`, pas une supposition). L'hypothèse de lecture statique (menu réduit masquant le libellé) **ne se vérifie pas en conditions réelles** — soit l'état persisté n'est en fait jamais `collapsed` pour ce fixture, soit un autre facteur explique l'échec CI.

Fait notable pendant la reproduction : `global-setup.ts` affiche des pauses de limitation de connexion (« Limite de connexion : pause de 50 s / 4 s / 1 s / 49 s / 4 s », ~108 s cumulées) avant même de lancer les tests — un mécanisme de throttling au login, déjà présent dans le code, qui ralentit fortement la phase de pré-authentification. C'est une piste plus probable pour expliquer le `Test timeout of 60000ms exceeded` observé en CI : si ce throttling se déclenche différemment sous la charge/latence d'un runner GitHub Actions (connexions concurrentes du job, autre timing réseau), le clic ciblé par `openMenuArea` peut survenir après que le budget de 60 s du test soit déjà en grande partie consommé ailleurs — un **flake lié au timing**, pas un défaut de logique introduit par #783. Ceci reste aussi une hypothèse (le throttling n'a pas été observé déclenché pendant une exécution qui échoue), mais elle est mieux corroborée que la précédente : la piste `rail`/`data-nav-area` est écartée faute de reproduction, celle-ci est cohérente avec le code existant et le symptôme (timeout, pas erreur de sélecteur).

**Aucun correctif poussé** : on ne corrige pas un bug qu'on n'a pas reproduit en échec. Conformément à la règle CI du brief (lire les logs → identifier la cause → corriger → rejouer), l'étape suivante correcte est de relancer une fois le job CI réel sur `main` sans aucun changement de code pour vérifier si l'échec est reproductible à l'identique (flake) ou constant.

**Bloqué (accès GitHub) :** tentative de relance directe du job échoué via `gh api -X POST .../actions/jobs/152394099426/rerun` → `403 Resource not accessible by integration` — même limitation déjà rencontrée pour `workflow_dispatch` : l'intégration GitHub de cette session ne peut pas déclencher de ré-exécution de workflow. Il faut qu'un humain relance ce job (bouton « Re-run failed jobs » sur le run `49501874752`, job « E2E Journeys (real stack) ») pour trancher flake vs. échec constant. Si confirmé comme flake de timing, le correctif approprié serait d'augmenter la marge de `openMenuArea`/le timeout de ce spec ou de fiabiliser l'attente du throttling de login côté E2E — pas de toucher à `SidebarLink.tsx` ou à la logique `rail`, qui n'est pas mise en cause par cette reproduction.

## 3. F01 — Migrations financières (vérifié réellement, PostgreSQL 16 local)

- `alembic upgrade head` exécuté avec succès de bout en bout sur une base PostgreSQL 16 jetable, jusqu'à `20261214_0004` inclus (la chaîne complète documentée : `20261213_0002`, `20261214_0002`, `20261214_0003`, `20261214_0004`).
- **Downgrade réel testé** sur `20261214_0004` ("Montants : double precision → NUMERIC(14,2)") : `alembic downgrade -1` repasse bien `invoices.total_amount` en `double precision`, puis `alembic upgrade head` restaure `NUMERIC(14,2)` — réversibilité confirmée pour cette migration.
- Schéma post-migration vérifié par requête SQL directe : tous les montants financiers (`fees.amount`, `invoices.*`, `payments.amount`, `payment_schedules.amount`, `payment_initiations.amount`, `payslips.*`, `employment_contracts.gross_monthly_salary`, etc.) sont bien `NUMERIC(14,2)` — 23 colonnes recensées.
- RLS vérifiée réellement activée **et forcée** (`relrowsecurity` + `relforcerowsecurity` = `t`) sur `invoices`, `payments`, `payment_schedules`, `grades`, `students`, `notifications`.
- Non vérifié dans cette session : compatibilité applicative complète (ancien binaire API contre nouveau schéma), verrouillage de table sous charge concurrente, procédure de migration OVH (hors scope — pas d'accès VPS).

## 4. F05 — Dette TypeScript (vérifié réellement)

```
npm run type-check
✓ TypeScript: 119 errors, baseline 119 — no new error.
```
Confirme le chiffre historique de la PR #778 : **119 erreurs, inchangé**, via le mécanisme de ratchet déjà en place (`scripts/check-ts-baseline.mjs`, `ts-baseline.json`) qui empêche toute régression. Aucune réduction effectuée dans cette session (hors scope du temps imparti) ; le dispositif anti-régression existant est sain et fonctionne tel que conçu.

## 5. F14/F17 — Audit de sécurité des dépendances (vérifié réellement)

- `npm audit --audit-level=high` (deps + devDeps) : **0 vulnérabilité**.
- `pip-audit -r backend/requirements.txt` : **0 vulnérabilité connue**.
- Le job CI "Security Scan" est actuellement **vert** sur `main`.

## 6. F17 — Inventaire réel des workflows GitHub Actions

16 workflows recensés (`.github/workflows/`) : `ci.yml`, `build-images.yml`, `deploy-azure.yml` (Container Apps), `deploy-appservice.yml` (App Service par digest — confirme que les deux cibles Azure coexistent réellement, pas une divergence d'infra), `frontend-appservice-image.yml`, `image-scan.yml`, et 9 workflows de self-test/gate P0/P1 (`p0-p1-operational-gate.yml`, `qa-p0-finance-runner.yml`, `qa-p0-tenant-runner.yml`, etc.) — signe d'un dispositif de qualification déjà conséquent, pas audité en détail faute de temps.

## 7. Suite de tests backend complète contre PostgreSQL réel

Lancée avec le rôle exact utilisé par la CI (`schoolflow`/`testpassword`, `schoolflow_test`, driver `psycopg`, Redis réel).

**Résultat : 5050 passed, 5 failed, 1 skipped (619s).**

Les 5 échecs partagent une cause unique, vérifiée et non liée au code :
```
tests/test_webhook_ssrf_2026_09_28.py::TestCreateWebhookRejectsInternalUrls::test_legitimate_public_url_is_still_accepted
tests/test_webhook_ssrf_2026_09_28.py::TestUpdateWebhookRejectsInternalUrls::test_cannot_repoint_an_existing_webhook_at_an_internal_host
tests/test_webhook_ssrf_2026_09_28.py::TestDeliverWebhookRefusesInternalUrlsAtDeliveryTime::test_still_delivers_to_a_public_url
tests/test_webhooks_create_cast.py::TestCreateWebhook::test_create_webhook_with_events_array
tests/test_webhooks_create_cast.py::TestCreateWebhook::test_create_webhook_with_secret
```
Tous échouent avec `Impossible de résoudre l'hôte « example.com »` (422 au lieu de 201) — le garde-fou anti-SSRF du endpoint webhooks résout le DNS de l'URL fournie pour vérifier qu'elle ne pointe pas vers un hôte interne, et `example.com` n'est tout simplement pas résolvable dans ce bac à sable (`getent hosts example.com` → échec, alors que `getent hosts github.com` fonctionne : seuls les hôtes couverts par le proxy sortant de la session résolvent). **Ce n'est pas une régression de code** : en CI GitHub Actions réelle (runners avec DNS public normal), ces tests passent. Confirmé pour un échantillon des 5 (trace complète obtenue, même cause exacte sur les deux premiers examinés).

**Conclusion F17/qualité** : la suite backend réelle contre PostgreSQL est à 5050/5055 (99,9 %) hors limitation d'environnement — aucun défaut de code trouvé dans cette passe.

## 8. Portée réaliste de cette session — ce qui N'A PAS été fait

Le brief FINAL99 Phase 2 décrit un programme de 20 chantiers parallèles (F01–F20) avec tests de charge réels jusqu'à 500 utilisateurs, intégrations Mobile Money/WhatsApp en bac à sable, campagne Playwright de démonstration complète, 25 livrables documentaires, etc. **Une seule session ne peut pas produire tout cela avec un niveau de preuve honnête.** N'ont pas été traités dans cette passe : F02 (perf HTTP), F03 (exports), F04 (charge k6/Locust), F06 (offline-first), F07 (DSIG AI Gateway), F08 (reçu famille), F09 (Mobile Money), F10 (WhatsApp), F11 (sauvegarde/restauration), F12 (démo), F13 (UI/UX au-delà de la régression ci-dessus), F15 (couverture académique), F16 (data engineering), F18 (documentation commerciale), F19 (pack OVH différé), F20 (score final). Aucun de ces chantiers n'est déclaré "fait" : ils restent à l'état `PENDING`, honnêtement.
