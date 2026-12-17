# 11 — Hors ligne et mobile (P419, P420)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Contrôle | Résultat | Type |
|---|---|---|
| Confidentialité hors ligne (parcours 10) | PASS | réel, Chromium émulé |
| Pointage hors ligne puis synchronisation (parcours 11) | PASS | réel, Chromium émulé |
| Écrans en largeur mobile 390 px (parcours 18, 19) | PASS | émulation |
| Appareil Android réel | **non exécuté** (appareil annoncé le 18-12) | — |
| iPhone / iPad réel | **non exécuté** | — |

Une émulation navigateur n'est pas un test sur appareil réel.

## Actions restantes
Sur appareil réel : connexion, menus par rôle, scan de badge à la caméra, présences hors ligne puis resynchronisation, lisibilité ; consigner modèle, version d'Android et navigateur.
