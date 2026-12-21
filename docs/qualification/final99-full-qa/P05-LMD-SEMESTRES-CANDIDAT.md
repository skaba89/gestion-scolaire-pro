# FINAL99 P05 — Semestres universitaires de la DEMO

**Périmètre :** analyse statique sur `f531b015`, aucun accès à la DEMO ni à la production.

## Cause identifiée dans le jeu de données

`backend/scripts/seed_demo_presentation.py`, méthode `Loader.school`, crée bien les deux périodes de notation universitaires dans `Term` (table `terms`), mais ne crée aucune ligne dans `Semester` (table `semesters`). Les routes `/api/v1/semesters/` et la progression LMD lisent cette deuxième table, distincte. Un libellé « Semestre 1 » dans `terms` ne suffit donc pas à alimenter l'écran LMD. Le module n'est pas absent : `backend/app/api/v1/endpoints/academic/semesters.py` expose son CRUD, sa progression et sa validation.

## Plan non destructif à valider avant écriture sur le candidat

1. Identifier le **candidat isolé** (pas la DEMO officielle), vérifier son SHA, son URL locale, le nom de la base dédiée, la sauvegarde restaurable et l'identité de l'établissement fictif `demo-universite` de type `university`. Arrêt si l'une de ces preuves manque ou si le tenant contient des données réelles.
2. Lire l'année académique courante unique et ses périodes de notation existantes. Vérifier leurs dates et leur absence de chevauchement. À défaut de données cohérentes, ne rien créer sans arbitrage.
3. Lister les semestres par année et numéro. En présence d'un semestre contradictoire ou de doublons, arrêter et signaler l'écart ; ne pas corriger ni effacer automatiquement.
4. Insérer uniquement les semestres 1 et 2 manquants de l'année sélectionnée via le contrat API existant, avec les dates des périodes de notation et l'indicateur actif correspondant à la date effective. N'inventer aucun seuil ECTS : le champ `credits_required_to_advance` reste nul tant qu'un arbitrage métier ne le fixe pas.
5. Rejouer l'opération : aucune nouvelle création ne doit être nécessaire. Contrôler que les semestres historiques, les notes et les inscriptions n'ont pas changé.
6. Vérifier en API puis navigateur : liste des deux semestres, absence de fuite multi-tenant, calendrier, droits lecture/écriture et état vide/chargement. Les matières UE/ECUE, notes et ECTS réels doivent être qualifiés séparément avant d'affirmer que la progression LMD est démontrable.
7. Consigner le SHA de l'image candidate, les compteurs avant/après, les résultats des tests et la version de données. Le retour arrière complet s'effectue à partir de la sauvegarde du **candidat** ; aucune commande de purge automatique.

**À proscrire :** exécuter le seeder historique avec `--reset` sur le candidat existant, modifier des notes ou sujets déjà associés, réutiliser un UUID d'un autre établissement, laisser un utilisateur sans droit écrire les semestres, publier les identifiants de connexion.

## Correctif du seeder pour une future base jetable

Proposition distincte du rattrapage des données déjà chargées : dans `Loader.school`, créer deux objets `Semester` à partir des `bounds` lorsque `kind == "university"`, après création de `AcademicYear` et `Term`, sans changer les dates, les comptes, les notes ni le comportement des cinq autres établissements. Ajouter une assertion dédiée à `backend/tests/test_seed_demo_presentation.py` : exactement deux semestres alignés avec les deux périodes universitaires, aucune ligne pour un autre type. Tester sur PostgreSQL jetable, puis valider le changement avant tout chargement de données.

## Qualification automatisée ajoutée

`backend/tests/test_final99_lmd_semesters_qualification.py` exécute sur des fixtures fictives le parcours vide → création → listing ordonné, le refus d'une année d'un autre établissement, le rejet des dates inversées et l'isolement des lectures. Le test ne remplace ni une recette navigateur ni une vérification RLS sous rôle PostgreSQL restreint.

**Statut :** analyse et test ajoutés ; `pytest tests/test_final99_lmd_semesters_qualification.py -q` : 1 test réussi sur SQLite (34 avertissements, 26,82 s). Régression avec `test_semester_management.py`, `test_semester_progression.py` et `test_lmd_validation.py` : 18 réussis, 11 ignorés (PostgreSQL), 34 avertissements en 27,59 s. État du candidat/de la DEMO non vérifié dans ce chantier. Aucun déploiement, aucune donnée modifiée sur un serveur.
