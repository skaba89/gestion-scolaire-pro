# FINAL99 Phase 2 — résumé de campagne (factuel)

Référence : dépôt `skaba89/gestion-scolaire-pro`, état constaté le 15 décembre 2026. Chiffres repris des
rapports déjà écrits par les autres chantiers (`*_REPORT.md`, `*_VALIDATION.md`, `AUDIT_INITIAL.md`,
`WORKSTREAMS.md`) et des corps de PR réels (`gh api .../pulls`), pas inventés pour ce document.

## 1. Chantiers traités avec PR ouverte

15 Pull Requests identifiées dans cette campagne (branches `final99-phase2/*`), détaillées dans
[`RELEASE_NOTES.md`](../../../RELEASE_NOTES.md) : F02, F03, F05, F06, F07, F08, F09, F10, F12, F13, F14,
F15, F19 et F04 (prolongement de F02). **Une seule est fusionnée dans `main` à ce jour : #784 (F19).** Les
14 autres sont ouvertes, en attente de revue/fusion. Les chantiers du prompt maître sans PR identifiable
à cette date (dont F01, F11, F16, F17, F18 lui-même, F20) ne sont pas comptés ici.

## 2. Tests réels exécutés avec succès (chiffres repris des rapports existants)

| Source | Résultat rapporté |
|---|---|
| PR #790 (F14, sécurité) | `pytest tests/test_rls_tenant_context_once.py tests/test_rls_platform_bypass_migration.py` : 33 passed ; `pytest -k "tenant or rls or security or idor"` : 621 passed, 373 skipped, 1 échec isolé non lié rejoué seul (12 passed) |
| PR #791 (F15, couverture scolaire/universitaire) | `pytest -k "lmd or teaching_unit or exam_session or report_card or student_subject or attendance or enrollment"` : 295 passed, 152 skipped, 0 failed ; balayage 314 routes GET × 9 rôles = 2290 appels, 0 réponse 5xx |
| PR #789 (F03, exports CSV) | 73 tests backend passés (`test_invoices_export.py`, `test_csv_exports_formulas.py`, autres) |
| PR #788 (F06, offline-first) | `vitest` sur `src/offline` + `offline-persistence` : 60/60 tests passés ; `npm run lint` : 0 erreur |
| PR #792 (F05, dette TypeScript) | `npm run type-check` : dette ramenée de 119 à 39 erreurs (ratchet `scripts/check-ts-baseline.mjs`) |
| `AUDIT_INITIAL.md` (14 décembre, avant cette campagne) | 131/131 tables avec `tenant_id` et RLS forcée (base neuve) ; 3 693 fonctions de test serveur avant multiplication par paramètres ; 38 fichiers de parcours E2E |
| PR #790 (F14) | mise à jour : 133/133 tables avec RLS forcée (le schéma a grandi de 2 tables depuis le 14 décembre) |

Ce tableau ne fait pas de total global unique : les suites se recoupent partiellement (ex. les tests RLS de
#790 et le chiffre de #791 ciblent des périmètres différents). Chaque ligne reste attribuée à sa source.

## 3. Limites honnêtes déjà documentées par les autres chantiers

- **Accès VPS OVH absent** : F19 (#784) a produit 15 scripts de préparation, jamais exécutés réellement
  faute d'accès au VPS depuis cette session (garde-fou `PENDING_OVH_ACCESS`).
- **Charge au-delà de 50 utilisateurs non supportée par un seul process** : F04 (#794) documente un
  effondrement net entre 50 et 60 utilisateurs concurrents (`sqlalchemy.exc.TimeoutError: QueuePool limit
  of size 5 overflow 10 reached`), causé par le pool de connexions d'un seul worker uvicorn. 500
  utilisateurs non atteints de façon représentative ; aucune extrapolation n'a été faite dans le rapport.
- **Paiement en ligne (Mobile Money/Orange Money/Wave) jamais exercé avec un compte marchand réel** —
  F09 (#797) confirme un fonctionnement correct uniquement en bac à sable (`docs/COMMERCIAL_READINESS.md`,
  section 5).
- **Test E2E Playwright offline non exécuté** dans le cadre de F06 (#788), faute de démon Docker
  disponible pour Postgres/API — signalé comme non exécuté plutôt que simulé.
- **Score de maturité 68/100 au 14 décembre** (`AUDIT_INITIAL.md`), avant les PR de cette campagne ; ce
  document ne recalcule pas ce score, qui reste à mettre à jour sur la version candidate une fois les PR
  fusionnées (chantier FINAL_MATURITY_SCORE, point 25 de `docs/readiness/final99/README.md`).
- **Aucune relecture humaine indépendante** des PR de sécurité, migrations ou restauration à ce jour.

## 4. Ce qui reste à faire avant le 26 décembre 2026

- Fusionner (ou rejeter après revue) les 14 PR ouvertes de cette campagne — aucune n'est en production.
- Revue humaine indépendante, en particulier sur F14 (sécurité), F19 (OVH) et les migrations financières.
- Exécution réelle du pack OVH (F19) une fois l'accès VPS obtenu.
- Mise à jour du score de maturité final (`FINAL_MATURITY_SCORE`) sur la version candidate, après fusion.
- Éléments listés « à faire » dans `docs/readiness/final99/README.md` : DEMO_PRESENTATION (#21),
  UI_UX_AUDIT et captures d'écran (#13/#14), PERFORMANCE_FINAL_REPORT sur hôte calme dédié (#10).
- Qualification des opérateurs Mobile Money/Orange Money/Wave avec un compte marchand réel (bloquée
  sans identifiants réels, cf. `docs/COMMERCIAL_READINESS.md`).
- Validation juridique **à faire par un juriste réel** de toute mention de conformité réglementaire
  (RGPD, loi guinéenne sur les données personnelles) : aucune de ces conformités n'est vérifiée ou
  certifiée à ce jour ; elles doivent rester qualifiées d'« en cours » ou « à valider par un juriste »
  dans tout support commercial, jamais présentées comme acquises.

## 5. Ce que ce document ne fait pas

Il ne recalcule pas de score de maturité, n'affirme aucune conformité légale ou certification, et ne
compte que les PR et résultats de tests réellement constatés via `gh api` et les rapports déjà écrits.
Aucun chiffre n'est extrapolé au-delà de ce que ces sources indiquent.
