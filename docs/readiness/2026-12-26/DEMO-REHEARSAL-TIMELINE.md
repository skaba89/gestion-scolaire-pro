# Démonstration du 26 décembre — contrat de répétition chronométrée

Cet outil auxiliaire vérifie un **journal déclaratif** de répétition complète
sur le **même SHA candidat** : 10 étapes dans l'ordre établi par
`DEMO-SCRIPT.md`, durée totale maximale de 20 minutes, statuts PASS,
références de preuve, environnement isolé et fournisseurs simulés.

Utilisation :

```bash
python3 scripts/readiness/validate_demo_rehearsal.py --rehearsal /tmp/demo-rehearsal.json
python3 -m unittest discover -s scripts/readiness -p 'test_validate_demo_rehearsal.py' -v
```

Entrée JSON sans secrets ni données personnelles : `candidate_commit` (SHA
40 caractères), `environment: "isolated_demo"`, `data_kind: "synthetic"`,
`external_providers: "mock"`, `total_seconds` (entier), `steps`
(10 objets dans l'ordre `introduction`, `tenant_a`, `admissions`,
`teacher`, `parent`, `finance_mock`, `direction`,
`tenant_isolation`, `restore_evidence`, `conclusion`). Chaque étape
contient exactement `stage`, `status: "PASS"`, `start_second`,
`end_second` et `evidence` (référence non sensible de 12 caractères minimum).

Codes : 0 = PASS_DECLARATIVE, 1 = NO_GO, 2 = INVALID.

**Ne pas confondre avec une répétition réelle :** ce programme ne valide
pas l'authenticité des preuves, les tests E2E, les permissions ou le réseau.
Le gate `demo_e2e` nécessite les vidéos/rapports Playwright authentiques
et une revue humaine. Aucun accès au VPS ou changement de production.
