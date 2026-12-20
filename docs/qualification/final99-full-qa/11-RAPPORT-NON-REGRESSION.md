# Vérifications locales du 20 décembre

Base 48a226a0 et correctif local 42a07e67. Dépendances locales existantes. La PR #852 porte le commit e4f2a4c8 sur la base distante plus récente.

- FAIL avant correction puis PASS après, 4 échecs et 1 succès puis 5 succès sur analytics-kpi-state.test.tsx. Rendu serveur React avec doubles des hooks et composants enfants. Cas erreur sans données, erreur avec cache, chargement, réponse partielle et zéros valides.
- PASS sur le worktree corrigé, 62 tests dans 11 fichiers en 27,40 s, les cinq précédents inclus. Commande ci-dessous.
- PASS sur le worktree corrigé pour npm run build en 1 min 15 s.
- Sur la copie de travail initiale, npm run type-check signale 0 erreur. Le contrôle i18n ne signale aucune clé française bloquante, avec 5 avertissements français et 20 autres traductions manquantes.
- FAIL isolé dans scripts/audit/__tests__/frontend-api-routes.test.ts, 1 échec sur 2. La sortie capturée est vide. En exécution directe sur le même cas synthétique, le script sort bien en erreur 1 et signale GET /students/classes capturé par /students/{student_id}. Un essai de sous-processus Node signale EPERM. Origine exacte à confirmer en CI. Aucun test désactivé.

```sh
node_modules/.bin/vitest run --pool=threads --maxWorkers=3 src/routes src/offline src/lib/__tests__/permissions src/pages/admin/__tests__/analytics-kpi-state.test.tsx src/queries/__tests__
```

La suite complète initiale (vitest run --maxWorkers=3) a terminé en 360,95 s avec 1 537 succès et 1 échec sur 1 538 tests, 225 fichiers réussis sur 226. Cette exécution a chevauché les travaux locaux et ne qualifie pas un commit figé. CI à vérifier séparément. Pytest indisponible dans Python système. Aucune preuve PostgreSQL ou navigateur.
