# C01-A — Empreintes des journaux de restauration

Le programme `check_c01a_restore_artifacts.py` vérifie localement les SHA-256
de quatre fichiers anonymisés : journal `pg_dump`, journal `pg_restore`,
export source et export restauré.

Il refuse les chemins relatifs traversants, symlinks, fichiers vides,
inodes partagés, noms inconnus et hashes malformés. Il ne révèle pas
le contenu des fichiers.

Exemple de manifeste (SHA-256 à calculer sur chaque fichier réellement produit) :

```json
{
  "dump_log": {"filename": "dump.log", "sha256": "<64 caractères hexadécimaux>"},
  "restore_log": {"filename": "restore.log", "sha256": "<64 caractères hexadécimaux>"},
  "source_export": {"filename": "source.json", "sha256": "<64 caractères hexadécimaux>"},
  "restored_export": {"filename": "restored.json", "sha256": "<64 caractères hexadécimaux>"}
}
```

Commande :
`python3 scripts/readiness/check_c01a_restore_artifacts.py --manifest /tmp/c01a-hashes.json --directory /tmp/c01a-logs`.

Codes : 0 = MATCH_DECLARATIVE, 1 = MISMATCH, 2 = INVALID.

**Limites impératives :** correspondance des hashes ≠ preuve d'un dump ou
restore réellement exécuté. Les journaux doivent être datés, signés/archivés
hors du conteneur de restauration et revus par un DBA. Le validateur de
cohérence métier reste obligatoire en complément ; cet outil ne le remplace pas.
Ne pas collecter de mots de passe, données personnelles ou dumps réels dans Git.

Aucun changement des services, bases, migrations, CI ou de la production.
