# 04 — Suivi des pull requests (phase 5)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).
- Toutes en **brouillon**, ouvertes par la phase 5, aucune fusionnée : la fusion attend l'accord du propriétaire. CI : 6 contrôles requis.

| PR | Lot | Objet | Fichiers prod. | Tests (réels) | CI |
|---|---|---|---:|---|---|
| #825 | P502 | reçu PDF familial vérifié avec `pypdf` au lieu d'être ignoré | 0 | via CI PostgreSQL | en cours |
| #826 | P512 | journaux IA sans e-mail, erreur de flux neutre | 1 | 3 tests échouent sur `main`, 24/24 passent | en cours |
| #827 | P506 | N+1 `/parents/children/` : 8 → 3 requêtes pour 6 enfants | 1 | `assert 8 == 3` sur `main` ; 17 passed | en cours |
| #828 | P522 | valeurs inventées retirées du tableau de décision | 1 | vitest en échec sur `main` (« 14.2k ») ; passe ; ESLint 0 erreur ; tsc OK | en cours |
| #829 | P505 | type de fichier déposé = type détecté | 2 | `'text/html' == 'image/png'` sur `main` ; 115 passed | en cours |
| (cette PR) | P501–P525 | rapports de phase 5 + reprise du commit `6d7125b1` (alerte reçue, phase 4) | 0 | — | — |

Ordre de fusion proposé : #829 (sécurité), #828 (démo), #826, #827, #825, puis les rapports. Aucune ne touche une migration.
