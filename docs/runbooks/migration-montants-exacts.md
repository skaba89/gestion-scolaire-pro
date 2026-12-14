# Migration des montants vers NUMERIC(14,2) — `20261214_0004`

**Aucune exécution en production sans accord explicite du responsable.** L'ancienne image refuse ce schéma : prévoir une
courte interruption entre la migration et le démarrage de la nouvelle image.

## 1. Avant

1. Sauvegarde vérifiée, et répétition complète en recette sur une restauration.
2. Contrôle en lecture seule, avec un rôle qui voit toutes les écoles. `row_security = off` fait échouer la requête, au
   lieu de cacher des lignes, si le rôle est soumis à la RLS :

```sql
BEGIN READ ONLY;
SET LOCAL row_security = off;
SELECT 'payments.amount' AS colonne, count(*) FROM payments WHERE abs(amount::numeric - round(amount::numeric, 2)) > 0.0001
UNION ALL SELECT 'invoices.total_amount', count(*) FROM invoices WHERE abs(total_amount::numeric - round(total_amount::numeric, 2)) > 0.0001
UNION ALL SELECT 'invoices.paid_amount', count(*) FROM invoices WHERE abs(paid_amount::numeric - round(paid_amount::numeric, 2)) > 0.0001
UNION ALL SELECT 'payment_schedules.amount', count(*) FROM payment_schedules WHERE abs(amount::numeric - round(amount::numeric, 2)) > 0.0001;
-- Sommes de référence, à comparer après la migration
SELECT count(*), sum(amount::numeric) FROM payments;
SELECT count(*), sum(total_amount::numeric), sum(paid_amount::numeric) FROM invoices;
ROLLBACK;
```

Tous les comptes doivent être à 0. Sinon, la migration s'arrêtera d'elle-même : l'école concernée décide de l'arrondi,
personne d'autre. La liste complète des colonnes est dans `MONEY_COLUMNS`, dans la migration.

## 2. Pendant

Hors des heures d'encaissement, API et worker arrêtés. `alembic upgrade head`, puis démarrage de la nouvelle image.
Un montant inexact, ou une table verrouillée plus de 5 secondes, annule toute la migration : la base reste comme avant.

## 3. Après

- Refaire les deux sommes de référence : identiques au centime.
- `/health/ready` répond 200 ; encaisser puis annuler un paiement sur l'école de test.

## 4. Retour arrière

`alembic downgrade -1`, **puis** ancienne image. Les montants au centime reviennent à l'identique.
