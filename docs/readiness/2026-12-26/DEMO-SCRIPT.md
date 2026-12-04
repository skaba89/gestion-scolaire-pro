# Scénario institutionnel chronométré — 26 décembre 2026

**DSIG Consulting — Gestion Scolaire Pro**  
**Durée cible : 20 minutes + 10 minutes de questions.**  
**Données intégralement fictives, fournisseurs de paiement et de messagerie simulés.**

## Prérequis — NON NÉGOCIABLES

- Environnement de démonstration distinct de la production, identité du commit visible.
- Deux établissements fictifs A et B ; ne jamais utiliser les véritables données d'élèves.
- Comptes fictifs direction, enseignant, parent, élève et administration ; rôles vérifiés.
- Aucun SMTP/SMS/WhatsApp/portefeuille Mobile Money réel actif. Des mocks produisent des preuves auditables.
- Base préchargée, script de réinitialisation **testé uniquement en environnement jetable**.
- Copies locales des captures et vidéo de secours ; aucune capture de secret.
- Préparation de la procédure de récupération, sans déclenchement de reprise sur production.
- Matrice de preuves et contrôle GO/NO-GO exécutés sur le candidat présenté.

## Déroulé

| Temps | Écran / rôle | Action exécutée | Preuve visible |
|---|---|---|---|
| 00:00–02:00 | Présentation DSIG | Problème de gestion multi-établissements, cas d'usage guinéens | Périmètre et limites annoncés |
| 02:00–04:00 | Administration | Ouvrir établissement fictif A, voir l'organisation et les classes | Tenant A et contexte en évidence |
| 04:00–06:30 | Admissions | Inscrire un élève fictif et affecter la classe | Élève visible uniquement dans A |
| 06:30–09:00 | Enseignant | Saisir une note et enregistrer une absence | Historique, bulletin recalculé |
| 09:00–11:00 | Parent | Voir son enfant, ses résultats et l'absence | Absence de données d'autres familles |
| 11:00–13:00 | Finance | Créer une facture et simuler le paiement | Montants cohérents, aucune transaction réelle |
| 13:00–15:00 | Direction | Consulter effectifs, résultats et tableaux de bord | Statistiques issues du jeu synthétique |
| 15:00–17:00 | Sécurité | Tentative de lecture d'une ligne de B depuis A | 403/404 ou aucune ligne sur rôle restreint |
| 17:00–18:30 | Continuité | Présenter rapport de restauration métier et RTO/RPO | Rapport horodaté, limites explicites |
| 18:30–20:00 | Conclusion | Proposition de pilote encadré, gouvernance et prochaines phases | Décision sollicitée : pilote, pas déploiement national |

## Variantes de secours

- **Connexion indisponible :** vidéo enregistrée du même scénario, avec date/commit.
- **Fournisseur externe indisponible :** maquette de simulation, mention explicite « simulé ».
- **Échec d'une étape E2E :** ne pas masquer l'échec ; sauter le parcours, mentionner son statut partiel, conserver la preuve.
- **Incident de sécurité ou donnée réelle visible :** interrompre immédiatement la démonstration interactive.
- **Dégradation du VPS :** aucune action de nettoyage ou redémarrage de production pendant la présentation.

## Critères de répétition générale

Une répétition n'est validée que si tous les acteurs se connectent, les données restent cohérentes après les actions, le contrôle inter-tenant reste négatif, aucun message réel n'est émis, la durée tient dans le créneau et la restauration de la démo jetable est vérifiée. Consigner date UTC, SHA, environnement, témoins, enregistrements et anomalies. Prévoir une répétition le 23 décembre et le 25 décembre.

## Message institutionnel

La solution permet de tester une gestion intégrée des établissements, mais l'extension nationale requiert un pilote, l'analyse d'impact, les règles de protection des données de mineurs, le dimensionnement, l'hébergement contractuel et l'accord des organismes compétents. **Ne pas présenter une conformité juridique ou un agrément non vérifié.**
