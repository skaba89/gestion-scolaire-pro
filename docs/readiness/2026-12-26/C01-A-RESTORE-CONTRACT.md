# C01-A — Contrat de validation métier après restauration isolée

Ce lot apporte **un validateur automatique d'agrégats anonymisés et ses tests**, pas encore une restauration métier démontrée. L'outil ne lit aucune base ni secret ; l'extraction des agrégats sur deux bases PostgreSQL de test et l'exercice de restauration restent à réaliser et à revoir.

## Critères bloquants

- Au moins deux établissements fictifs présents des deux côtés.
- Chacun possède élèves, inscriptions, parents, enseignants, factures et paiements synthétiques **non vides**.
- Aucune différence de volumes entre l'export source et l'export restauré.
- Concordance des factures et des paiements **en unités monétaires entières** pour éviter les arrondis flottants.
- Paiements exclusivement rattachés à une facture de leur établissement ; pas de doublon de clé de facture.
- RLS : chaque export doit être associé à un test isolé sous le rôle `schoolflow_app` (non superutilisateur), avec zéro ligne d'un autre établissement visible.
- Conteneur PostgreSQL de restauration isolé et sans réseau.
- Historique du commit et révision Alembic, RTO/RPO indiqués.

Le champ `foreign_tenant_rows_visible: 0` est une **attestation déclarative**. L'outil ne reproduit pas une requête RLS et n'en vérifie pas l'authenticité ; conserver les logs psql de chaque test de rôle et la preuve de sécurité de l'instance. De même, `isolated: true` et les durées sont des métadonnées déclarées, à vérifier par un responsable humain.

## Exécution

```bash
python3 -m unittest discover -s scripts/readiness -p 'test_verify_business_restore.py' -v
python3 scripts/readiness/verify_business_restore.py --evidence /chemin/vers/c01a-evidence.json
```

Codes retour : 0 PASS (cohérence du manifeste), 1 FAIL (écarts source/restauré), 2 INVALID (structure ou invariants impossibles). Cela n'est **jamais** un GO de déploiement.

## Format attendu, SANS données personnelles

```json
{
  "restore": {
    "source_kind": "synthetic",
    "isolated": true,
    "network_disabled": true,
    "candidate_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "alembic_revision": "20261130_0002",
    "rto_seconds": 50,
    "rpo_seconds": 300
  },
  "source": {
    "tenants": [
      {
        "key": "ECOLE-A", "students": 3, "enrollments": 3, "parents": 2, "teachers": 2,
        "invoices": [{"key": "INV-001", "amount_minor": 100000, "paid_minor": 60000}],
        "payments": [{"invoice_key": "INV-001", "amount_minor": 60000}],
        "rls_role": "schoolflow_app", "foreign_tenant_rows_visible": 0
      },
      {
        "key": "ECOLE-B", "students": 3, "enrollments": 3, "parents": 2, "teachers": 2,
        "invoices": [{"key": "INV-001", "amount_minor": 100000, "paid_minor": 60000}],
        "payments": [{"invoice_key": "INV-001", "amount_minor": 60000}],
        "rls_role": "schoolflow_app", "foreign_tenant_rows_visible": 0
      }
    ]
  },
  "restored": {"tenants": []}
}
```

**Important :** ce JSON illustre seulement le format, et ne constitue pas une preuve. La section `restored.tenants` devra contenir un second export indépendant, jamais une copie de la source. Il est interdit de produire le résultat PASS en recopiant artificiellement les données.

## Étape suivante, bloquante

Sur PostgreSQL 16 *jetable*, générer réellement les données synthétiques à partir des modèles du projet, enregistrer les résultats source, exécuter `pg_dump` et restaurer dans un autre conteneur isolé, produire le second export et exécuter les requêtes RLS avec `schoolflow_app`. Aucun passage par le VPS de production ni copie de données nominatives. Les changements de schéma/finance/RLS éventuels devront faire l'objet d'un plan validé conformément au `CLAUDE.md`.
