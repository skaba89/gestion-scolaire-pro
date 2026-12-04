# Registre des risques de préparation — 4 décembre 2026

Référence initiale : `fe11acde`. Mise à jour après intégration des PR #648 et
#649 : `b9309393`. Les statuts reposent sur le code, les CI #1791/#1795 et les
documents d'exploitation disponibles. Aucun contrôle direct du VPS n'a été
effectué dans cette phase.

| ID | Priorité | Risque | Preuve | Traitement |
|---|---|---|---|---|
| C02-WA-01 | traité sur `main` | deux relances pouvaient envoyer deux messages | PR #649, CI #1795 verte | surveiller les tentatives incertaines, sans réexpédition aveugle |
| WA-WEBHOOK-01 | P0 | un webhook non signé pour un numéro inconnu peut modifier un événement d'un autre tenant | test de reproduction sur `NotificationEvent` et `MessageItem` | PR #650, rejet logique fail-closed et filtre tenant |
| FIN-INIT-01 | P0 | deux initiations CinetPay/PayTech peuvent créer deux sessions payables | endpoint sans réservation ni clé d'idempotence avant l'appel fournisseur | PR financière séparée, test concurrent puis réservation atomique |
| FIN-TIMEOUT-01 | P0 | un timeout CinetPay peut être accepté mais non suivi avant une nouvelle tentative | l'échec d'initiation n'est pas persisté et une nouvelle référence est créée | état incertain persistant et rapprochement avant nouvelle initiation |
| PAYTECH-PROD-01 | P0 démonstration | PayTech force `env: "prod"` | `payment_gateways.py` | désactiver PayTech en démonstration tant qu'un mode sandbox fail-closed n'est pas qualifié |
| PROD-DRIFT-01 | P0 | production connue derrière `main` | production `bde342e2`, main `fe11acde` | prévol VPS en lecture seule avant décision |
| DRP-BUSINESS-01 | P0 | reprise métier multi-tenant non démontrée | restauration SQL historique seulement | PR B, jeu synthétique et rapport bloquant |
| AUTH-TOKEN-01 | P1 | bearer token persistant accessible au JavaScript | `AuthContext.tsx` et `api/client.ts` utilisent localStorage/sessionStorage | audit de menace et tests avant tout changement d'auth |
| AUTH-SEC-01 | P1 | couverture sécurité à reconfirmer sur la version présentée | sécurité CI verte, production non observée | PR C, revue ciblée sans refonte |
| CI-IMAGE-01 | P1 | les scans d'images HIGH/CRITICAL restent non bloquants | Trivy utilise `exit-code: "0"` | bloquer au moins les CRITICAL corrigeables avec dérogations datées |
| FIN-SANDBOX-01 | P1 | intégration paiement réelle non qualifiée | paiements simulés couverts, sandbox actuelle absente | recette isolée avec montants fictifs |
| DRP-RTO-01 | P1 | RTO de 20 s limité à la restauration SQL | preuve historique | mesurer reprise application et validation métier |
| DEMO-ENV-01 | P1 | environnement de démonstration autonome absent | aucun candidat de démo qualifié | construire puis geler avant le 24 décembre |
| PERF-01 | P1 | capacité représentative non mesurée | scripts k6 présents, résultat actuel absent | PR F, campagne isolée et seuils |
| HR-RBAC-01 | P1 | périmètre RH et paie à confirmer | risque historique HR-PERMS et synchronisation frontend | tests 403 et décision métier |
| OBS-01 | P2 | alertes de sauvegarde et worker non prouvées actuellement | documentation et scripts présents | exercice supervisé et preuve d'alerte |
| UX-A11Y-01 | P2 | expérience mobile et accessibilité incomplètement qualifiées | tests ciblés seulement | PR E limitée aux défauts reproduits |
| INSTITUTION-01 | P2 | dossier institutionnel incomplet | livrables finaux absents | PR G et supports exportés |
| BRANCH-HYGIENE-01 | P3 | trois branches fusionnées restent distantes | branches `docs/deploy-2026-12-03`, C02 et DOMPurify | nettoyer après validation, sans force-push |

## Conditions bloquantes

Le GO de présentation complète exige au minimum :

- PR #650 intégrée avec six contrôles verts
- correction des initiations de paiement, ou désactivation complète des fournisseurs réels pour la démonstration
- preuve de la version de démonstration et absence d'envois réels
- restauration métier synthétique réussie
- parcours de démonstration répété
- zéro vulnérabilité haute ou critique non traitée
- six contrôles CI verts sur chaque PR intégrée

Le score reste à **68/100** après cette mise à jour. La correction de C02-WA-01
est prouvée, mais les nouveaux P0 webhook et paiement empêchent d'augmenter le
score avant leur clôture vérifiée.

## Risques résiduels acceptables pour une démonstration limitée

Une démonstration isolée peut accepter des fonctions non connectées à un
fournisseur externe, des paiements simulés et des notifications capturées. Le
support doit présenter clairement ces limites. Les données doivent être
entièrement fictives.

