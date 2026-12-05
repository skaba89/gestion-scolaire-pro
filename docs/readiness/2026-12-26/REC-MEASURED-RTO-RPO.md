# REC — Mesure vérifiable de RTO applicatif et RPO

`measure_rec_recovery.py` calcule, à partir de **cinq dates UTC déclarées**,
trois durées distinctes : âge de la sauvegarde lors de l'incident (RPO),
durée de restauration SQL, et reprise applicative intégrale depuis l'incident
(RTO applicatif). Il rejette une chronologie impossible, des fuseaux ambigus,
la production ou les données non synthétiques.

Utilisation :

```bash
python3 scripts/readiness/measure_rec_recovery.py --timeline /chemin/prive/rec-timeline.json
python3 -m unittest discover -s scripts/readiness -p 'test_measure_rec_recovery.py' -v
```

Le JSON d'entrée contient exactement : `candidate_commit` (SHA40),
`environment: "isolated_rec"`, `data_kind: "synthetic"`,
`backup_completed_at`, `incident_at`, `restore_started_at`,
`database_ready_at`, `app_ready_at` (dates UTC ISO-8601 avec Z ou +00:00),
`source_log_ref`, `restore_log_ref`. Les références doivent être anonymisées
et validées par un DBA. Codes CLI : 0 = MEASURED_DECLARATIVE, 2 = INVALID.

**Ne constitue pas un exercice de reprise exécuté.** Les durées et journaux
sont déclaratifs. Sans `pg_dump` et `pg_restore` réellement exécutés dans
deux instances jetables, tests RLS et traces indépendantes, le gate REC reste
BLOCKED. Ce lot ne modifie aucun conteneur, schéma ou service.
