# Jour J — présentation commerciale du 26-12-2026

La présentation se fait sur la DEMO gelée `rc7-943b5d79`. Ses données sont fictives et la double authentification (MFA) y est désactivée.
Les identifiants des comptes de démonstration ne figurent pas dans ce dépôt public : ils sont rangés dans le dossier privé de la DEMO.

## La veille et le matin même

1. Lancer `verif-jour-j.sh` dans le dossier de la DEMO. Il ne fait que lire et doit afficher `=== PRÊT ===`. Il contrôle la santé de l'application, les services, l'IA, la mémoire disponible et la connexion de chaque rôle.
2. Ouvrir à l'avance **une fenêtre de navigation privée (ou un profil de navigateur) par rôle**. La connexion est limitée à 5 tentatives par minute et par adresse, et toutes les connexions passent par le même tunnel. Enchaîner les changements de rôle bloquerait la connexion pendant environ une minute.
3. Ne lancer aucune autre charge sur le serveur pendant la présentation : pas de tests, de compilations ni d'autres démos.
4. Garder `JOUR_J_PLAN_SECOURS.md` sous la main.

## Déroulé conseillé, environ 45 minutes

Les 15 étapes demandées sont couvertes. Toutes les pages citées ont été contrôlées sans défaut par les balayages des campagnes 6 et 7.

| # | Étape | Rôle | Pages |
|---|---|---|---|
| 1 | Connexion | Direction | page de connexion de l'établissement |
| 2 | Tableau de bord | Direction | Tableau de bord, Analytique, Aide à la décision |
| 3 | Établissements | Super administrateur | Plateforme › Établissements, Tableau de bord SaaS, Demandes d'abonnement (**ne pas valider** de création réelle, voir plus bas) |
| 4 | Inscription d'un élève | Secrétariat | Admissions, Inscriptions, Élèves |
| 5 | Classes | Direction | Niveaux, Salles, Listes de classe |
| 6 | Emploi du temps | Direction, puis Enseignant | Emploi du temps ; Enseignant › Mes classes |
| 7 | Présences | Enseignant | Appel, Appel par séance ; Direction › Présence en direct |
| 8 | Notes et bulletins | Enseignant, puis Direction | Notes ; Bulletins ; Parent › Bulletins |
| 9 | Frais de scolarité | Comptable | Finances |
| 10 | Paiements et reçus | Comptable, puis Parent | Finances (reçu PDF) ; Parent › Factures |
| 11 | Communication | Direction, puis Parent | Annonces, Messages ; Parent › Messages, Rendez-vous |
| 12 | Université LMD | Administration de l'université | Années universitaires, Semestres (S1, S2), Unités d'enseignement, Facultés, Programmes |
| 13 | Assistant IA | Direction | Analyses IA, ou l'assistant (voir « IA » ci-dessous) |
| 14 | Rapports et exports | Direction, Comptable | Exports, Exports comptables, Rapports ministère, Attestations PDF |
| 15 | Administration et sécurité | Direction | Utilisateurs, Sécurité, Journal d'audit, Paramètres |

### Ce qu'il faut savoir avant de montrer

- **Créations pendant la présentation.** La DEMO est gelée mais pas en lecture seule : une création y reste enregistrée. Si vous en montrez une (élève, paiement), utilisez un nom manifestement fictif. N'utilisez jamais de vraies données.
- **Paiements.** Aucun paiement réel n'est possible : le paiement en ligne n'est pas branché.
- **Notifications.** Les e-mails de la DEMO sont capturés par une boîte de test interne et ne partent jamais vers l'extérieur.
- **Université.** Le module LMD n'existe que pour l'établissement universitaire. Un établissement scolaire affiche « Module désactivé pour cet établissement : lmd », et c'est voulu : c'est une démonstration de l'isolation des modules.
- **IA.** Les réponses fondées sur des règles (aide à la navigation, simulation de reste à payer) ne dépendent pas du modèle. Exemple à taper : `simulation frais=1500000 GNF; remise=0 GNF; payé=950000 GNF`, qui doit répondre `Reste à payer : 550 000 GNF`. Les réponses rédigées, comme un message aux parents, exigent le modèle : vérifier son état avec `verif-jour-j.sh`.
- **Tableaux de bord.** Leurs chiffres sont des agrégats calculés sur les données fictives, pas des valeurs écrites en dur.

## Points à ne pas présenter comme acquis

- La MFA n'est pas activée sur la DEMO. Son fonctionnement est prouvé par la CI et par le candidat de test, pas sur la DEMO (V2-013).
- L'application mobile native (iOS, Android) n'a pas été testée sur un appareil. Seule la version web adaptée au mobile l'a été : 165 pages sans débordement.
- La tenue en charge n'est pas qualifiée pour un usage en production : les temps de réponse se dégradent dès 25 utilisateurs simultanés (campagne de performance précédente).
