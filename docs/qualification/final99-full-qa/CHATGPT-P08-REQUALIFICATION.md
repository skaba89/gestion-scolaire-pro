# FINAL99 V2 — P08 : procédure de requalification du candidat

Date : 2026-12-21. Base de lecture : `f531b015b70fa84e34953b905ed9fcf074888c8c`.
Document de préparation, indépendant du rapport de cycle 2 de la PR #859.
Il ne constitue pas un feu vert de déploiement.

## État vérifié au démarrage

- Les correctifs #854–#858 sont intégrés dans main.
- [CI du SHA exact](https://github.com/skaba89/gestion-scolaire-pro/actions/runs/50773167024) : six jobs réussis (Backend, Backend Tests PostgreSQL, Frontend, Security Scan, Browser Smoke, E2E Journeys).
- Le rapport du cycle 2 (#859) distingue le candidat c85848a5 et la DEMO rc6-da6f78b4 ; il ne valide pas les correctifs sur la DEMO.
- Le verdict opérationnel reste NO-GO. Aucun accès aux VPS ni test terrain dans ce chantier.

## Ordre et conditions du rejeu (candidat isolé uniquement, après accord d'exploitation)

1. Figer un SHA candidat ; relever les six conclusions CI et les empreintes des images de ce SHA. Ne pas prendre une CI réussie d'un SHA voisin.
2. Préparer une copie anonymisée de données de démonstration ; vérifier le périmètre réseau, les sauvegardes et le retour arrière.
3. Rejouer les anomalies : Super Admin (changement établissement et navigation directe, aucun appel avec l'ancien tenant), KPI académiques (élèves distincts, rapprochement SQL), filtres de période (inversion, format, dernier jour inclus), attestations (trois PDF, date française, signature).
4. Rejouer les contrôles d'isolation, finance, MFA, rôle et cycle ; tester explicitement les erreurs et refus attendus. Les simulations ne prouvent pas le fonctionnement réel d'un fournisseur.
5. Pour l'université, vérifier les semestres et les inscriptions synthétiques. Pour l'IA, contrôler le trajet privé en lecture et les scénarios fictifs autorisés ; une réponse technique HTTP 200 ne prouve pas une réponse IA réussie.
6. Rejouer les parcours mobile/PWA hors ligne et reconnexion, puis les mesures de charge sur une instance isolée et avec collecte des ressources.
7. Répéter une campagne complète sans anomalie bloquante, sur le même SHA, sans modifier la base entre les mesures sauf scénario tracé. En cas de correction : nouveau SHA, nouvelle CI et rejeu.
8. Présenter les preuves et demander un accord distinct pour une éventuelle promotion DEMO. Aucun déploiement PROD dans P08.

## Registre de preuves à remplir par l'exécutant

Pour chaque scénario : identifiant, date UTC, SHA, environnement, rôle, établissement synthétique, résultat attendu, résultat constaté, statut PASS/FAIL/BLOCKED/NOT_RUN, référence privée de preuve et correctif éventuel. Ne pas intégrer les données personnelles ou secrets au dépôt.

Ne déclarer QA_VERIFIED sur DEMO qu'après promotion autorisée puis rejeu réel sur celle-ci. Une CI verte ne suffit pas et l'absence de mesure ne vaut pas PASS.

## Porte CI : constat et plan proposé

Le script `scripts/qualification/check_ci_candidate.py` est en lecture seule. La sélection actuelle compare les numéros de tentative avant l'identifiant du run, alors qu'une tentative est propre à un run. Un run plus ancien relancé peut ainsi masquer un run plus récent. La décision regarde seulement les jobs et pas l'état/conclusion globale du run.

Plan soumis à validation : sélectionner le dernier run par identifiant puis sa tentative, vérifier l'état global terminé et réussi, refuser les doublons ambigus de jobs requis ; utiliser la même sélection pour récupérer les jobs et décider. Ajouter des cas d'autotest pour ancien run relancé, run annulé/en cours, doublon, résultat incomplet et SHA différent. Aucun changement de workflow GitHub ni configuration de production ; rollback par revert du commit. Ne pas modifier le script avant accord du propriétaire.
