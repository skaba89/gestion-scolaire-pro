# 19 — Risques restants

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`).

| # | Risque | Probabilité | Impact | Mitigation | Propriétaire |
|---:|---|---|---|---|---|
| 1 | Hôte unique mutualisé, swap pleine | élevée | élevé (6 produits) | séquencement ; plan de capacité (dépense) | propriétaire |
| 2 | Défaut sur les fichiers déposés exploitable en production tant que #829 n'est pas déployée | moyenne (dépôt public sans compte) | élevé (session administrateur) | fusion #829, déploiement, durcissement nginx | propriétaire + technique |
| 3 | 3 défauts sécurité P1 (second facteur, inscription publique, rôles) | moyenne | élevé | plans à valider | technique |
| 4 | Saturation au-delà de 50 utilisateurs | moyenne | élevé | plan A2, campagne autorisée | technique |
| 5 | Données de mineurs : anonymisation et export incomplets | certaine (lacune) | élevé (juridique) | option B après décisions | propriétaire |
| 6 | Promesses publiques inexactes (hébergement, Stripe, valeurs inventées) | certaine | élevé (confiance, juridique) | #828 + plans | propriétaire |
| 7 | Absence de mentions légales et de contrat | certaine | élevé | informations DSIG | propriétaire |
| 8 | IA : erreurs de calcul du modèle | élevée si activée | moyen | calculs SQL déterministes ; IA inactive en production | technique |
| 9 | Mobile Money non éprouvé, pas de remboursement | certaine | élevé (commercial) | contrats, essai autorisé | propriétaire |
| 10 | Interruption à la mise en production (NUMERIC) | certaine, courte | moyen | fenêtre annoncée (~25 s) | technique |
