# Plan soumis à approbation — évaluer le contexte RLS une fois par requête

**Statut au 14 décembre 2026 : développé en PR brouillon (#759) et essayé sur la REC ; non fusionné, non
déployé. Résultats : `WAVE-2026-12-14-RLS-EVIDENCE.md`. Relecture et approbation du mainteneur requises
avant fusion** (règle du programme : aucune politique RLS modifiée sans analyse d'impact
et validation).

## Constat

Les politiques RLS comparent `tenant_id` à `current_setting('app.current_tenant_id', true)`.
PostgreSQL réévalue cette expression, conversion en UUID comprise, **pour chaque ligne lue**.
Le coût est invisible sur de petites tables et domine les agrégats dès quelques dizaines de
milliers de lignes.

Mesure du 13 décembre sur la REC (1 006 élèves, 60 360 présences, 20 120 notes, 4 700
factures, données fictives), sous le rôle runtime NOBYPASSRLS, dans une transaction annulée :

| Requête | Aujourd'hui | Contexte lu une fois |
|---|---:|---:|
| Statistiques de présence (60 360 lignes) | 96 ms | 14 ms |
| Comptage des notes (20 120 lignes) | 21 ms | 3 ms |
| Totaux des factures (4 700 lignes) | 6,8 ms | 1,9 ms |
| Liste des présences (50 lignes, triée) | 7,2 ms | 6,0 ms |

Une seule exécution par requête (deux pour les statistiques de présence) : ce sont des ordres
de grandeur, pas une campagne.

## Changement proposé

Placer la lecture du contexte dans une sous-requête scalaire, que PostgreSQL évalue une seule
fois (InitPlan) :

```sql
-- aujourd'hui
NOT (tenant_id IS DISTINCT FROM NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
-- proposé
NOT (tenant_id IS DISTINCT FROM (SELECT NULLIF(current_setting('app.current_tenant_id', true), '')::uuid))
```

**La règle ne change pas** : même comparaison, même résultat sans contexte, même rôle runtime.
Seul le moment de l'évaluation change.

Périmètre limité à cinq tables lues en masse : `attendance`, `grades`, `invoices`, `payments`,
`students`. Les autres politiques, dont celles à portée plateforme, ne sont pas touchées.

## Risques

| Risque | Maîtrise |
|---|---|
| Erreur d'écriture d'une politique : fuite ou lignes invisibles | une migration dédiée ; prédicats `USING` et `WITH CHECK` relus dans `pg_policy` et comparés à une liste attendue |
| Changement de contexte pendant une requête | impossible : le contexte est posé par transaction, avant la requête |
| Verrou `ACCESS EXCLUSIVE` pendant `ALTER POLICY` | bref (catalogue seul), `lock_timeout` de 5 s, hors heures d'usage |
| Plan d'exécution différent | comparaison des plans des principales requêtes avant et après |

## Tests exigés avant toute fusion

1. Matrice d'isolation sur les cinq tables, sous rôle NOBYPASSRLS : établissement A, établissement
   B, sans contexte, contexte vide ; lecture, insertion, modification, suppression croisées.
2. Suites d'isolation existantes, sans aucun test ignoré.
3. `upgrade`, `downgrade`, `upgrade` : prédicats d'origine restaurés à l'identique.
4. Restauration : équivalence des politiques après `pg_restore`.
5. Campagne de charge avant et après, avec le même jeu de données.

## Retour arrière

`alembic downgrade -1` remet les prédicats actuels. Aucune donnée n'est modifiée.

## Décision attendue

- [ ] Approuvé pour développement en PR brouillon et essai sur REC
- [ ] Refusé ou à revoir

Approbateur et date : _à renseigner par le mainteneur_
