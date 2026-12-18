# 17 — Score de maturité (grille de la phase 4)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`).
- Points accordés **uniquement** sur preuve exécutée et **sur `main`** : une PR non fusionnée ne rapporte rien.

| Axe | Max | Phase 4 (fin) | Phase 5 (17-12, 20 h 30) | Justification |
|---|---:|---:|---:|---|
| Fonctionnalités | 20 | 14 | 14 | inventaire A4 confirme les acquis ; absents non revendiqués |
| Qualité | 15 | 12 | 12 | CI verte ; 5 PR en cours, non fusionnées |
| Sécurité | 15 | 10 | **10** | défaut P0 sur les fichiers déposés prouvé puis **corrigé sur `main`** (#829, 21 h UTC) ; reste en production (`42cd75e9`) ; 3 P1 ouverts ; durcissement nginx à faire |
| Performance | 10 | 4 | 4 | aucune nouvelle mesure ; #827 non fusionnée |
| Données / IA | 10 | 4 | 4 | constats KPI (abandon à 0, impayés) ; aucune DPIA |
| Infra / PRA | 10 | 7 | 7 | alerte reçue (déjà comptée en fin de phase 4) |
| UI / mobile | 10 | 6 | 6 | aucun appareil réel ; #828 non fusionnée |
| Hors ligne | 5 | 2 | 2 | — |
| Commercial | 5 | 1 | 1 | mentions légales bloquées |
| **Total** | **100** | **60** | **60** | |

**60/100** (point de 21 h 15 UTC ; 59 à 20 h 30 tant que #829 n'était pas fusionnée). La phase 4 s'est close à 59 sur `main` puis 60 avec l'alerte reçue (commit `6d7125b1`, repris ici). **Gains possibles sur preuve** : +1 qualité (#826 et #827 fusionnées, CI verte), +1 UI (#828 + Android réel), +1 hors ligne (Android réel), +2 performance (campagne autorisée p95 < 500 ms à 50), +2 commercial (mentions légales, kit). Les objectifs 80, 85, 90, 95 et 99 ne sont pas atteints et ne sont pas revendiqués.
