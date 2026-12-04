# C01-A — Exports réels avant et après restauration sur bases jetables

**État : outil d'export en lecture seule proposé, restauration non encore exécutée.**
Ne pas employer les vrais élèves, mots de passe, données financières ou un dump de production dans ce scénario. Ne pas publier les fichiers JSON de sortie sans revue de confidentialité.

## Prévol obligatoire

1. Créer et migrer **deux bases PostgreSQL 16 distinctes et jetables** depuis l'environnement de test. L'outil ne les crée pas.
2. Peupler la première avec deux établissements fictifs (slugs ci-dessous), leurs utilisateurs/parents/enseignants, étudiants inscrits, factures et versements simulés. Le seed E2E existant ne crée pas à lui seul toutes ces données : compléter via les parcours de test autorisés.
3. Vérifier la connexion locale au rôle `schoolflow_app` (non superutilisateur et NOBYPASSRLS) pour **chaque** base. Si les noms de rôles diffèrent, faire valider l'adaptation ; ne pas élever les privilèges. Relever les UUID fictifs des deux établissements de manière sécurisée avant la connexion sous rôle restreint.
4. Mettre la connexion PostgreSQL de test dans `C01A_TEST_DATABASE_URL` **dans l'environnement local uniquement**. Ne jamais coller son contenu dans Git, une commande publiée ou un rapport.
5. Le nom de la base doit contenir `test`, `e2e`, `demo` ou `restore`, et l'hôte doit être `localhost` / `127.0.0.1` / `::1`.
6. L'outil exige `C01A_ALLOW_READONLY_EXPORT=1`, ouvre une transaction `READ ONLY`, refuse les rôles `SUPERUSER` et `BYPASSRLS`, et ne restitue que des agrégats.

## Export source

```bash
C01A_ALLOW_READONLY_EXPORT=1 python3 scripts/readiness/export_c01a_postgres.py \
  --tenant etablissement-demo-a:11111111-1111-4111-8111-111111111111 --tenant etablissement-demo-b:22222222-2222-4222-8222-222222222222 \
  --output /tmp/c01a-source.json
```

Le test échoue si les deux slugs n'existent pas, si l'isolation élèves RLS est rompue, ou si les montants fictifs ne sont pas représentables en unités GNF entières.

## Restauration réelle

Faire exécuter `pg_dump` puis `pg_restore` dans une **deuxième** base jetable, après approbation du plan de migration/restauration dans le projet. Capturer la durée complète, l'horodatage du snapshot et la version Alembic. N'utiliser ni production, ni copie de données nominatives. Les paramètres et mots de passe ne doivent pas apparaître dans les logs.

## Export restauré

Basculer **localement** `C01A_TEST_DATABASE_URL` sur la seconde base ; conserver les mêmes slugs.

```bash
C01A_ALLOW_READONLY_EXPORT=1 python3 scripts/readiness/export_c01a_postgres.py \
  --tenant etablissement-demo-a:11111111-1111-4111-8111-111111111111 --tenant etablissement-demo-b:22222222-2222-4222-8222-222222222222 \
  --output /tmp/c01a-restored.json
```

Rassembler les deux exports indépendants sous les clés `source` et `restored` du contrat `docs/readiness/2026-12-26/C01-A-RESTORE-CONTRACT.md`, avec les métadonnées `restore` réellement mesurées.

```bash
python3 scripts/readiness/verify_business_restore.py \
  --evidence /tmp/c01a-evidence.json
```

Un retour 0 démontre la cohérence des **agrégats fournis** ; il ne valide pas à lui seul les conditions de l'exercice. Joindre les journaux de restauration et la preuve du rôle restreint. Répéter l'export indépendant sur chaque base ; jamais copier le JSON source vers le JSON restauré.

## Limitations restantes

- Le compte RLS et la séparation des lignes élèves sont contrôlés, pas tous les endpoints de l'application.
- Le serveur local peut être un proxy vers une base distante ; la nature réellement jetable doit être confirmée humainement.
- L'extracteur ne génère ni factures ni paiements ; il requiert le jeu métier créé via tests.
- La comparaison des montants `paid_amount` et des seuls versements `COMPLETED` peut révéler des statuts métier à investiguer ; ne pas contourner ces écarts.
- Seul un exercice de reprise applicative complet pourra établir le RTO de bout en bout.

**Les UUID ci-dessus sont illustratifs et doivent être remplacés par les UUID réellement générés sur les bases de test.** Cette correspondance explicite évite toute requête de découverte des établissements sans contexte RLS. Le script vérifie chaque slug après avoir posé son contexte tenant local.
