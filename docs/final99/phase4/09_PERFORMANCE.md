# 09 — Performance (P410, P411)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).
- **Statut** : **aucune nouvelle mesure de charge en phase 4** (VPS mutualisé, swap pleine ; accord et budget de ressources requis).
- Dernière mesure de référence (phase 3, recette, outil versionné) : `docs/readiness/final99/PHASE3_AUDIT.md` (#804).

| Palier | Erreurs | p95 |
|---|---|---|
| 10 | 0 % | 162–415 ms |
| 25 | 0 % | 419–633 ms ; exports 1,2 s |
| 50 | 0 % | 0,96–1,25 s ; exports 2,1 s |
| 100 | 0–10,2 % | 1,8–30 s (arrêt automatique ; pool de connexions saturé, CPU de l'API) |

## Conclusion
Cible « p95 < 1 s » tenue jusqu'à 25 utilisateurs simultanés intensifs, **non tenue** à 50 (de peu) et à 100.
Note de performance attribuée en conséquence (voir 18).

## Actions restantes
Exports asynchrones (P412, plan + OK) ; campagne 10→100 après accord, hôte calme ; dimensionnement serveur (dépense = décision).
