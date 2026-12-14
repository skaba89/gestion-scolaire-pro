# Démonstration du 26 décembre 2026 — mode d'emploi

Pour la personne qui présente. Données entièrement fictives, dans une base qui ne contient rien d'autre. Complète le
[scénario institutionnel de 20 minutes](../2026-12-26/DEMO-SCRIPT.md), dont les prérequis et les plans de secours s'appliquent ici.

## Ce que contient la démonstration

| Établissement | Identifiant | Contenu |
|---|---|---|
| **Groupe scolaire Les Flamboyants** (principal) | `demo-groupe-scolaire` | 3 cycles, 13 classes, 170 élèves |
| École primaire Les Manguiers | `demo-primaire` | 6 classes, 72 élèves |
| Collège Le Fouta | `demo-college` | 4 classes, 56 élèves |
| Lycée Le Milo | `demo-lycee` | 3 classes, 42 élèves |
| Université Les Palmiers | `demo-universite` | 5 niveaux, 80 étudiants |
| Centre de formation Le Niger | `demo-formation` | 3 années, 36 apprenants |

Chaque établissement a sept comptes : administration, direction, secrétariat, comptabilité, enseignant, parent, élève. Un
compte de plateforme voit les six. Les dates suivent le jour du chargement : il y a toujours des présences récentes et des
factures en retard. L'appel du jour n'est pas fait : il se fait en direct.

## Préparer et remettre à zéro

À faire la veille, puis une heure avant. La commande **efface les données de démonstration** et les recharge, en moins
d'une minute lors des essais.

```bash
cd backend
DEMO_SEED_ALLOW=1 DEMO_CREDENTIALS_FILE=/chemin/prive/comptes-demo.json \
    python -m scripts.seed_demo_presentation --reset
```

- Connexion à la base avec son rôle propriétaire. Le script refuse toute base qui contient un autre établissement.
- Les mots de passe changent à chaque chargement et sont dans le fichier indiqué, lisible par son seul propriétaire. Ne pas
  le projeter, ne pas le publier.
- Les comptes d'administration, de direction et de plateforme demandent un code à six chiffres si l'environnement impose la
  double authentification : ajouter la clé du fichier dans une application d'authentification **après** chaque remise à zéro.
- N'activer ni messagerie ni opérateur de paiement réels. Les adresses (`.example`) et numéros (`+224 000`) ne mènent à personne.

Contrôle avant d'entrer en salle : `/health/ready` répond 200, les comptes utilisés se connectent, le parent voit deux enfants.

## Version 10 minutes

Tout se passe dans le groupe scolaire. Ouvrir les sessions à l'avance, dans des profils de navigateur séparés.

| Temps | Compte | À faire | À dire |
|---|---|---|---|
| 0–1 | — | Présenter le problème | Cahiers, reçus papier, parents sans information |
| 1–3 | Direction | Accueil : impayés, encaissements par mois, classes sans appel | L'état de l'école en un écran |
| 3–5 | Enseignant | Faire l'appel de CP1 A, marquer une absence | L'appel d'une classe en quelques gestes |
| 5–7 | Comptabilité | Finances : encaisser le solde de la 2e tranche du premier enfant de la famille de démonstration, imprimer le reçu | Chaque franc a un reçu numéroté |
| 7–9 | Parent | Les deux enfants, les notes, la facture qui vient d'être réglée | Le parent voit la même chose que l'école |
| 9–10 | — | Proposer un pilote | Une école, une période courte, un bilan |

## Version 30 minutes

La version 10 minutes, avec ces ajouts :

| Temps | Compte | À faire |
|---|---|---|
| 10–13 | Secrétariat | Admissions : accepter une des quatre candidatures, inscrire l'élève dans une classe |
| 13–16 | Enseignant | Saisir une note de mathématiques en CP1 A |
| 16–18 | Administration | Générer le bulletin d'un élève, montrer l'emploi du temps |
| 18–20 | Direction | Annonce destinée aux parents seulement, puis la lire avec le compte parent et vérifier que l'élève ne la voit pas |
| 20–23 | Plateforme | Passer d'un établissement à l'autre : primaire, université, centre de formation |
| 23–25 | Administration du primaire | Chercher un élève du groupe scolaire : introuvable. Chaque école ne voit que ses données |
| 25–30 | — | Questions |

## Les 18 scénarios demandés

« API » : vérifié sur ce jeu de données le 14 décembre, par l'API. « E2E » : parcours automatisé dans un navigateur en CI, sur
d'autres données fictives. **Aucun de ces contrôles ne remplace la répétition à l'écran, qui reste à faire.**

| # | Scénario | Preuve actuelle |
|---:|---|---|
| 1 | Création d'un établissement | à répéter ; demande un envoi d'e-mail, préférer un établissement déjà créé |
| 2 | Année scolaire | jeu chargé avec une année et ses périodes ; à répéter |
| 3, 4 | Inscription, affectation à une classe | E2E 01 et 12 |
| 5 | Affectation d'un enseignant | jeu chargé ; à répéter |
| 6 | Emploi du temps | API (lecture) ; test : aucun enseignant dans deux classes à la même heure |
| 7 | Appel | E2E 05 |
| 8, 9 | Notes, bulletin | E2E 03 |
| 10, 11, 12 | Facture, encaissement, reçu | API ; E2E 04 et 15 |
| 13 | Portail parent | API ; E2E 09 |
| 14 | Communication ciblée | API (lecture) ; à répéter |
| 15 | Tableaux de bord | API |
| 16 | Plusieurs établissements | API : accès refusé entre écoles ; E2E 02 ; changement d'établissement à répéter |
| 17 | Intelligence artificielle | **ne pas montrer** avant le rapport de validation de l'IA |
| 18 | Hors connexion | appel hors connexion : E2E 11. Ne rien promettre d'autre, surtout pas l'encaissement |

## Ne pas promettre

- Le paiement en ligne réel : aucun compte marchand n'a été testé.
- Une capacité nationale : les mesures de charge ne l'ont pas démontrée.
- Un agrément ou une conformité juridique : rien n'a été vérifié.
- Une fonction qui n'est pas dans la version installée (relances automatiques et compte famille : seulement après leur fusion).

## Questions fréquentes

- **Que se passe-t-il sans Internet ?** L'enseignant peut faire l'appel ; il est envoyé au retour du réseau. Les paiements demandent une connexion, pour éviter les doubles encaissements.
- **Une autre école peut-elle voir nos élèves ?** Non. L'application et la base de données le bloquent chacune de leur côté.
- **Peut-on effacer un paiement ?** Non, il s'annule. Le reçu reste visible avec la mention « annulé ».
- **Peut-on reprendre nos listes Excel ?** Oui, pour les élèves : modèle fourni et contrôle avant import.
- **Un parent avec plusieurs enfants a-t-il plusieurs comptes ?** Non, un seul compte les réunit.
- **Quel est le prix ?** Répondre avec l'offre commerciale en vigueur, jamais avec les montants de la démonstration : ils sont inventés.

## Reste à faire

1. Choisir et installer l'environnement de démonstration, séparé de la production.
2. Répéter à l'écran les versions 10 et 30 minutes, chronomètre en main, sur la version candidate.
3. Prendre les captures réelles pendant cette répétition.
