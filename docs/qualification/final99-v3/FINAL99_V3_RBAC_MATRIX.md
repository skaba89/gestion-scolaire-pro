# FINAL99 V3 — matrice RBAC

- **Référence** : `backend/app/core/security.py`, qui fait autorité, avec `src/lib/permissions.ts` et `docs/PERMISSIONS_MATRIX.md`. Matrice détaillée : `../final99-full-qa/02-MATRICE-ROLES-PERMISSIONS.csv`.
- **Rôles contrôlés en DEMO (campagne 7)** :
  - plateforme (6 liens de menu) ;
  - administrateur (65) ;
  - direction (54) ;
  - secrétariat (30) ;
  - comptable (16) ;
  - enseignant (8) ;
  - parent (8) ;
  - élève (8).
- **Résultat** : chaque lien de menu s'ouvre sans erreur HTTP ni JS. Les accès croisés entre établissements sont refusés (isolation 13/13). Le module LMD est refusé aux établissements non universitaires (403 attendu).
- **Non exécuté dans cette vague** : accès direct par URL aux pages d'un autre rôle (P06).
