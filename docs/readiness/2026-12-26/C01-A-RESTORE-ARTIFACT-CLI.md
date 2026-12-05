# C01-A — contrat CLI de contrôle d'empreintes

Sept tests subprocess contrôlent les codes de sortie de l'outil existant
`check_c01a_restore_artifacts.py` :
- 0 : quatre fichiers fictifs distincts avec empreintes correspondantes ;
- 1 : empreinte altérée du journal de restauration ou de l'export ;
- 2 : fichier absent, JSON malformé, symlink ou traversée de chemin.

Commande :

```bash
python3 -m unittest discover -s scripts/readiness -p 'test_c01a_restore_artifacts_cli.py' -v
```

La commande ne lit aucune base et ne réalise aucune restauration.
MATCH_DECLARATIVE indique uniquement que les empreintes des fichiers locaux
correspondent au manifeste fourni. L'authenticité de la provenance,
le succès réel de pg_restore, la cohérence métier et la validation RLS
restent à prouver indépendamment. Aucun service ni CI modifiés.
