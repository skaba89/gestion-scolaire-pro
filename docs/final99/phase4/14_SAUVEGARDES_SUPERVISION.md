# 14 — Sauvegardes, PRA, supervision (P426, P427)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Point | État | Preuve | Type |
|---|---|---|---|
| Sauvegarde locale quotidienne + copie chiffrée B2 (rclone crypt) | en place | `deploy/vps/`, cron hôte | lecture |
| Restauration en recette | **48,2 s** de l'incident au service vérifié | `docs/readiness/final99/BACKUP_RESTORE_REPORT.md` | réel |
| Sauvegardes avant mise à jour REC | 3 dumps relus (`pg_restore --list`) le 15 et le 17-12 | `~/gsp-rec/sauvegardes` | réel |
| Restauration depuis **B2** sur instance isolée | **RÉUSSIE** le 17-12 à 17 h 20 UTC (accord) : dump `schoolflow-20261217.sql.gz` téléchargé et déchiffré en 3 s, restauré en 5 s sans erreur, révision `20261213_0001` = prod, 136 tables RLS FORCE = prod, rôle restreint fail-closed, 0 orphelin, 0 écart facture/paiement ; **RTO technique 19 s, RPO 17 h** (max ≈ 24 h). Précédent exercice B2 réussi le 03-12. | `deploy/vps/scripts/exercice-restauration.sh --comparer-prod` ; rapport `/var/log/schoolflow-restore-drill/exercice-20261217-171917.md` (copie `~/gsp-rec/evidence/restauration-b2-20261217/`) | réel |
| Limite de l'exercice B2 | la production ne contient encore **aucun élève** (1 établissement, 2 comptes) : le volume n'est pas représentatif ; le volume est couvert par la restauration REC (48,2 s) ; l'archive des fichiers déposés (MinIO) n'est pas restaurée par ce script | — | — |
| Perte maximale (RPO) | 24 h (sauvegarde quotidienne) | — | à valider par le propriétaire |
| Canal d'alerte de supervision | **prouvé de bout en bout** le 17-12 à 19 h 30 UTC (accord) : jusque-là, `ALERT_EMAIL` absent, les alertes réelles déjà émises (journal : disque 08 h 40, copie distante 12 h 31 → 12 h 35, retour disque 14 h 30) partaient vers le compte expéditeur lui-même et n'étaient pas lues ; destinataire ajouté après copie de sauvegarde de la configuration (`.env.docker.bak-20261217T192929Z`), e-mail de test `surveillance.py --test-email` envoyé et **réception confirmée par le propriétaire** | journal `/var/log/schoolflow-surveillance.log` ; confirmation écrite du propriétaire | réel |
| Alerte reçue sur incident simulé (panne provoquée) | **non jouée** | — | non exécuté |
| Bruit d'alerte | le contrôle « copie distante » bascule brièvement (alerte puis retour en 4 min) | journal | lecture |
| Disque du VPS | 73 % (26 Go libres) le 17-12 à 16 h UTC, contre 91 % le matin | `df -h /` | lecture |

## Actions restantes
Restauration des fichiers déposés depuis B2 ; refaire l'exercice B2 dès que la production contient des données réelles ; alerte sur panne simulée (avec accord) ; réduire le bruit du contrôle « copie distante » ; seuil d'alerte disque.
