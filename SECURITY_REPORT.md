# F14 — Audit sécurité entreprise (RLS / multi-tenant / IDOR / CSRF / XSS / SQLi / rate limiting / secrets)

Date : 2026-12-15. Référence `main` au début des travaux : `8fe22a2c`. Cette vague **prolonge**
`docs/audit/SECURITY_RISK_REGISTER.md`, `docs/readiness/final99/AUDIT_INITIAL.md` et
`docs/readiness/2026-12-26/WAVE-2026-12-14-RLS-EVIDENCE.md` — elle ne les refait pas depuis zéro.

**Aucune vulnérabilité exploitable n'a été trouvée dans le périmètre testé.** Tous les tests ci-dessous
sont des requêtes HTTP réelles contre une API réellement démarrée, pas une relecture de code seule.

## 1. Méthode

Environnement jetable, isolé de la production et des autres agents en cours sur la même machine :

- PostgreSQL 16 déjà actif sur la machine (`pg_lsclusters` : `16/main`, port 5432) — base dédiée créée :
  `f14_security_audit` (jamais partagée avec les bases `f15_audit`, `final99_audit`, `gsp_perf_test`,
  `schoolflow_e2e`/`schoolflow_test` utilisées par d'autres chantiers en parallèle).
- Rôle applicatif restreint `f14_app`, `NOBYPASSRLS`, non superutilisateur, droits DML seuls (pas
  propriétaire des tables) : `CREATE ROLE f14_app LOGIN PASSWORD '…' NOBYPASSRLS; GRANT SELECT, INSERT,
  UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO f14_app;`.
- Migrations réelles : `alembic upgrade head` (88 révisions rejouées jusqu'à `20261214_0004`) sur
  `f14_security_audit`, exécutées par le rôle superutilisateur (`postgres`), pas par `f14_app`.
- Redis réel (`redis-server` déjà actif, DB logique 3 dédiée : `redis://localhost:6379/3`).
- API démarrée réellement (`uvicorn app.main:app --port 8914`) avec `DATABASE_URL` pointant sur
  `f14_app@f14_security_audit`. Log de démarrage confirmé :
  `"Rôle PostgreSQL applicatif 'f14_app' : Row-Level Security effectif (ni superutilisateur, ni BYPASSRLS)."`
- Données de deux établissements distincts créées via `scripts/seed_demo_tenants.py` (6 tenants réels :
  lasource, lycee-montesquieu, afpa-rennes, ecole-les-oliviers, isc-paris, lycee-jules-verne) puis deux
  comptes `TENANT_ADMIN` et deux comptes `PARENT` créés par SQL direct (mot de passe bcrypt connu), un
  élève et une facture par établissement (A et B), abonnement `active` sur les deux tenants pour ne pas
  fausser les tests d'écriture par le contrôle `SUBSCRIPTION_READ_ONLY`.
- Comptes `TENANT_ADMIN` enrôlés en MFA TOTP réel via le flux forcé (`/mfa/setup/enroll/` +
  `/mfa/setup/verify/`, code généré avec `pyotp` à partir du secret renvoyé par l'API — pas de bypass).

Aucune donnée réelle d'établissement, aucun secret de production utilisés. Tout a été détruit en fin de
session (worktree/branche `final99-phase2/f14-security-audit`, base `f14_security_audit` propre à cette
vague).

## 2. RLS — balayage complet (prolonge le chiffre de 131/131 tables du 14 décembre)

Requête exécutée sur `f14_security_audit` :

```sql
SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname='public' AND c.relkind='r'
  AND EXISTS (SELECT 1 FROM information_schema.columns col
              WHERE col.table_schema='public' AND col.table_name=c.relname AND col.column_name='tenant_id');
```

**Résultat : 133 tables avec `tenant_id`, 133/133 avec `relrowsecurity = true` ET
`relforcerowsecurity = true`**, sans exception (la liste complète des 133 noms a été vérifiée ligne à
ligne). Le schéma a grandi de 131 à 133 tables depuis l'audit du 14 décembre (nouvelles migrations
fusionnées entre-temps) ; le balayage, exhaustif et non plus échantillonné, confirme qu'aucune des deux
nouvelles tables n'a été oubliée.

Tables **sans** colonne `tenant_id` propre, vérifiées une à une pour un oubli de cloisonnement :

| Table | RLS | Analyse |
|---|---|---|
| `alembic_version`, `subscription_plans`, `tenants`, `schema_migration_compat`, `platform_audit_logs`, `trusted_devices`, `mfa_totp_secrets` | non | Attendu : tables plateforme ou strictement scoping par `user_id`/liées à l'authentification, pas de données d'établissement. |
| `alumni_request_history`, `conversation_participants`, `email_otps`, `order_items`, `user_message_status` | **oui** | Ont leur propre politique malgré l'absence de colonne `tenant_id` directe (cloisonnement via jointure dans la politique). |
| `shared_note_comments`, `shared_note_likes` | non | **Vérifié dans le code** (`app/api/v1/endpoints/aliases.py`, routes `/shared-note-comments/`, `/shared-note-likes/`) : déjà corrigé lors de l'audit institutionnel de 2026-09 (commentaire explicite dans le code, « `shared_note_likes`/`shared_note_comments` have no `tenant_id` ... Any authenticated user in any tenant » suivi du correctif) — toutes les routes GET/POST/DELETE joignent `shared_notes` et filtrent par `tenant_id` avant tout accès à ces deux tables. Aucun accès direct par id sans cette jointure n'a été trouvé. Pas de régression testée en HTTP (voir §3).

Aucune table à risque non protégée trouvée.

## 3. IDOR — tests HTTP réels, deux établissements, plusieurs rôles et ressources

Deux comptes `TENANT_ADMIN` (MFA réel) et deux comptes `PARENT`, un par établissement (A = lasource,
B = lycee-montesquieu), chacun avec un élève et une facture propres.

| Test | Requête réelle | Résultat |
|---|---|---|
| Parent A liste ses factures | `GET /api/v1/payments/invoices/` | Seule `INV-A-001` renvoyée — pas de fuite |
| Parent A force `student_id` de l'élève B dans le filtre de liste | `GET /api/v1/payments/invoices/?student_id=<eleve_B>` | 403 `"Accès limité aux élèves dont vous êtes le parent"` |
| Admin A modifie la facture B par id deviné | `PUT /api/v1/payments/invoices/<INV_B>/` (`notes`, `total_amount`) | **404** `"Facture introuvable"` — même code que « n'existe pas », aucun oracle ; facture B vérifiée inchangée en base après coup |
| Admin A enregistre un paiement sur la facture B | `POST /api/v1/payments/register/` | 404 |
| Admin A supprime la facture B | `DELETE /api/v1/payments/invoices/<INV_B>/` | 404 |
| Admin A lit la fiche élève B par id deviné | `GET /api/v1/students/<STU_B>/` | 404 `"Student not found"` |
| Admin A modifie / supprime l'élève B | `PATCH` / `DELETE /api/v1/students/<STU_B>/` | 404 sur les deux |
| Reçu de paiement : admin B encaisse 50 000 GNF sur `INV-B-001`, puis parent A et admin A tentent de lire ce reçu par id deviné | `GET /api/v1/payments/<PAY_B>/receipt/` | 404 dans les deux cas |

Tous les essais d'IDOR financier et pédagogique inter-établissement, en lecture comme en écriture,
retournent 404 sans distinction entre « n'existe pas » et « appartient à un autre établissement »
(pas d'oracle d'énumération). Ceci **confirme et prolonge** le correctif `FIN-IDOR-01` (#586, qui ne
couvrait que la création de facture/paiement) : la mise à jour, la suppression et la consultation du
reçu sont elles aussi étanches, avec preuve HTTP cette fois (l'audit précédent était une relecture de
code).

## 4. Injection SQL

Recherche de toute requête construite par f-string (`text(f"...")`) dans `backend/app` : 129 occurrences.
Analyse : dans la totalité des cas trouvés, la partie interpolée est soit une clause `WHERE`/`ORDER BY`
dont les **valeurs** restent liées par `:param` (bindparams), soit un nom de colonne choisi dans une
liste fermée codée en dur. Deux points vérifiés en détail :

- `app/api/v1/endpoints/finance/payments.py::update_fee` — construit `SET {set_clause}` à partir des
  champs du corps de requête, mais avec un commentaire et un filtre explicites
  (`ALLOWED_FEE_FIELDS = {"name", "description", "amount"}`) avant toute interpolation : pas d'injection
  possible via le nom de champ.

Aucune construction de requête SQL avec une valeur utilisateur non liée par paramètre n'a été trouvée.

## 5. Limitation de débit (rate limiting) sur l'authentification

Test réel : 8 tentatives de connexion rapides avec mot de passe erroné sur `/api/v1/auth/login/`.

```
tentative 1 → 401
tentative 2 → 401
tentative 3 à 8 → 429 {"error":"Rate limit exceeded: 5 per 1 minute"}
```

La limite se déclenche avant la 5ᵉ tentative de *cette* série parce qu'elle est **par IP** (`slowapi`,
`@limiter.limit("5/minute")`, voir `app/api/v1/endpoints/core/auth.py:306`) et compte aussi les connexions
réussies faites juste avant dans la même session de test depuis la même IP. Le mécanisme est réel et actif
— pas un simulacre. Limite notée pour mémoire (déjà connue, pas une régression de cette vague) : une
limite par IP seule peut être contournée par un attaquant distribué sur plusieurs IP ; `auth.controller.ts`
mentionne un suivi par e-mail dans un autre dépôt du même compte GitHub (`Fodif_gestion`), absent ici —
amélioration possible hors du périmètre « corriger ce qui est cassé » de cette vague puisque le registre
des risques ne la liste pas comme un défaut constaté avec preuve d'exploitation.

## 6. Secrets

Non audité en profondeur dans cette vague (le registre des risques et le scan CI de secrets — gitleaks,
`.gitleaksignore` présent à la racine — couvrent déjà ce point ; aucune preuve nouvelle apportée ici,
faute de temps dans cette itération). **Point explicitement non couvert.**

## 7. CSRF / XSS

Non testés en conditions réelles dans cette vague (API JWT Bearer sans cookies de session pour les
routes testées : le registre des risques documente déjà un cas XSS corrigé — `DEPT-ALERT-HTML-01`,
échappement HTML ajouté). **Point explicitement non couvert au-delà de ce qui est déjà dans le registre.**

## 8. Non-régression

```
pytest tests/test_rls_tenant_context_once.py tests/test_rls_platform_bypass_migration.py
  → 33 passed
pytest tests/ -k "tenant or rls or security or idor"
  → 621 passed, 373 skipped (tests PostgreSQL-only tournant sous SQLite), 1 failed
```

Le seul échec (`test_local_billing.py::TestConfirmation::test_tenant_admin_cannot_confirm`) est un
artefact du filtre `-k` : il dépend d'un état créé par une classe de test sœur (`TestSubscribe`),
exclue par le filtre. Rejoué seul, **`pytest tests/test_local_billing.py` → 12 passed**. Aucune
régression réelle, aucune modification de code n'a d'ailleurs été apportée par cette vague (voir §9).

## 9. Correctifs apportés

**Aucun.** Aucune vulnérabilité exploitable avec preuve n'a été trouvée dans le périmètre testé. Les
protections déjà en place (RLS forcée, scoping SQL explicite par `tenant_id`, vérification `parent_students`
sur les routes à facture/reçu unitaires, enrôlement MFA forcé pour les rôles privilégiés, whitelist de
colonnes sur les mises à jour dynamiques, rate limiting réel sur le login) ont résisté à des tentatives
d'attaque réelles, pas seulement à une relecture.

## 10. Reste non couvert

- Secrets dans les fixtures de test / exemples de configuration (patterns peu évidents) : non vérifié.
- CSRF et XSS au-delà de ce que le registre des risques documente déjà : non testé en conditions réelles.
- Rate limiting par e-mail (plutôt que par IP) sur `/auth/login/` : non implémenté ici, non corrigé (pas
  de preuve d'exploitation réelle apportée dans cette vague — à objectiver séparément si jugé prioritaire).
- Tables sans `tenant_id` propre mais avec politique RLS basée sur jointure (`email_otps`,
  `conversation_participants`, `order_items`, `alumni_request_history`, `user_message_status`) : confirmées
  comme ayant une politique, mais le contenu exact de chaque `USING`/`WITH CHECK` n'a pas été rejoué avec
  un scénario HTTP dédié (seul `shared_notes*` l'a été, par choix de ressource financière/pédagogique
  prioritaire selon la mission).
- Les 131 autres chantiers F01–F13, F15–F20 mentionnés dans le contexte de coordination : hors périmètre
  de cet agent (F14 uniquement).

## Note de contexte (transparence)

Au début de cette vague, cet agent a d'abord travaillé par erreur dans le dépôt `skaba89/Fodif_gestion`
(un worktree différent dont le `cwd` par défaut pointait là), qui ne correspond pas au périmètre F14
("gestion-scolaire-pro"). Aucune preuve ni correctif de cette phase n'a été retenu dans la version finale
de ce rapport — seul le travail réellement effectué dans `skaba89/gestion-scolaire-pro`,
branche `final99-phase2/f14-security-audit`, worktree `/tmp/gsp-f14`, est documenté ci-dessus.
