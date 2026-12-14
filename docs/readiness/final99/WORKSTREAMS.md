# FINAL99 — registre des chantiers

Mis à jour le 14 décembre 2026. Les PR existantes sont conservées au lieu d'ouvrir des branches `final99/*` en double.

## Chantiers

| Chantier | État | PR ou branche | Suite |
|---|---|---|---|
| P01 CI/CD | en cours | correctif du parcours 23 dans #765 | fusionner #765 en premier |
| P02 Audit et utilisateurs | développé | #765 | relecture |
| P03 RLS | développé | #759 | relecture humaine obligatoire |
| P04 Requêtes | en cours | #759, #771 | notes, statistiques de présence |
| P05 Exports | audité en partie | — | génération asynchrone des gros volumes |
| P06 Charge | outil prêt | — | hôte calme ou dédié |
| P07 Relances manuelles | développé | #766 | relecture |
| P08 Compte famille | développé | #767 | reçu famille imprimable |
| P09 Relances automatiques | développé, éteint par défaut | #768 | recette avec fournisseur de test |
| P10 UI/UX | commencé | #772 | audit aux six largeurs, 5 langues |
| P11 Hors connexion | non commencé | — | actualiser l'audit PWA |
| P12 Passerelle IA | non commencé dans ce programme | — | analyse d'impact à approuver |
| P13 Sauvegarde | non commencé dans ce programme | — | rejouer la restauration |
| P14 Démonstration | non commencé dans ce programme | — | environnement, scripts 10 et 30 minutes |
| P15 Qualification finale | à la fin | — | dépend de tout le reste |

## Fichiers réservés et ordre de fusion

| Ordre | PR | Fichiers principaux | Dépend de |
|---:|---|---|---|
| 1 | #765 | `audit.py`, `users.py`, écrans d'audit | — |
| 2 | #759 | migration RLS | relecture humaine |
| 3 | #769 | `payments.py`, `models/payment.py` | #759 |
| 4 | #770 | `analytics.py` | — |
| 5 | #771 | `attendance.py` | — |
| 6 | #772 | `ClassDetailModal.tsx`, accueil public | — |
| 7 | #766 | `payments.py`, `debt_reminders.py` | — |
| 8 | #767 | `family_account.py`, `parents.py` | #766 |
| 9 | #768 | `automatic_reminders.py`, `tasks.py` | #759, #769, #766 |

#764 est le plan des PR #766 à #768.

## Migrations

Une seule chaîne : `20261213_0001` (`main`) → `20261213_0002` (#759) → `20261214_0002` (#769) → `20261214_0003` (#768).
Montée, descente et remontée vérifiées sur base neuve pour les deux dernières. Toute nouvelle migration se place à la suite.

## Règles

Pas de fusion automatique, pas de production, pas de donnée réelle. Suites complètes sur la CI ; sur le serveur partagé,
seulement des tests ciblés, à un processeur et priorité basse.
