# FIN-INIT-01 / FIN-TIMEOUT-01 — Qualification sans fournisseur réel

## Périmètre de la PR

Six tests **exécutables sans réseau** caractérisent le comportement actuel
des passerelles CinetPay et PayTech sous `httpx.post` simulé.

La suite vérifie :
- rejet des montants fractionnaires **avant** contact fournisseur ;
- absence de faux succès après timeout simulé ;
- référence transactionnelle générée même si l'issue de l'initiation est inconnue ;
- la référence renvoyée par une réponse réussie simulée ;
- deux initiations successives de la même facture génèrent deux références
  et deux appels sans coordination côté service.

Ce dernier test **met en évidence un risque**, et ne démontre pas une
protection contre les doubles paiements. La réservation atomique et le
rapprochement d'initiation doivent être traités au niveau endpoint et données.

## Risques P0 qui demeurent ouverts

- `FIN-INIT-01` : deux requêtes concurrentes peuvent solliciter deux
  sessions chez le prestataire avant que `payments/intent/` n'enregistre
  son paiement `PENDING`.
- `FIN-TIMEOUT-01` : l'initiation échouée peut avoir été acceptée côté
  fournisseur. Ne jamais relancer aveuglément une nouvelle référence.
- `PAYTECH-PROD-01` : `PayTechGateway.initiate()` utilise actuellement
  `env: "prod"`. La démo doit rester sans aucune requête externe.

## Plan de correction soumis à approbation (code métier non modifié)

1. Ajouter un enregistrement de tentative idempotent par tenant et facture,
   avec états `RESERVED`, `PENDING`, `UNCERTAIN`, `COMPLETED` et
   `FAILED`, en précisant la politique de reprise.
2. Verrouiller la création de la réservation côté PostgreSQL avant tout
   appel HTTP ; définir une clé stable pour les retries réseau.
3. Enregistrer durablement les références d'initiation et l'état incertain
   même après timeout/crash.
4. Ne permettre un nouvel essai qu'après rapprochement vérifié de
   l'ancienne référence chez le prestataire.
5. Contrôler tenant, facture, devise, montant, droits et signatures.
6. Refuser toute passerelle réelle dans l'environnement de démonstration ;
   exécuter des tests de concurrence PostgreSQL et de crash/timeout sans
   fournisseur réel.
7. Documenter une migration additive compatible, rollback et audit de sécurité.

**Modifications nécessaires ultérieures** : endpoints financiers, service,
modèle ou migration de paiement, tests concurrents, documentation. Selon
`CLAUDE.md`, ces changements financiers et de schéma requièrent un **plan
validé explicitement par un humain avant leur implémentation**.

## Exécution

```bash
cd backend
python -m pytest tests/test_mobile_money_provider_failure_contract.py -q
```

Aucun identifiant fournisseur réel, paiement, envoi ou connexion externe n'est
nécessaire. Ces tests décrivent les risques en l'état ; ils ne suffisent pas
à qualifier un paiement réel ni à autoriser une commercialisation.
