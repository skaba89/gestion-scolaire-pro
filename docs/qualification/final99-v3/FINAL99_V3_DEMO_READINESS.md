# FINAL99 V3 — préparation de la DEMO

| Contrôle | État au 25-12 |
|---|---|
| Version | `rc7-943b5d79` (gel) |
| Services | 8 services applicatifs sains, IA relancée à 06:40 UTC |
| Connexion des 8 rôles | OK (`verif-jour-j.sh`) |
| Campagne 7 | 0 défaut applicatif ; V2-022 corrigée |
| Script jour J | corrigé : il affichait PRÊT même si un rôle échouait. Il exige maintenant 8 connexions sur 8 et aucun ÉCHEC |
| Réserve | hôte partagé saturé par un autre projet (R-01) |

À faire le 26-12 au matin : vérifier la charge de l'hôte, puis `verif-jour-j.sh`, qui doit afficher PRÊT.
