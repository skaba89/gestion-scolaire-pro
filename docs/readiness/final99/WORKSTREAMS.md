# FINAL99 — registre des chantiers

Mis à jour le 14 décembre 2026. Les PR existantes sont conservées au lieu d'ouvrir des branches `final99/*` en double.

## Chantiers

| Chantier | État | PR ou branche | Suite |
|---|---|---|---|
| P01 CI/CD | en cours | correctif du parcours 23 (#765, fusionnée) | surveiller la stabilité |
| P02 Audit et utilisateurs | fusionné | #765 | — |
| P03 RLS | fusionné | #759 | déploiement sur accord |
| P04 Requêtes | en cours | #759, #771 | notes, statistiques de présence |
| P05 Exports | audité en partie | — | génération asynchrone des gros volumes |
| P06 Charge | outil prêt | — | hôte calme ou dédié |
| P07 Relances manuelles | développé | #766 | relecture |
| P08 Compte famille | développé | #767 | reçu famille imprimable |
| P09 Relances automatiques | développé, éteint par défaut | #768 | recette avec fournisseur de test |
| P10 UI/UX | commencé | #772 | audit aux six largeurs, 5 langues |
| P11 Hors connexion | non commencé | — | actualiser l'audit PWA |
| P12 Passerelle IA | non commencé dans ce programme | — | analyse d'impact à approuver |
| P13 Sauvegarde | restauration rejouée en recette le 14 décembre ; fichiers déposés ajoutés à la copie | #776 | déploiement, réduire la perte maximale de 24 h |
| P14 Démonstration | données, comptes et scripts prêts | #775 | environnement, répétition à l'écran, captures |
| Montants exacts | développé | #774 | relecture, répétition en recette avant production |
| P15 Qualification finale | à la fin | — | dépend de tout le reste |

## Fichiers réservés et ordre de fusion

| Ordre | PR | Fichiers principaux | Dépend de |
|---:|---|---|---|
| — | #765 | fusionnée le 14 décembre | — |
| — | #759 | fusionnée le 14 décembre | — |
| 3 | #769 | `payments.py`, `models/payment.py` | #759 |
| 4 | #770 | `analytics.py` | — |
| 5 | #771 | `attendance.py` | — |
| 6 | #772 | `ClassDetailModal.tsx`, accueil public | — |
| 7 | #766 | `payments.py`, `debt_reminders.py` | — |
| 8 | #767 | `family_account.py`, `parents.py` | #766 |
| 9 | #768 | `automatic_reminders.py`, `tasks.py` | #759, #769, #766 |
| 10 | #774 | migration des montants, `payments.py`, `parents.py`, `inventory.py` | #767, #768 et leurs dépendances |

`main` impose un historique linéaire et des branches à jour : « Create a merge commit » est refusé, et chaque fusion
oblige à relancer la CI des autres PR. #764, #767 à #770, #772, #774 à #776, #780 et #781 sont donc regroupées sur la branche
`chore/final99-lot`, à fusionner en une fois avec « Squash and merge ». #766, #771, #773, #777 et #778 sont déjà dans `main`.

#775 (démonstration) et #776 (sauvegarde) sont indépendantes : elles peuvent être fusionnées à tout moment.

#764 est le plan des PR #766 à #768.

## Migrations

Une seule chaîne : `20261213_0002` (`main`, #759) → `20261214_0002` (#769) → `20261214_0003` (#768) → `20261214_0004` (#774).
Montée, descente et remontée vérifiées sur base neuve pour les trois dernières. Celle de #774 demande une courte interruption :
l'ancienne version de l'application refuse le nouveau schéma. Toute nouvelle migration se place à la suite.

## Règles

Pas de fusion automatique, pas de production, pas de donnée réelle. Suites complètes sur la CI ; sur le serveur partagé,
seulement des tests ciblés, à un processeur et priorité basse.
