# Matrice de preuves — démonstration du 26 décembre 2026

**Périmètre :** démonstration institutionnelle indépendante de la production. Une preuve GitHub ou une capture ne signifie pas que la fonctionnalité est qualifiée en production.

## Chaîne de validation

| ID machine | Contrôle obligatoire | Preuve exigée | Responsable | État initial |
|---|---|---|---|---|
| `ci` | Six jobs CI verts sur le SHA candidat | Lien d'exécution CI, résultats détaillés | QA | BLOCKED |
| `p0_security` | Aucun P0 ouvert sur la version présentée | Registre des risques et rapport sécurité daté | Sécurité | BLOCKED |
| `tenant_isolation` | Isolation A/B sur PostgreSQL avec NOBYPASSRLS | Logs du test de refus inter-tenant | Data/Sécurité | BLOCKED |
| `business_restore` | Deux établissements fictifs restaurés | Rapport bloquant + volumes et schéma | DBA | BLOCKED |
| `financial_integrity` | Factures/paiements concordants | Requêtes de validation et différences = 0 | Finance | BLOCKED |
| `demo_e2e` | Scénario complet répété | Résultats Playwright et chronologie de répétition | Produit/QA | BLOCKED |
| `no_real_messages` | Aucun contact extérieur possible | Configuration de simulation et test sentinelle | Exploitation | BLOCKED |
| `rollback` | Retour arrière réalisable | Runbook + essai isolé, sans toucher prod | Exploitation | BLOCKED |
| `demo_environment` | Environnement de démo sans données réelles | Inventaire des services et preuve de séparation | Exploitation | BLOCKED |

Les états initiaux sont volontairement BLOQUÉS. Le responsable renseignera le statut réel `PASS` *uniquement après exécution*, sans ajouter de jetons, mots de passe, données personnelles ou chaînes de connexion dans les preuves.

## Format de manifeste JSON

Créer un fichier local non sensible `demo-evidence.json` :

```json
{
  "candidate_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "checks": {
    "ci": {
      "status": "PENDING",
      "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "checked_at": "2026-12-20T12:00:00+00:00",
      "evidence": "https://github.com/example/project/actions/runs/123"
    }
  }
}
```

Le SHA et l'URL ci-dessus sont **fictifs**. Les huit contrôles restants doivent être ajoutés avec la même structure avant toute évaluation. Les neuf clés exigées correspondent au tableau ci-dessus. La décision est bloquée si la preuve est absente, périmée de plus de 72 h, associée à un autre commit, ou insuffisamment référencée. L'outil ne vérifie pas lui-même l'authenticité des URLs : une revue humaine des preuves est obligatoire.

```bash
python3 scripts/readiness/evaluate_demo_gate.py --evidence demo-evidence.json
python3 -m unittest discover -s scripts/readiness -p 'test_*.py' -v
```

Codes retour : 0 = GO_DEMO ; 1 = NO_GO ; 2 = JSON invalide. **GO_DEMO n'est jamais un GO production, une homologation ou une décision de déploiement national.**

## Écart connu au 4 décembre

La baseline officielle `docs/readiness/BASELINE-2026-12-04.md` a été produite sur `fe11acde` (68/100). La PR #649 a ensuite corrigé les doubles relances. La PR #650 du webhook WhatsApp était ouverte lors du démarrage du sprint. Réévaluer leur état avant le gel de la démo, ainsi que l'écart entre `main` et le commit VPS effectivement déployé. Ne jamais reprendre le résultat d'une ancienne CI pour un nouveau SHA.
