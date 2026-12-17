# Catalogue produit — Gestion Scolaire Pro (Academy Guinéenne)

> **Brouillon V28 (2026-12-16) : à faire valider par la direction commerciale.**
> Le catalogue ne décrit que ce qui existe dans le code de `main`. La colonne « État » indique jusqu'où chaque fonction a été prouvée.
> Les identités de l'éditeur, le contact et les conditions contractuelles restent à fournir : voir [CONFORMITE_ET_APPROBATIONS.md](CONFORMITE_ET_APPROBATIONS.md).

## En une phrase

Un logiciel de gestion scolaire en ligne, pour les établissements guinéens de la maternelle à l'université. Il réunit la scolarité, les présences, les notes et bulletins, la facturation, le portail des parents et la communication. Chaque établissement est isolé des autres jusque dans la base de données (RLS PostgreSQL ; preuves du 14-12 en attente de relecture humaine).

## À qui il s'adresse

Neuf profils d'établissement sont prévus (`backend/app/core/education_catalog.py`). Chacun active ses modules et ses niveaux par défaut :

| Profil | Découpage de l'année | Mot employé |
|---|---|---|
| Maternelle | trimestres | élève |
| Primaire, collège, lycée | trimestres | élève |
| Université, école supérieure (LMD) | semestres | étudiant |
| Centre de formation, formation professionnelle | libre | apprenant |
| Établissement mixte multi-cycles | par cycle | apprenant |

## Modules

Sens de la colonne « État » :
- **Démontré** : parcours réussi pendant la répétition de démonstration V27 du 2026-12-16, sur données fictives, dans un navigateur émulé.
- **Code présent** : fonction écrite et testée automatiquement, mais pas démontrée en V27.
- **Partiel** : une partie du parcours manque.

| Module | Contenu | État |
|---|---|---|
| Socle (toujours actif) | Comptes, rôles, double authentification, finances, notifications (annonces dans l'application), audit, rapports | Démontré, sauf envois de notifications externes (aucun envoi réel) |
| Scolarité | Années, périodes, niveaux, classes, matières, inscriptions, affectations | Démontré |
| Enseignants | Fiches et comptes enseignants | Démontré, après le correctif #811 fusionné le 16-12 |
| Emploi du temps | Créneaux par classe | Démontré en consultation |
| Présences | Appel par l'enseignant, statistiques | Démontré |
| Présences hors ligne | Appel sans réseau, envoi automatique au retour du réseau, sans doublon | Démontré sur la démo, dans un navigateur émulé uniquement : **à valider sur téléphones et tablettes réels** (#810 fusionnée, #814 en cours de fusion) |
| Notes et évaluations | Saisie, moyennes | Démontré |
| Bulletins | Génération PDF | Démontré ; correctif d'aperçu #812 en cours de fusion |
| Facturation | Factures, lignes de frais, échéanciers | Démontré |
| Encaissement | Paiement en espèces et par virement, reçu familial | Démontré |
| Reçu de paiement individuel | — | **Partiel** : pas de bouton de téléchargement dans l'interface |
| Mobile Money | Passerelles CinetPay, PayTech, Wave, Orange Money ; initiation idempotente | **Non disponible** : code présent, jamais essayé avec un opérateur réel ; prévu après contrats et essais en bac à sable |
| Portail parent | Notes, présences, factures des enfants | Démontré |
| Communication | Annonces ciblées ; e-mail, WhatsApp, push, SMS selon les comptes configurés | Annonces démontrées, **aucun envoi réel** |
| Tableaux de bord | Indicateurs de l'établissement et de la plateforme | Démontré |
| Multi-établissements | Plusieurs établissements isolés, vue plateforme | Démontré ; isolation vérifiée en démonstration, relecture humaine des preuves RLS attendue |
| Assistance IA | Assistant pour parents et administration | **Partiel** : réservée aux données fictives tant que la DPIA n'est pas validée |
| Admissions, devoirs, cours en ligne, bibliothèque, vie scolaire, RH, stocks | — | Code présent |
| Semestres et crédits LMD | — | Code présent |
| Référentiels de compétences | — | Non disponible (marqué indisponible dans le catalogue) |
| Tutelle (ministère, inspection, région, préfecture, commune) | Rôles institutionnels en lecture | Code présent |

## Caractéristiques transverses

- **Langues de l'interface :** français, anglais, espagnol, arabe (de droite à gauche) et chinois.
- **Mobiles :** l'application web peut s'ajouter à l'écran d'accueil d'un téléphone (PWA). Une application Capacitor existe dans le code, sans publication sur les magasins. **Aucun essai sur appareil réel** : la démonstration V27, y compris l'appel hors ligne, a été jouée dans un navigateur émulé. Le fonctionnement « sur tous les appareils » n'est pas revendiqué.
- **Sécurité :**
  - chiffrement **en transit** (HTTPS/TLS, Let's Encrypt) ; **pas de chiffrement applicatif des données en base** (ni AES ni autre) ;
  - isolation par établissement au niveau PostgreSQL (Row-Level Security, rôle applicatif sans contournement), preuves à relire par un humain ;
  - permissions par rôle (16 rôles) ;
  - double authentification ;
  - journal d'audit.
- **Fonctionnement sans IA :** les fonctions scolaires ne dépendent pas de l'IA (scénario V27 n° 17).
- **IA :** en mode `dsig_only`, seule la passerelle locale DSIG est appelée. **Le mode par défaut du code est `external`** : le mode retenu doit être fixé explicitement par l'exploitant. Données fictives uniquement tant que la DPIA n'est pas validée.
- **Sauvegardes :** dump quotidien et copie chiffrée hors site (rclone `crypt` vers Backblaze B2, `deploy/vps/scripts/sauvegarde-distante.sh`) une fois configurée. La restauration a été exercée en recette le 14-12, relecture humaine attendue.

## Offres

Source : `backend/app/services/plan_catalog.py`, grille du 2026-10-26.

Toutes les offres comprennent toutes les fonctionnalités : seules les limites changent. Il n'existe pas d'offre gratuite, mais un essai de 30 jours avec les limites Standard. Les prix sont en euros, payables en GNF au taux du jour, par virement. Le paiement par Mobile Money n'est **pas encore disponible**.

Les colonnes « Utilisateurs », « Stockage » et « Requêtes IA » sont des **limites contractuelles du plan**, pas une capacité de charge mesurée. « Illimité » ne signifie pas que la plateforme supporte un nombre quelconque d'utilisateurs simultanés.

| Offre | Effectifs | Mensuel | Annuel (2 mois offerts) | Utilisateurs (comptes) | Stockage | Requêtes IA |
|---|---|---|---|---|---|---|
| Standard | jusqu'à 500 | 49,99 € | 499,90 € | 50 | 10 Go | 500 |
| Medium | 501 à 999 | 99,99 € | 999,90 € | 100 | 25 Go | 1 500 |
| Premium | 1 000 et plus, un établissement | 499,99 € | 4 999,90 € | illimité | 100 Go | 5 000 |
| Entreprise | plusieurs établissements | sur devis | sur devis | illimité | sur devis | sur devis |

À confirmer par la direction : TVA ou taxes applicables, taux de change de référence, conditions de résiliation.

## Ce que le catalogue ne promet pas

- Aucune certification ni homologation officielle n'est revendiquée.
- La capacité de charge (nombre d'utilisateurs simultanés) n'est pas qualifiée. Dernières mesures de recette (non qualifiées, hors production) : p95 d'environ 1 s à 50 utilisateurs simultanés, dégradation nette à 100. Aucune capacité n'est garantie. Voir `docs/readiness/2026-12-26/`.
- Paiements Mobile Money et envois de SMS ou WhatsApp réels : pas avant les contrats opérateurs et les essais en bac à sable.
- IA sur des données réelles d'élèves : pas avant la validation de la DPIA.
- Chiffrement des données en base (AES ou autre) : non disponible.
- Fonctionnement hors ligne sur téléphones et tablettes réels : à valider.
- Aucune référence client ni témoignage n'est cité : il n'en existe pas de vérifiable à ce jour.
