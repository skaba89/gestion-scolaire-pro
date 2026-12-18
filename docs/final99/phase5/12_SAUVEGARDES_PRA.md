# 12 — Sauvegardes, PRA, supervision (P523)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé, lecture du code et des preuves existantes.

| Point | État | Preuve | Type |
|---|---|---|---|
| Restauration PostgreSQL depuis B2 | réussie le 17-12 (RTO 19 s, RPO 17 h) sur une base presque vide | phase 4, 14 | réel |
| Restauration REC (volume représentatif) | 48,2 s | phase 4, 14 | réel |
| **Alerte de supervision reçue** | `ALERT_EMAIL` ajouté en production le 17-12 à 19 h 29 UTC (accord, copie de sauvegarde `.env.docker.bak-20261217T192929Z`, droits 600), e-mail de test envoyé, **réception confirmée par le propriétaire** ; auparavant, les alertes réelles partaient vers le compte expéditeur lui-même | journal `/var/log/schoolflow-surveillance.log` ; confirmation du propriétaire | réel |
| Alerte sur panne simulée | non jouée | — | non exécuté |
| Bruit | le contrôle « copie distante » bascule brièvement (alerte puis retour en 4 min) | journal | lecture |
| Alertes CPU / RAM / certificats | absentes (contrôles : API, dump local, copie distante, disque) | `surveillance.py` | lecture |
| Documents MinIO depuis B2 | non restaurés | — | non exécuté |
| Plan de reprise sur nouveau serveur | non rédigé/éprouvé | — | — |
| Rotation du mot de passe de la base de démo | à faire (démo locale, données fictives) | — | accord |

Le rapport 14 de la phase 4 est mis à jour dans cette PR (le commit `6d7125b1` avait été poussé après la fusion de #821).
