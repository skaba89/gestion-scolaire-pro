# FINAL99 V3 — GO / NO-GO (25-12-2026)

| Décision | Verdict | Motif |
|---|---|---|
| Présentation du 26-12 | **GO sous conditions** | DEMO qualifiée sans défaut applicatif (campagne 7 : isolation 13/13, 411 et 402 contrôles) ; IA de nouveau opérationnelle. Conditions : `verif-jour-j.sh` affiche PRÊT le 26-12 au matin ; **aucun test lourd d'un autre projet sur le VPS pendant la présentation** (sous saturation, des pages dépassent 30 s) |
| DEMO (nouvelle promotion) | **NO-GO jusqu'au 26-12** | gel décidé par le propriétaire ; V2-021 attend la prochaine promotion |
| Production | **NO-GO** | V2-013 (P1) non vérifiée sur la DEMO ; performance non qualifiée (dégradation dès 25 utilisateurs) ; chantiers P06 à P14 non exécutés ; score de 67/100 |

## Conditions du GO production, selon le cahier des charges

- 6 contrôles CI verts : **atteint** (`f93d1130`).
- 0 anomalie P0, P1 ou P2 ouverte : **non atteint**. V2-013 est vérifiée en CI et sur le candidat, mais pas sur la DEMO.
- Deux campagnes propres consécutives : **non atteint au sens strict**. La campagne 6 est propre. La campagne 7 a révélé V2-022 (environnement), corrigée en cours de campagne, avec des résultats applicatifs identiques à la campagne 6.

## Actions qui demandent une autorisation

1. Après la présentation, arrêter l'IA locale sur OVH (consigne déjà donnée par le propriétaire).
2. Après le 26-12, promouvoir V2-021 sur la DEMO.
3. Après le 26-12, clore V2-013 sur la DEMO avec un compte fictif dédié et la MFA activée.
4. Ouvrir à la DEMO l'accès à DSIG AI Gateway sur Contabo : clé dédiée et route `/v1/chat/stream`, à faire côté Contabo.
5. Activer la protection de la branche main sur GitHub, avec les 6 contrôles obligatoires.
