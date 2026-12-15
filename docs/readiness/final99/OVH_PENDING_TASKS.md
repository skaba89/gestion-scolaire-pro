# F19 — Tâches en attente d'accès OVH

Référence : `main` `8fe22a2c`, 15 décembre 2026. Détail technique, prérequis et garde-fous : [`ovh-pending/OVH_EXECUTION_GUIDE.md`](ovh-pending/OVH_EXECUTION_GUIDE.md).

Aucune des 15 opérations ci-dessous n'a été exécutée avec un accès VPS OVH réel : cette session n'a ni SSH, ni VPS, ni identifiants de production. Les scripts de `ovh-pending/` sont écrits, testés à vide (le garde-fou d'absence d'accès a été vérifié : chacun s'arrête en `PENDING_OVH_ACCESS`, code retour `0`, sans connexion réseau) et prêts à être exécutés par un opérateur humain disposant de l'accès réel.

| # | Tâche | État | Pourquoi |
|---:|---|---|---|
| 1 | Préflight lecture seule | PENDING_OVH_ACCESS | pas d'accès SSH |
| 2 | Vérification DNS/TLS | PENDING_OVH_ACCESS | pas d'accès SSH |
| 3 | Inventaire réel du VPS | PENDING_OVH_ACCESS | pas d'accès SSH |
| 4 | Sauvegarde avant déploiement | PENDING_OVH_ACCESS | pas d'accès SSH |
| 5 | Contrôle d'intégrité des sauvegardes | PENDING_OVH_ACCESS | pas d'accès SSH |
| 6 | **Restauration réelle depuis Backblaze B2** | PENDING_OVH_ACCESS | pas d'accès SSH + clés B2 détenues par l'opérateur ; lacune déjà signalée dans `BACKUP_RESTORE_REPORT.md` |
| 7 | Simulation des migrations restantes | PENDING_OVH_ACCESS | pas d'accès SSH |
| 8 | Application réelle des migrations | PENDING_OVH_ACCESS | pas d'accès SSH + confirmation explicite requise |
| 9 | Déploiement d'une Release Candidate identifiée | PENDING_OVH_ACCESS | pas d'accès SSH + confirmation explicite requise |
| 10 | Contrôle après déploiement (santé, journaux, balayage GET) | PENDING_OVH_ACCESS | pas d'accès SSH + compte de test dédié à créer |
| 11 | **Référence de performance sur le vrai matériel OVH** | PENDING_OVH_ACCESS | pas d'accès SSH ; les chiffres existants (`WAVE-2026-12-13-REC-EVIDENCE.md`) viennent de la recette, pas du matériel réel |
| 12 | Contrôle de durcissement sécurité | PENDING_OVH_ACCESS | pas d'accès SSH |
| 13 | Exercice de retour arrière réel | PENDING_OVH_ACCESS | pas d'accès SSH + confirmation explicite requise |
| 14 | **Remise en route chronométrée sur VPS neuf** | PENDING_OVH_ACCESS | pas d'accès SSH + VPS jetable dédié à obtenir ; jamais chronométrée à ce jour (`BACKUP_RESTORE_REPORT.md` § Pas couvert) |
| 15 | Qualification finale (agrégation des preuves 1–14) | PENDING_OVH_ACCESS | dépend de 1–14 |

## Autorisations à obtenir (récapitulatif)

- Accès SSH + sudo au VPS de production.
- Clés de déchiffrement Backblaze B2 (déjà détenues par l'opérateur, jamais régénérées ici).
- Accord sur une fenêtre de déploiement/retour arrière réel (impact utilisateur).
- Un VPS OVH jetable séparé pour l'essai de remise en route (tâche 14).
- Un compte de test dédié, jamais un compte réel d'établissement (tâche 10).

## Ce que ce rapport n'affirme pas

Aucun score, aucune maturité « en production » n'est attribué sur la base de ce rapport : tant que les 15 tâches restent `PENDING_OVH_ACCESS`, le volet production réelle de F19 reste non démontré. Voir `FINAL_MATURITY_SCORE.md` / `FINAL_GO_NO_GO.md` (à venir) pour la distinction entre maturité démontrée et maturité en attente de validation externe.
