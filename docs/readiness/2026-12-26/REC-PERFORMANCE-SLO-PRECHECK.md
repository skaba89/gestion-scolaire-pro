# REC — analyse des mesures de performance avant démonstration

Le fichier `evaluate_rec_performance.py` accepte des agrégats
**mesurés ailleurs** sur un environnement REC isolé et synthétique.
Il n'exécute aucun scénario de charge et n'accède à aucun endpoint.

```bash
python3 scripts/readiness/evaluate_rec_performance.py --report /chemin/prive/performance.json
```

Champs requis : `environment: "isolated_rec"`,
`data_kind: "synthetic"`, `candidate_commit` (SHA40),
`requests`, `errors`, `p95_ms`, `p99_ms`, `concurrent_users`,
`report_ref` (lien vers une preuve expurgée et réellement vérifiée).

**Seuils de préqualification provisoires** (à contractualiser) :
100 requêtes minimum, 10 utilisateurs simultanés minimum,
p95 ≤1000 ms, p99 ≤2500 ms, taux d'erreur ≤1%.
Ces seuils ne suffisent pas à caractériser la montée en charge nationale.

Codes retour : 0 = SLO_PRECHECK_PASS_DECLARATIVE, 1 = BLOCKED,
2 = INVALID. Le contrôle n'atteste pas l'authenticité des mesures ou le
dimensionnement. Une campagne de charge représentative, l'analyse des
métriques VPS/DB et une revue QA restent obligatoires.
