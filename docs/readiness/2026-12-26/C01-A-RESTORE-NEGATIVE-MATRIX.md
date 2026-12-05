# C01-A — Matrice de refus métier après restauration

Cette PR n'exécute aucune restauration ni SQL. Elle ajoute 12 tests
déterministes pour garantir qu'un rapport ne peut être considéré cohérent si :

- métadonnées de reprise absentes ou origine non synthétique ;
- rôle PostgreSQL privilégié ou exposition inter-établissements ;
- paiement sans facture, surpaiement, écart d'encaissement, facture doublonnée ;
- divergence des effectifs ou liste d'établissements différente ;
- nombre d'inscriptions incohérent.

Exécution : `python3 -m unittest discover -s scripts/readiness -p 'test_c01a_restore_negative_matrix.py' -v`.

Le wrapper `backend/tests/test_c01a_restore_negative_contract.py` exécute
la suite dans le job backend existant sans modifier le workflow.

La valeur PASS démontre uniquement la cohérence du manifeste fictif.
Elle n'atteste jamais d'un `pg_dump` ou `pg_restore` réel.

Critères de sortie : six jobs CI verts, revue, aucun conflit de fusion,
aucune modification de production. Une restauration réelle sur deux bases
PostgreSQL jetables reste obligatoire avant GO_DEMO.
