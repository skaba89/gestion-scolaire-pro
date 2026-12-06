# Démonstration — vérification locale de la cohérence des six jobs CI

Ce contrôle exige exactement les six jobs habituels, déclarés `completed/success`,
liés à **un SHA candidat unique** et à une **même URL de workflow GitHub Actions**
dans le dépôt `skaba89/gestion-scolaire-pro`.

Commande :
```bash
python3 scripts/readiness/check_candidate_ci_manifest.py --ci-manifest /chemin/prive/ci-jobs.json
python3 -m unittest discover -s scripts/readiness -p 'test_check_candidate_ci_manifest.py' -v
```

Le manifeste JSON contient `candidate_commit` (SHA40) et `jobs` (tableau
des six objets avec `name`, `status`, `conclusion`, `head_sha`,
`run_url`). Sorties : 0 = CONSISTENT_DECLARATIVE, 1 = BLOCKED,
2 = INVALID.

**Attention : cette vérification est hors ligne et ne consulte pas GitHub.**
Un manifest inventé peut être cohérent : seul le contrôle réel GitHub
avec les jobs sur le SHA candidat, la revue QA et les autres gates
permettent de qualifier la démonstration. Ne pas considérer
CONSISTENT_DECLARATIVE comme un GO_DEMO ni un GO_PRODUCTION.
Aucune modification de workflow ou d'infrastructure.
