# P0 Mobile Money — décision d'architecture avant implémentation

**Statut : PLAN, NON APPROUVÉ. Aucun changement de code financier autorisé par cette PR.**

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
| Endpoint et modèle cartographiés | Preuve de code | À vérifier |
| Réservation atomique avant HTTP | Test PostgreSQL de concurrence | BLOCKED |
| Timeout classé UNCERTAIN | Test crash/timeout | BLOCKED |
| Reconciliation provider | Tests de vérification | BLOCKED |
| Sandbox fail-closed | Test egress | BLOCKED |
| Rollback et migration revus | Approbation humaine | BLOCKED |

**Décision : NO_GO pour paiements Mobile Money réels.**

Ce document est un plan soumis à **validation humaine explicite** conformément à `CLAUDE.md`.
La fusion de cette documentation n'autorise ni migration, ni modification du flux financier.
