# 07 — Rapport de tests

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).
- **Environnements** : CI GitHub (base neuve à chaque série) ; recette `gsp-rec` (VPS OVH, données fictives) ; démo `gsp-demo` (127.0.0.1:18090, données fictives).
- Typologie : **réel** = exécuté sur une vraie stack ; **sandbox** = opérateur en mode test ; **simulé** = sans service externe ; **non exécuté** ; **bloqué** (accès externe).

| Suite | Où | Type | Commande | Résultat | Preuve |
|---|---|---|---|---|---|
| Backend pytest (PostgreSQL) | CI #799 | réel | job « Backend Tests (PostgreSQL) » | 5077 passed, 2 skipped, 1 xfailed (strict, lacune RGPD documentée) | run CI de #799 |
| Frontend Vitest + type-check | CI | réel | jobs « Frontend » | vert ; **0 erreur TypeScript** (`ts-baseline.json` = `{}`) | CI #792, #823 |
| Security Scan | CI | réel | job « Security Scan » | vert depuis #820 (Vite GHSA-p4f5-76q4-ffq7) | CI #820 |
| E2E Journeys + Browser Smoke | CI | réel | jobs CI | verts sur chaque PR fusionnée (#820, #792, #816, #822, #799, #823, #824) | checks GitHub |
| Contrôles métier REC | REC RC2 et RC3 | réel | `tools/business_check.py --write` | **20/20** et **20/20** | `~/gsp-rec/evidence/maj-*/business_check.json` |
| 70 parcours Playwright REC | REC RC2 | réel (Mobile Money en sandbox) | `playwright.journeys.config.ts` | **70/70** (29,2 min) | `~/gsp-rec/evidence/e2e-rc2-6c5c5386` |
| 70 parcours Playwright REC | REC RC3 | réel | idem | **69/70** ; le 70e (cycles) échouait sur données laissées par la série précédente, **PASS** rejoué ; test rendu rejouable (#824, 2 passages consécutifs PASS) | `~/gsp-rec/evidence/e2e-rc3-b4981d78*`, `e2e-cycles-correctif-*` |
| Balayage des menus | démo | réel, lecture seule | `e2e-complet.mjs` (8 rôles) | 411 contrôles ; 11 signalés → 2 défauts réels corrigés (#823), le reste non reproduit isolément | `~/gsp-demo/captures/e2e-20261217/resultats.json` |
| Appareil réel (Android / iOS) | — | **non exécuté** | — | appareil Android annoncé pour le 18-12 | — |
| Charge > 50 utilisateurs | — | **non exécuté** en phase 4 (VPS mutualisé, accord requis) | — | dernière mesure : voir 09 | `docs/readiness/final99/PHASE3_AUDIT.md` |
| Envoi WhatsApp/SMS réel, paiement réel | — | **bloqué** (accord / contrats) | — | — | — |

## Limites
- La recette n'est pas la production (volumétrie, réseau). Chromium sans interface ≠ appareil réel.
- Les signalements du balayage non reproduits (calendrier admin, niveaux admin, messages direction) restent « à surveiller ».

## Actions restantes
Test sur appareil Android ; relecture humaine des preuves (`reviewed_by` non rempli par l'agent).
