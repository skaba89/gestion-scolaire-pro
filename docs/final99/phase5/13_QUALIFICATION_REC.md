# 13 — Qualification REC

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé, lecture du code et des preuves existantes.

- REC = RC3 `b4981d78`, `healthy` depuis le 17-12 (`docker ps`, 20 h UTC). Dernière qualification : 20/20 contrôles métier, 70/70 parcours (69 + parcours 19 rejoué après correction des données) — phase 4, 06.
- `main` `d270e3ec` : E2E 70/70 en CI (12,6 min, run 50140489929).
- Les correctifs de phase 5 (#825–#829) **ne sont pas en recette**. Après leur fusion : RC4, mise à jour de la recette (accord), contrôles métier et 70 parcours rejoués sur base réutilisée.
