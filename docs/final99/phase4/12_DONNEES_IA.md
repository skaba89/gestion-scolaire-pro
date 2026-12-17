# 12 — Données et IA (P421–P423)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Point | État | Preuve / limite |
|---|---|---|
| Intégrité des montants (NUMERIC 14,2) | VERT | migration `20261214_0004` en REC ; totaux identiques avant/après chaque mise à jour (36 colonnes) |
| Gouvernance / anonymisation | ORANGE | #799 : anonymisation d'un compte élève conserve factures et paiements ; élève sans compte = lacune `xfail` |
| IA | ORANGE | `AI_PROVIDER_MODE` vaut `external` par défaut ; la garde « données synthétiques » ne s'applique qu'en `dsig_only` ; **aucune donnée d'élève envoyée** pendant cette phase ; DPIA absente |
| Fonctionnement sans IA | VERT | l'application fonctionne IA indisponible (parcours sans IA) |
| Tableaux de bord BI | GRIS | non qualifiés en phase 4 |

## Actions restantes
DPIA ; décider du mode IA par défaut (plan + accord, configuration) ; décisions RGPD.
