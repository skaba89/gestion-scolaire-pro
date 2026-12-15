# F16 — Qualité des données et gouvernance (data engineering)

Chantier FINAL99 Phase 2 / F16. Environnement réel : PostgreSQL 16.15
jetable (`gsp_f16_test`, créé et détruit localement), migrations Alembic
appliquées de bout en bout (`alembic upgrade head`, 0 erreur, dernière
révision `20261214_0004`). Aucune opération sur la production. Tous les
constats ci-dessous viennent d'une requête SQL ou d'un test pytest
réellement exécuté ; aucun n'est déduit par lecture de code seule sans
vérification.

## 1. Intégrité référentielle — vérifiée réellement, pas seulement lue

| Contrôle | Méthode | Résultat réel |
|---|---|---|
| Facture sans élève existant | `INSERT INTO invoices (..., student_id=<uuid inexistant>, ...)` | `ERROR: insert or update on table "invoices" violates foreign key constraint "invoices_student_id_fkey"` — bloqué |
| Paiement sans facture existante | `INSERT INTO payments (..., invoice_id=<uuid inexistant>, ...)` | `ERROR: ... violates foreign key constraint "payments_invoice_id_fkey"` — bloqué |
| NOT NULL sur colonnes financières critiques | `information_schema.columns` | `invoices.student_id`, `invoices.tenant_id`, `invoices.total_amount`, `payments.student_id`, `payments.tenant_id`, `payments.amount` : toutes `NOT NULL` |
| Index `tenant_id` + colonnes de recherche | `pg_indexes` | `students`, `invoices`, `payments` ont déjà des index composites (`tenant_id, status`), (`tenant_id, student_id`), (`tenant_id, created_at`) — déjà couvert par F01/F02, non redoublé ici |

Conclusion : l'intégrité référentielle de base (facture orpheline, paiement
orphelin) est réellement garantie par les contraintes FK PostgreSQL, pas
seulement par la discipline applicative.

## 2. Cohérence de l'agrégat financier `invoices.paid_amount` — lacune réelle, non corrigée

`paid_amount` n'est **pas** une colonne calculée : elle est incrémentée/
décrémentée par des `UPDATE` atomiques applicatifs
(`app/api/v1/endpoints/finance/payments.py` lignes ~504 et ~670), jamais
par un trigger ni une contrainte.

Preuve réelle sur la base migrée :
```sql
UPDATE invoices SET paid_amount = 9999 WHERE id = '<facture avec total_amount=500>';
-- résultat : accepté sans erreur, paid_amount=9999 > total_amount=500
```
Aucune `CHECK` constraint n'existe sur `invoices` (`pg_constraint` avec
`contype='c'` → 0 ligne). Dans le chemin applicatif normal (paiement →
`UPDATE ... SET paid_amount = paid_amount + amount WHERE paid_amount +
amount <= total_amount`), la valeur reste bien égale à la somme réelle des
paiements `COMPLETED` (vérifié : `paid_amount=200` après un paiement de
200, identique à `SUM(payments.amount) FILTER (status='COMPLETED')`).

**Ce que je n'ai pas corrigé, et pourquoi** : ajouter une `CHECK
(paid_amount BETWEEN 0 AND total_amount)` serait le correctif naturel,
mais je n'ai aucun accès aux données réelles de production pour vérifier
qu'aucune ligne historique ne la violerait déjà (ex. remboursement partiel
mal comptabilisé, migration de montants `float → NUMERIC` du
2026-12-14). Une contrainte posée à l'aveugle casserait silencieusement
une migration Alembic si une seule ligne existante la viole. Je documente
donc cette lacune au lieu de la corriger : **l'intégrité de cet agrégat
repose entièrement sur la discipline du code applicatif, sans filet de
sécurité au niveau base de données.**

## 3. Gouvernance RGPD — droit à l'oubli pour un élève qui quitte l'établissement

### Ce qui existe déjà (ne pas redévelopper)

Le module `/rgpd/` (`backend/app/api/v1/endpoints/core/rgpd.py`, 812
lignes, 24 tests existants — tous rejoués ici et toujours au vert) fournit
déjà : demandes de suppression (`/requests/`), suppression directe
administrateur (`/direct-delete/{user_id}/`), export de portabilité
(`/export/`), vérification des durées légales de conservation
(`/check-retention/{user_id}/` : factures/paiements 10 ans Code du
Commerce, notes conservation illimitée, présences 5 ans), journal d'audit
RGPD, et gestion du consentement. `_anonymize_user()` efface bien les
champs dupliqués sur la ligne `students` (nom, email, téléphone, adresse,
contacts parent) quand l'élève est lui-même un compte utilisateur, ou
seulement les champs `parent_*` quand c'est un parent lié — comportement
déjà testé et correct.

### Lacune réelle trouvée et prouvée (nouveau test, exécuté sur PostgreSQL 16 réel)

Toute la chaîne d'anonymisation part d'un `User.id`
(`_related_student_ids`, `direct_delete_user`, `process_deletion_request`).
Or un élève créé par le secrétariat **sans jamais avoir eu de compte
portail** (`student.user_id IS NULL`, pas d'email correspondant à un
`User`) — cas très courant pour des mineurs — n'est atteint par **aucune**
route RGPD.

Pour un tel élève qui quitte l'établissement avec un historique financier
réel (facture partiellement payée) :
- `DELETE /students/{id}/` → refuse correctement
  (`StudentHasProtectedHistory`), pour ne jamais perdre notes/factures ;
- mais il n'existe **aucune route alternative** pour anonymiser son
  nom/email/téléphone/adresse tout en conservant l'historique financier/
  pédagogique légalement requis.

Nouveau test ajouté et exécuté réellement (`backend/tests/
test_rgpd_student_without_account_gap.py`, PostgreSQL 16, 2 tests,
`2 passed`) :
- `test_hard_delete_refuses_student_with_financial_history` : confirme le
  refus attendu (comportement correct, déjà voulu).
- `test_pii_is_still_fully_readable_after_the_only_available_attempt` :
  après ce refus, nom/email/téléphone/adresse de l'élève restent
  **intégralement lisibles** en base — preuve directe de la lacune, avec
  assertion explicite `student.user_id IS NULL` pour cibler exactement le
  cas non couvert.

**Je n'implémente pas de correctif en un seul passage** (conformément à
l'instruction de cette mission) : une route `/rgpd/student/{student_id}/
anonymize` devrait décider, pour un mineur sans représentant légal lié
dans `ParentStudent`, qui est habilité à déclencher la demande, et quelles
colonnes anonymiser sans casser les clés utilisées par les rapports
pédagogiques/financiers (`student_id` reste, seules les colonnes PII sont
vidées — même logique que `_anonymize_user`, mais sans passer par un
`User`). C'est un sujet RGPD sensible sur données de mineurs : il
nécessite une revue humaine avant implémentation, pas seulement une
revue de code.

### Autres constats de gouvernance (mineurs, non bloquants)

- Aucune interface frontend n'expose le module `/rgpd/` (aucune
  occurrence dans `frontend/src`) : même l'anonymisation existante pour un
  utilisateur avec compte n'est utilisable qu'en appelant l'API
  directement, pas depuis l'UI admin.
- `audit_logs` ne porte aucune politique de purge/rétention (recherche
  `purge|retention|cleanup` sur le code : aucune occurrence côté
  `audit_logs`). Ce n'est pas nécessairement une anomalie (traçabilité
  souvent requise sans limite de durée), mais aucune décision documentée
  ne fixe de limite — à trancher avec les responsables juridiques, comme
  déjà recommandé dans `docs/audit/TENANT_RETENTION_20261114.md` pour la
  suppression d'établissement.
- `docs/audit/TENANT_RETENTION_20261114.md` (déjà en place) couvre la
  suppression d'un **établissement entier** et documente honnêtement
  l'absence d'export/purge certifiés à ce niveau — ce rapport-ci couvre le
  niveau **élève individuel**, complémentaire et non redondant.

## 4. Tests exécutés

- `alembic upgrade head` sur PostgreSQL 16.15 jetable : succès, 0 erreur.
- Preuves SQL directes (FK facture/paiement orphelins, NOT NULL, absence
  de CHECK, index tenant_id) : ci-dessus, exécutées et citées textuellement.
- `backend/tests/test_rgpd_student_without_account_gap.py` sur PostgreSQL
  16 réel : **2 passed**.
- `backend/tests/test_rgpd.py` + `test_rgpd_anonymization_covers_student_pii.py`
  (SQLite, suite existante) rejoués pour non-régression : **24 passed**.

## 5. Travaux restants (backlog explicite)

1. Décision produit/juridique puis implémentation d'une route
   d'anonymisation RGPD pour un élève sans compte utilisateur lié
   (le gap principal de ce rapport).
2. Exposer le module RGPD dans l'UI admin (actuellement API-only).
3. Décider et documenter une politique de rétention/purge pour
   `audit_logs`.
4. Évaluer, avec accès aux données réelles de production, si une
   contrainte `CHECK` sur `invoices.paid_amount` peut être posée sans
   risque (actuellement non vérifiable depuis cet environnement jetable).

---

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01MAJJYpP2zMkfUKXRiug7y6
