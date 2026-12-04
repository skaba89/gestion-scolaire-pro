# Inventaire fonctionnel vérifié — 4 décembre 2026

Référence : `main` `fe11acde4d57a7e9c13ee306bb10a4b51d16ff90`.
Un fichier, une route ou une page prouve la présence de code. Seuls les tests
exécutés prouvent un comportement.

## Fonctionnalités démontrées par la CI

| Domaine | État | Preuves |
|---|---|---|
| Multi-tenant et rôles | Implémenté et testé | parcours E2E isolation, tests PostgreSQL RLS |
| Utilisateurs et MFA | Implémenté et testé | `auth.py`, `mfa.py`, tests MFA et sessions |
| Années, niveaux, classes et matières | Implémenté et testé | endpoints académiques, parcours règles académiques |
| Élèves et inscriptions | Implémenté et testé | parcours inscription, concurrence, réinscription et transfert |
| Admissions | Implémenté et testé | parcours candidature vers élève et inscription |
| Notes et évaluations | Implémenté et testé | parcours enseignant, tests de règles et de périmètre |
| Bulletins et PDF | Implémenté et testé | parcours notes-bulletin, tests de calcul serveur |
| Absences | Implémenté et testé | parcours enseignant et synchronisation hors ligne |
| Factures et encaissements | Implémenté et testé | paiement simulé, annulation et export |
| Portail parent | Implémenté et testé partiellement | notes, bulletins, factures, rendez-vous |
| Portail enseignant | Implémenté et testé | classes, notes, absences, devoirs |
| Portail étudiant | Implémenté et testé partiellement | emploi du temps, notes, e-learning, devoirs |
| Portails direction et administration | Implémenté et testé partiellement | tableaux de bord et navigation multi-rôles |
| E-learning | Implémenté et testé | leçons et inscriptions E2E |
| Communication interne | Implémenté et testé partiellement | messages, forums et rendez-vous |
| Site public et formulaires | Implémenté et testé | admissions, contact, pages publiques |
| Import et export | Implémenté et testé | imports, exports comptables et scolaires |
| Audit et RGPD | Implémenté partiellement | routes, pages et tests ciblés |
| Offline/PWA | Implémenté et testé partiellement | confidentialité locale et reprise des présences |

## Capacités présentes mais non qualifiées de bout en bout

| Capacité | Statut | Preuve manquante |
|---|---|---|
| WhatsApp réel | P0 ouvert | idempotence de relance et résultat fournisseur incertain |
| Paiement Mobile Money réel | Partiel | recette sandbox actuelle CinetPay et PayTech |
| Administration centrale | Partiel | agrégation autorisée, données nominatives et vue synthétique à qualifier |
| RH et paie | Partiel | décision RBAC, audit et conservation métier |
| Indicateurs de risque élèves | Partiel | alimentation de `student_risk_scores` non démontrée |
| Appareils mobiles réels | Non vérifié | mode avion, installation PWA et reprises sur appareils |
| Domaines personnalisés | Non vérifié | vérification, unicité et TLS |
| Notifications externes | Partiel | aucun vrai envoi pendant la qualification |
| Accessibilité | Partiel | tests ciblés présents, audit complet WCAG absent |
| Charge nationale | Non vérifié | campagne représentative et dimensionnement absents |

## Capacités nécessaires à la présentation

| Scénario du 26 décembre | État actuel |
|---|---|
| Présentation DSIG et architecture | contenu à consolider |
| Établissement fictif préchargé | scripts disponibles, environnement à construire |
| Direction et statistiques | code présent, données de démonstration à qualifier |
| Inscription d'un élève | E2E PASS |
| Affectation classe et enseignant | E2E PASS partiel |
| Note et absence | E2E PASS |
| Bulletin | E2E PASS |
| Portail parent | code et parcours partiels |
| Facture et paiement simulé | E2E PASS |
| Notifications sans envoi réel | mécanisme de simulation à formaliser |
| Isolation multi-tenant | PostgreSQL CI PASS |
| Sauvegarde et continuité | preuve SQL historique, démonstration complète à préparer |
| Réinitialisation de la démo | à produire |
| Vidéo de secours | absente |

## Règle de présentation

Les fonctions marquées partielles peuvent être montrées uniquement dans un
scénario préchargé et répété. Les capacités non vérifiées ne doivent pas être
présentées comme disponibles en production.

