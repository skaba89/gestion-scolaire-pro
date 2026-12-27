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

Test `backend/tests/test_rgpd_student_without_account_gap.py`
(PostgreSQL 16 réel uniquement, ignoré sur SQLite ; avec `test_rgpd.py` et `test_rgpd_anonymization_covers_student_pii.py` : 26 passed, 1 xfailed le 2026-12-17) — révisé en P404 après
revue : la lacune n'est plus présentée comme un test « réussi ».
- `test_hard_delete_refuses_student_with_financial_history` (passe) :
  refus attendu **et** facture + paiement strictement identiques après la
  tentative.
- `test_anonymizing_student_account_keeps_invoices_and_payments_intact`
  (passe, nouveau) : pour un élève **avec** compte, `_anonymize_user`
  efface l'identité de la ligne `students` et laisse factures et paiements
  inchangés (mêmes lignes, montants 500/200/200, rattachement
  `student_id` conservé) — garantie de conservation comptable à ne pas
  régresser.
- `test_accountless_student_can_be_anonymized_keeping_financial_records`
  : **échec attendu** `xfail(strict=True, raises=AttributeError)`. Il
  décrit le contrat voulu (service `crud.student.anonymize_student(db,
  student_id, tenant_id)` qui vide nom/coordonnées de l'élève et des
  parents sans toucher factures/paiements). Tant que le service n'existe
  pas, `AttributeError` → XFAIL ; tout autre échec reste un vrai échec ;
  dès que le contrat est satisfait, `strict` transforme le XPASS en échec
  et oblige à retirer le marqueur.

**Lacune non corrigée dans cette PR** : le correctif touche des données
de mineurs, la finance (conservation légale) et exige un nouvel endpoint
et un choix de permission — il attend l'accord du propriétaire. Plan
proposé :

| Élément | Proposition |
|---|---|
| Fichiers | `backend/app/crud/student.py` (service `anonymize_student`, logique partagée avec `_anonymize_user` pour ne pas dupliquer la liste des colonnes) ; `backend/app/api/v1/endpoints/core/rgpd.py` (`POST /rgpd/students/{student_id}/anonymize/`, `@limiter.limit("5/minute")`, `require_permission("rgpd:write")` existante + `resolve_current_tenant_id`, `log_audit` action `RGPD_STUDENT_ANONYMIZE` sans PII) ; `backend/app/core/cycle_routes.py` (classement de la route) ; `src/pages/admin/RGPDPanel.tsx` (entrée « élève sans compte ») ; `docs/SECURITY_MODEL.md` §7. Aucune migration, aucune nouvelle permission, aucune politique RLS modifiée. |
| Colonnes vidées | `first_name`/`last_name` → « Élève »/« Anonymisé », `email`, `phone`, `address`, `city`, `parent_name`, `parent_phone`, `parent_email`, `photo_url` (+ suppression de l'objet stocké), `card_uid` ; à trancher : `date_of_birth` (NOT NULL → année seule ?) et `registration_number` (clé métier des bulletins). |
| Conservé | `students.id`, `tenant_id`, factures, paiements, notes, présences, inscriptions (obligations légales, cf. `/check-retention/`). À vérifier : texte libre `invoices.notes/description/items`, `payments.notes/transaction_id` peut contenir un nom. |
| Décisions propriétaire | Qui déclenche pour un mineur (direction seule ? demande d'un représentant légal tracée ?) ; élève encore actif refusé (statut `DROPPED_OUT`/`GRADUATED` exigé ?) ; liste finale des colonnes. |
| Risques | Irréversible (pas d'annulation) ; IDOR cross-tenant ; rapports financiers affichant « Élève Anonymisé » ; anonymisation d'un élève qui a en fait un compte (doit alors passer par `_anonymize_user`). |
| Tests | Retrait du marqueur xfail (le test ci-dessus devient vert) ; endpoint : 200 nominal, 401, 403 (rôle sans `rgpd:write`, ex. SCHOOL_ADMIN), 404 cross-tenant, audit présent, factures/paiements intacts, élève actif refusé si décidé ; suite PostgreSQL en CI. |
| Rollback | Revert du commit (code seul, aucune migration). Les anonymisations déjà effectuées ne sont pas réversibles : restauration depuis la sauvegarde chiffrée B2 uniquement. |

> **Mise à jour du 2026-12-27** : lacune corrigée côté serveur, voir `docs/SECURITY_MODEL.md` §7.
> Le tableau ci-dessus est le plan d'origine, conservé pour l'historique.

### Autres constats de gouvernance (mineurs, non bloquants)

- Correction P404 : la version précédente affirmait qu'aucune UI
  n'exposait `/rgpd/` (recherche faite dans `frontend/src`, dossier
  inexistant). C'est faux : `src/pages/admin/RGPDPanel.tsx`,
  `src/pages/settings/RGPDSettings.tsx` et `src/lib/gdpr-service.ts`
  appellent bien `/rgpd/` (dont `/rgpd/direct-delete/`). Ces écrans
  restent limités aux utilisateurs avec compte.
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
  16 réel (révision P404) : **2 passed, 1 xfailed** (lacune « élève sans
  compte » en échec attendu strict).
- `backend/tests/test_rgpd.py` + `test_rgpd_anonymization_covers_student_pii.py`
  (SQLite, suite existante) rejoués pour non-régression : **24 passed**.

## 5. Travaux restants (backlog explicite)

1. Décision produit/juridique puis implémentation d'une route
   d'anonymisation RGPD pour un élève sans compte utilisateur lié
   (le gap principal de ce rapport).
2. Ajouter dans `RGPDPanel.tsx` l'entrée « élève sans compte » une fois
   la route validée (le module RGPD est déjà exposé pour les comptes).
3. Décider et documenter une politique de rétention/purge pour
   `audit_logs`.
4. Évaluer, avec accès aux données réelles de production, si une
   contrainte `CHECK` sur `invoices.paid_amount` peut être posée sans
   risque (actuellement non vérifiable depuis cet environnement jetable).

---

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01MAJJYpP2zMkfUKXRiug7y6
