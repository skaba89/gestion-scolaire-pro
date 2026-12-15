# FINAL99 — index des livrables

Référence : `main` `29f23875`, 14 décembre 2026. Un livrable déjà couvert par un document existant n'est pas recopié : la
colonne « Où » y renvoie. **« À faire » veut dire qu'aucune preuve n'existe encore.**

| # | Livrable | Où | État |
|---:|---|---|---|
| 1 | AUDIT_INITIAL | [AUDIT_INITIAL.md](AUDIT_INITIAL.md) | fait |
| 2, 3 | EXECUTION_PLAN, PARALLEL_WORKSTREAMS | [WORKSTREAMS.md](WORKSTREAMS.md) | fait, à tenir à jour |
| 4 | PR_STATUS_MATRIX | [WORKSTREAMS.md](WORKSTREAMS.md) | fait, état CI daté |
| 5 | FUNCTIONAL_COVERAGE | `../INVENTAIRE-FONCTIONNEL.md` (4 décembre) | à actualiser |
| 6 | SECURITY_AUDIT | `../../SECURITY_MODEL.md`, `../../audit/SECURITY_RISK_REGISTER.md` | à actualiser |
| 7 | RLS_VALIDATION | `../2026-12-26/WAVE-2026-12-14-RLS-EVIDENCE.md` | fait, relecture humaine attendue |
| 8 | DATA_ENGINEERING_AUDIT | [AUDIT_INITIAL.md](AUDIT_INITIAL.md), section 3 | commencé |
| 9, 11 | PERFORMANCE_BASELINE, LOAD_TEST_RESULTS | `../2026-12-26/WAVE-2026-12-13-REC-EVIDENCE.md` | fait jusqu'à 50 utilisateurs |
| 10 | PERFORMANCE_FINAL_REPORT | — | à faire, sur hôte calme |
| 12 | FINANCIAL_VALIDATION | [AUDIT_INITIAL.md](AUDIT_INITIAL.md), section 3 | commencé |
| 13, 14 | UI_UX_AUDIT, UI_SCREENSHOTS_INDEX | — | à faire |
| 15 | OFFLINE_VALIDATION | `../../mobile/PWA_AUDIT.md` (juillet, périmé) | à refaire |
| 16 | AI_GATEWAY_VALIDATION | tests `test_dsig_gateway_provider.py`, `d08_gateway_http.py` | rapport à faire |
| 17 | BACKUP_RESTORE_REPORT | `BACKUP_RESTORE_REPORT.md` (#776) | fait le 14 décembre en recette, relecture humaine attendue |
| 18 | MIGRATION_VALIDATION | [WORKSTREAMS.md](WORKSTREAMS.md), section « Migrations » | commencé |
| 19 | TEST_EVIDENCE_MATRIX | `../2026-12-26/EVIDENCE-MATRIX.md` | à actualiser sur la version candidate |
| 20 | DEMO_SCENARIOS | `../2026-12-26/DEMO-SCRIPT.md`, `DEMO_SCENARIOS.md` (#775) | fait ; répétition à l'écran à faire |
| 21 | DEMO_PRESENTATION | — | à faire |
| 22 | RELEASE_NOTES | [`RELEASE_NOTES.md`](../../../RELEASE_NOTES.md) | fait (F18) ; PR listées de la campagne, 14 sur 15 encore ouvertes, à mettre à jour à chaque fusion |
| 23 | ROLLBACK_PLAN | `../../../deploy/vps/` | à vérifier sur la version candidate |
| — | OVH_PENDING_TASKS, OVH_EXECUTION_GUIDE (F19) | [OVH_PENDING_TASKS.md](OVH_PENDING_TASKS.md), [ovh-pending/OVH_EXECUTION_GUIDE.md](ovh-pending/OVH_EXECUTION_GUIDE.md) | scripts écrits et testés à vide (15/15 ; garde-fou `PENDING_OVH_ACCESS` vérifié) ; aucune exécution réelle, pas d'accès VPS depuis cette session |
| 24 | RISK_REGISTER | `../REGISTRE-RISQUES.md` et [AUDIT_INITIAL.md](AUDIT_INITIAL.md), section 4 | à fusionner |
| 25 | FINAL_MATURITY_SCORE | [AUDIT_INITIAL.md](AUDIT_INITIAL.md), section 5 (score initial) | score final à faire |
| 26 | FINAL_GO_NO_GO | `../2026-12-26/GO-NO-GO.md` | NO-GO tant que les preuves manquent |
