# Sauvegarde et restauration — exercice du 14 décembre 2026

Recette (REC) `gsp-rec`, version `3f5a0c98`, données fictives. Restauration dans une instance distincte, supprimée ensuite.
Production non touchée. Remplace la preuve du 12 décembre, valable jusqu'au 15.

## Base de données

| Contrôle | Résultat |
|---|---|
| `pg_dump` réel puis `pg_restore --exit-on-error` | réussi, sans erreur |
| Empreinte source et restaurée (effectifs, sommes, factures, paiements, élèves, comptes, nombre de lignes par table) | identique, 141 695 lignes |
| Tables sous RLS forcée, politiques | 136 et 136 |
| Lecture avec le rôle restreint : sans école choisie, puis données d'une autre école | 0 ligne, 0 ligne |
| Écart entre factures et paiements, avant et après de nouveaux encaissements | 0 |
| Écriture faite après la sauvegarde | absente, comme attendu |
| Version du schéma | `20261213_0001`, à jour |
| Parcours par l'API sur l'instance restaurée | réussis |
| **Durée, de l'incident déclaré au service vérifié** | **48,2 s** |

Cette durée est celle d'une petite base, sur un serveur déjà prêt. Elle ne comprend ni la remise en route d'un serveur
neuf, ni le téléchargement de la copie distante.

**Perte maximale en production : environ 24 h**, car la base est sauvegardée une fois par jour, à minuit. La réduire est une
décision à prendre (sauvegardes plus fréquentes ou archivage continu).

## Fichiers déposés

**Défaut trouvé** : la copie distante ne contenait que la base, pas les photos, justificatifs et devoirs. Le stockage de
production était vide au moment du contrôle : rien n'a été perdu.

Corrigé par `backend/scripts/documents_archive.py`, ajouté à la copie de nuit. Essai sur les instances ci-dessus :

| Contrôle | Résultat |
|---|---|
| 40 fichiers fictifs (8 Mo) exportés puis restaurés | 40 restaurés en 3,4 s, manifestes (noms, tailles, types, empreintes) identiques |
| Restauration dans un stockage non vide | refusée, rien d'écrit |
| Archive tronquée | refusée à la vérification |

**La correction ne protège la production qu'après son déploiement**, et une première nuit à contrôler.

## Pas couvert

- Redis : il contient la file des tâches et des données temporaires. Une tâche en attente peut être perdue.
- Restauration de la vraie sauvegarde distante : `deploy/vps/scripts/exercice-restauration.sh`, sur accord.
- Remise en route complète sur un serveur neuf, jamais chronométrée.
- Relecture humaine de ce rapport.
