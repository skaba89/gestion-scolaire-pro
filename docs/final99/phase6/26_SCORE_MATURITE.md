# 26 — Score de maturité (grille des phases 4 et 5, inchangée)

- **Date** : 2026-12-18, vers 17 h UTC. **SHA** : `main` `48a226a0`.
- Points accordés **uniquement** sur preuve exécutée sur `main`. Code présent ≠ point.

| Axe | Max | Fin phase 5 | Début phase 6 | Justification |
|---|---:|---:|---:|---|
| Fonctionnalités | 20 | 14 | 14 | #832 corrige un défaut, pas de nouvelle fonction qualifiée |
| Qualité | 15 | 12 | **13** | gain prévu au rapport 17 de la phase 5 réalisé : #826 et #827 fusionnées, CI 6/6 verte sur `48a226a` (PostgreSQL 5 098, frontend 1 538, E2E 70/70) ; #831 stabilise un test instable |
| Sécurité | 15 | 10 | 10 | #829 sur `main` mais production non mise à jour (gris) ; 3 P1 ouverts ; R16 (déploiement possible d'une image dont la CI a échoué) |
| Performance | 10 | 4 | 4 | aucune mesure depuis #827 |
| Données / IA | 10 | 4 | 4 | définitions KPI non tranchées ; aucune évaluation IA ni DPIA |
| Infra / PRA | 10 | 7 | 7 | #833 et #835 non encore exercés en production |
| UI / mobile | 10 | 6 | 6 | aucun appareil réel communiqué ; « Hébergé en France » non démontré |
| Hors ligne | 5 | 2 | 2 | #834 à confirmer sur appareil réel |
| Commercial | 5 | 1 | 1 | mentions légales bloquées |
| **Total** | **100** | **60** | **61** | |

**Score initial de la phase 6 : 61/100.** Les objectifs 70, 80, 90, 95 et 99 ne sont ni atteints ni revendiqués.

Gains possibles sur preuve, dans l'ordre de faisabilité :
- +1 infra : déploiement réel via les images CI mesuré ;
- +1 sécurité : production à jour avec #829, porte de qualité R16 ;
- +2 performance : campagne autorisée avec p95 < 500 ms à 50 utilisateurs ;
- +1 UI et +1 hors ligne : appareil Android réel ;
- +2 commercial : mentions légales et kit ;
- +1 données : définitions KPI tranchées et contrôlées par des tests.
