# C01-A — Contrats de sécurité de l'extraction des preuves

Ce lot complète la PR #654, désormais intégrée dans main. Il n'ajoute aucun
accès base, migration, modification des données ou changement du code de l'extracteur.

Les six tests simulent un curseur PostgreSQL sans réseau afin de vérifier :
- la transaction `BEGIN READ ONLY` avant tout accès ;
- la mise en place du contexte tenant **avant** chaque consultation tenant ;
- les UUID passés en paramètres liés, jamais interpolés ;
- l'absence de requêtes SQL mutantes ;
- le rollback en succès, en cas de fuite de données et de rôle BYPASSRLS ;
- le rejet d'un établissement absent sous contexte RLS.

Le simulateur fournit des valeurs fictives : il vérifie un contrat de code,
**pas l'effectivité de PostgreSQL RLS**. Une campagne sur des conteneurs
PostgreSQL 16 distincts reste requise pour la qualification de restauration.

## Exécuter

```bash
python3 -m unittest discover -s scripts/readiness -p 'test_export_c01a_transaction.py' -v
```

Le test est aussi inclus au job backend existant grâce à
`backend/tests/test_c01a_transaction_contract.py`. En cas de divergence
avec le SQL d'extraction, corriger la cause et ne pas supprimer l'assertion.
