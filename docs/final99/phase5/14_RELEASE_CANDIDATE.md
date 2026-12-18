# 14 — Release candidate et production (P524)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé, lecture du code et des preuves existantes.

| | PROD | REC | `main` |
|---|---|---|---|
| Code | `42cd75e9` | `b4981d78` (RC3) | `d270e3ec` (= RC3 + tests/docs) |
| Schéma | `20261213_0001` | `20261214_0004` (NUMERIC) | head `20261214_0004` |
| Santé | `/health` 200 | conteneurs `healthy` | CI verte |

Proposition : **RC4** = `main` après fusion de #829 et #828 (au minimum), puis #826, #827, #825. Étapes (chacune avec accord) : images RC4 en recette → 20 contrôles métier → 70 parcours → comparaison des totaux financiers → `images-rollback.sh preserver` → fenêtre de maintenance annoncée (migration NUMERIC, ~25 s d'interruption mesurés en recette) → production.

Aucun tag créé, aucun déploiement effectué.
