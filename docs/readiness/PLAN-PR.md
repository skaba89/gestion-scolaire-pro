# Plan des PR d'industrialisation — référence du 4 décembre 2026

Base vérifiée : `fe11acde4d57a7e9c13ee306bb10a4b51d16ff90`.
Aucune PR n'était ouverte lors de l'inventaire. Les lots ci-dessous partent de
la dernière version de `main` disponible au moment de leur création.

## Ordre et propriété des fichiers

| Ordre | PR | Priorité | Propriétaire de fichiers | Dépendance |
|---:|---|---|---|---|
| 0 | Baseline readiness | P0 | `docs/readiness/*` | aucune |
| 1 | A — C02-WA-01 | P0 | worker WhatsApp, service et tests WhatsApp | baseline |
| 2 | B — C01-A | P0 | scripts de données synthétiques, restauration et rapport | baseline |
| 3 | C — AUTH-SEC | P0/P1 | tests sécurité, puis code seulement si défaut prouvé | baseline |
| 4 | D — E2E | P1 | parcours Playwright et matrice de rôles | A et B |
| 5 | E — UX | P1/P2 | composants et pages ciblés | D |
| 6 | F — OBS | P1 | métriques, scripts de charge et runbooks | B |
| 7 | G — INSTITUTION | P1 | `docs/readiness/2026-12-26/*` et supports | résultats A à F |

## PR A — sécurisation des relances WhatsApp

Objectif :

- réserver atomiquement une source `FAILED`
- garantir une seule réservation entre workers PostgreSQL
- conserver une chaîne de tentatives traçable
- distinguer échec certain, timeout incertain et succès
- éviter toute réexpédition aveugle après état incertain
- prévoir la récupération des réservations abandonnées

Tests :

- retirer les deux `xfail` uniquement après correction
- succès suivi d'un second balayage
- deux workers sur deux connexions PostgreSQL
- échec fournisseur certain et plafond de relances
- timeout incertain
- crash avant et après réservation
- isolation inter-tenant
- fournisseur intégralement simulé

Rollback :

- suspendre le cron de relance
- revenir à l'image précédente
- ne pas réactiver automatiquement les événements au résultat incertain
- examiner les tentatives réservées par tenant

## PR B — restauration métier synthétique

Objectif :

- générer deux établissements fictifs cohérents
- sauvegarder puis restaurer dans une seconde base PostgreSQL 16 isolée
- vérifier volumes, relations, montants, RLS et accès croisés
- mesurer RPO et RTO complets

Ce lot ne doit accéder ni aux données ni aux secrets de production.

## PR C — audit sécurité complémentaire

Commencer par les tests et les preuves. Les changements d'authentification,
RBAC ou RLS nécessitent un plan spécifique et une validation humaine avant
implémentation.

Périmètre prioritaire :

- durée et révocation JWT
- MFA et appareils de confiance
- stockage navigateur du bearer token
- séparation des rôles RH et paie
- signatures de webhooks
- CSP, CORS et rendu HTML
- images et dépendances

## PR D — parcours critiques

Transformer la matrice du 26 décembre en scénarios automatisés. Chaque ligne doit
contenir le rôle, l'action, le résultat attendu, le résultat observé et la preuve.

## PR E — UX ciblée

Corriger uniquement les défauts reproduits sur les écrans du scénario de
démonstration. Fournir des captures desktop, tablette et mobile. Préserver les
permissions et les contrats API.

## PR F — observabilité et performance

Exécuter une campagne isolée avec configuration publiée. Mesurer p50, p95, p99,
taux d'erreur, débit, saturation, workers et files. Tester l'alerte de sauvegarde.

## PR G — dossier institutionnel

Créer `docs/readiness/2026-12-26/` avec les douze livrables exigés. Produire la
présentation, la fiche exécutive et le scénario de démonstration à partir des
résultats réellement acquis.

## Règles d'intégration

- une PR ne modifie pas les fichiers détenus par une autre PR active
- tests ciblés avant suite complète
- six jobs CI verts
- fusion séquentielle
- mise à jour des branches après chaque fusion
- aucune production sans autorisation explicite
- aucun contournement de contrôle
- gel du code le 24 décembre, sauf P0 isolé avec rollback

## Prochaine action prioritaire

Ouvrir la PR de baseline, puis démarrer PR A et PR B sur des branches distinctes.
La PR C commence en lecture seule et par des tests. La démonstration reste
limitée tant que les trois P0 du registre ne sont pas fermés.

