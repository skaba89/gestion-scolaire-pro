# P0 Mobile Money — décision d'architecture avant implémentation

**Statut : PLAN APPROUVÉ le 2026-12-07 par le mainteneur ; phases P0-A à P0-D implémentées dans la
PR `fix/mobile-money-reservation-idempotence` (voir « Implémentation » en fin de document). L'activation
d'un opérateur réel reste une décision distincte (P0-E).**

*Statut d'origine (5 décembre 2026) : plan non approuvé, aucun changement de code financier autorisé.*

## État vérifié au 5 décembre 2026

- `backend/app/services/payment_gateways.py` génère un nouvel identifiant CP-/PT- par appel à `initiate()`.
- En cas de timeout CinetPay, `initiate()` retourne `success=False`, tout en ayant émis une référence : le fournisseur peut avoir accepté la requête.
- `PayTechGateway.initiate()` contient `"env": "prod"` en dur ; aucune transaction réelle ne doit être sollicitée en démo.
- `backend/tests/test_mobile_money_provider_failure_contract.py` reproduit le comportement actuel sans réseau. Il **ne démontre pas** la prévention d'un double débit.

## Invariants bloquants

1. Une seule réservation active et transaction initiatrice par `(tenant_id, invoice_id, provider, business_key)` ; toute répétition identique renvoie l'état de la tentative existante.
2. La réservation est inscrite dans PostgreSQL **avant** l'appel HTTP, sous contrainte unique avec verrouillage approprié.
3. Une transaction ne doit jamais rester silencieusement assimilée à FAILED après timeout ou interruption : l'état devient `UNCERTAIN`.
4. Le retour fournisseur (webhook) n'est pas une preuve suffisante : vérifier son authenticité, puis rapprocher l'état, le tenant, la facture, le montant en unités entières, la devise et la référence.
5. Les transitions d'état doivent être atomiques et idempotentes, y compris en cas de deux webhooks concurrents ou rejoués.
6. La démo interdit toute sortie réelle vers les opérateurs, même si les variables d'environnement sont présentes ; la configuration sandbox doit être explicite et fail-closed.
7. Le passage de version ne doit pas nécessiter de DDL implicite au démarrage ni désactiver RLS.

## Plan de conception à examiner avant accord explicite

**Phase P0-A — cartographie lecture seule.** Identifier l'endpoint exact d'initiation, le modèle de paiement existant, les clés/contraintes, le rôle PostgreSQL runtime, l'idempotence actuelle des webhooks et les branches de refus. Produire un diff de schéma proposé. Ne pas présumer que le code `payments/intent/` est l'unique point d'entrée ; le docstring de la passerelle mentionne aussi `/parents/payments/create/`.

**Phase P0-B — migration additive.** Spécifier une table ou contrainte d'idempotence avec `tenant_id`, facture, prestataire, clé métier, référence et état; préciser index uniques, rétention, rétrocompatibilité, migrations séparées et rollback d'application en présence du nouveau schéma. Revue DBA et sécurité/RLS obligatoire.

**Phase P0-C — orchestration.** Créer une réservation durable puis appeler le fournisseur hors transaction SQL longue, conserver la référence même en cas d'échec réseau, définir un reconciler borné et un mécanisme de verrou/lease après crash. Ne pas tenir un verrou SQL pendant la durée d'un appel HTTP.

**Phase P0-D — tests de non-régression.** En environnement PostgreSQL 16 jetable, au moins : 20 initiations simultanées même facture ; rejeu de même clé ; changement tenant ; crash avant/après requête fournisseur ; timeout accepté/rejeté ; retour webhook authentique/rejoué ; incohérence montant/devise ; rôle sans permission ; bascule sandbox/prod impossible depuis démo. Aucun prestataire réel appelé.

**Phase P0-E — qualification.** Six jobs CI verts sur le SHA candidat, revue P0 indépendante, tests RLS PostgreSQL, démonstration opérateur mock, observabilité sans PII, rollback documenté. Activation fournisseur réel uniquement sur décision distincte.

## Critères GO/NO-GO

| Élément | Attendu | État actuel |
|---|---|---|
| Endpoint et modèle cartographiés | Preuve de code | FAIT : `POST /payments/intent/` et `POST /parents/payments/create/` passent tous deux par `services/mobile_money_initiation.py` |
| Réservation atomique avant HTTP | Test PostgreSQL de concurrence | FAIT : 20 initiations simultanées → 1 appel opérateur, 1 réservation, 1 paiement (y compris sous rôle NOBYPASSRLS) |
| Timeout classé UNCERTAIN | Test crash/timeout | FAIT : délai dépassé, coupure, réponse illisible → UNCERTAIN ; crash avant/après HTTP → RESERVED puis UNCERTAIN, jamais de second appel |
| Reconciliation provider | Tests de vérification | FAIT pour le flux existant : le paiement PENDING réservé avant l'appel est crédité une seule fois par webhook signé rejoué ou concurrent |
| Sandbox fail-closed | Test egress | PARTIEL : la REC n'a aucun accès Internet (preuve REC 2026-12-07) ; `PayTechGateway` garde `"env": "prod"` en dur (à traiter avant toute démo PayTech) |
| Rollback et migration revus | Approbation humaine | À REVOIR en PR : migration additive `20261207_0001`, `downgrade` volontairement vide |

**Décision : NO_GO pour paiements Mobile Money réels** tant que P0-E (revue, CI six jobs sur le
SHA candidat, recette opérateur en sandbox) n'est pas validé.

Ce document est un plan soumis à **validation humaine explicite** conformément à `CLAUDE.md`.
La fusion de cette documentation n'autorise ni migration, ni modification du flux financier.

## Implémentation (2026-12-07)

- **Table `payment_initiations`** (migration additive `20261207_0001`, RLS ENABLE + FORCE) : statut
  `RESERVED → INITIATED | UNCERTAIN | FAILED`, puis `EXPIRED` ; index unique partiel
  `ux_payment_initiations_active_invoice` (une initiation active par facture, tout opérateur
  confondu) et `ux_payment_initiations_idempotency_key` (clé `Idempotency-Key` ou
  `X-Idempotency-Key`, par établissement).
- **Transaction 1** (verrou de la facture) : réservation + paiement `PENDING` portant la référence
  `CP-`/`PT-` émise par le serveur, validés **avant** l'appel HTTP. Aucun verrou tenu pendant l'appel.
- **Appel opérateur** avec cette référence (`initiate(transaction_id=...)`). `GatewayResult.uncertain`
  distingue l'issue inconnue (délai, coupure, réponse illisible, HTTP 5xx, acceptation sans lien) du
  refus explicite.
- **Transaction 2** : `INITIATED` (lien de paiement conservé et rejoué à l'identique), `UNCERTAIN`
  (paiement laissé `PENDING`, réponse 504, aucune nouvelle initiation) ou `FAILED` (paiement `FAILED`,
  nouvelle tentative permise).
- **Bail et expiration** : une réservation sans issue après 60 s devient `UNCERTAIN` ; une initiation
  `INITIATED`/`UNCERTAIN` expire après 30 min. Le paiement `PENDING` est conservé : une confirmation
  tardive est rapprochée et le contrôle de dépassement de `_confirm_gateway_payment` empêche tout
  double crédit (testé : deux pages payées → une seule créditée).
- **Erreurs** : 409 (initiation déjà active, clé réutilisée avec un autre contenu, demande close),
  502 (refus explicite), 504 (issue inconnue). Détail texte, état dans `X-Payment-Initiation-Status`.

Tests : `backend/tests/test_mobile_money_initiation.py` (25 tests, PostgreSQL 16 réel, opérateur
simulé, aucun appel réseau sortant).
