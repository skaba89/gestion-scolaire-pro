# 14 — Sauvegardes, PRA, supervision (P426, P427)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Point | État | Preuve | Type |
|---|---|---|---|
| Sauvegarde locale quotidienne + copie chiffrée B2 (rclone crypt) | en place | `deploy/vps/`, cron hôte | lecture |
| Restauration en recette | **48,2 s** de l'incident au service vérifié | `docs/readiness/final99/BACKUP_RESTORE_REPORT.md` | réel |
| Sauvegardes avant mise à jour REC | 3 dumps relus (`pg_restore --list`) le 15 et le 17-12 | `~/gsp-rec/sauvegardes` | réel |
| Restauration depuis **B2** sur instance isolée | **non exécutée** | — | accord requis |
| Perte maximale (RPO) | 24 h (sauvegarde quotidienne) | — | à valider par le propriétaire |
| Alerte de supervision reçue sur incident simulé | **non prouvée** | — | canal autorisé requis |
| Disque du VPS | 73 % (26 Go libres) le 17-12 à 16 h UTC, contre 91 % le matin | `df -h /` | lecture |

## Actions restantes
Restauration B2 isolée chronométrée ; test d'alerte ; seuil d'alerte disque.
