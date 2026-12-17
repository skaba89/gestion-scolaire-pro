# 19 — Registre des risques

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| # | Risque | Probabilité | Impact | Mitigation | Propriétaire |
|---:|---|---|---|---|---|
| 1 | Hôte unique partagé avec 5 autres produits (CPU, swap pleine, disque) | élevée | élevé | séquencer les charges ; seuil disque ; plan d'hébergement dédié (dépense) | propriétaire |
| 2 | Saturation au-delà de 50 utilisateurs simultanés | moyenne | élevé | exports asynchrones ; dimensionnement | technique |
| 3 | Restauration B2 prouvée seulement sur une base presque vide (17-12 : RTO 19 s) ; fichiers déposés non restaurés | moyenne | élevé | refaire l'exercice dès les premières données réelles ; restaurer l'archive des documents | technique |
| 4 | Absence de mentions légales et de contrat | certaine | élevé (juridique) | informations éditeur, validation juridique | propriétaire |
| 5 | Données de mineurs vers une IA externe | faible (aucun envoi constaté) | critique | DPIA ; mode `dsig_only` par défaut à décider | propriétaire |
| 6 | Mobile Money non éprouvé en réel | certaine avant contrats | élevé | transaction de test autorisée, réconciliation | propriétaire |
| 7 | Interruption à la mise en production (NUMERIC) | certaine, courte | moyen | fenêtre annoncée ; répétée en REC (25,5 s le 15-12) | technique |
| 8 | Mot de passe de la base de démo affiché par erreur pendant la session | — | faible (démo locale, données fictives) | rotation à faire | technique |
