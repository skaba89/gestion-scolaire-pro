# 01 — Audit initial, FINAL99 phase 4

- **Date** : 2026-12-17, 06 h 30 – 07 h 00 UTC.
- **SHA de référence** : `main` = `9f09d9b0` (#818).
- **Environnement** : poste de travail = VPS OVH partagé (lecture seule sur la production et la recette).
- **Auteur** : agent Claude Code. Relecture humaine : _à faire_.

## 1. Constats (commandes exécutées)

| # | Point | Constat | Commande / preuve |
|---:|---|---|---|
| 1 | Branche `main` | `9f09d9b0`, historique linéaire, règle `protect-main` (6 contrôles obligatoires, branche à jour) | `git log origin/main -1` |
| 2 | Derniers commits | 42 commits depuis la production `42cd75e9` (correctifs V15, V27, audits F02–F16, montants NUMERIC) | `git log 42cd75e9..origin/main` |
| 3 | Modifications locales non commitées | aucune dans les worktrees de travail ; démo : scripts de test non versionnés (`~/gsp-demo`) | `git status` |
| 4 | PR ouvertes | #792, #799, #816, #817, #819 ; ouvertes le 17-12 : #820 (Vite) | `gh pr list` |
| 5 | CI en erreur | **Security Scan** rouge sur #792, #799, #816, #817 : nouvelle faille critique Vite GHSA-p4f5-76q4-ffq7 (publiée le 16-12 à 17 h 26 UTC) ; #819 : E2E rouge pour panne d'infrastructure GitHub (dépôt apt Microsoft en 403), relancé | journaux des jobs |
| 6 | Branches en conflit | aucune PR en conflit (`mergeStateStatus` = BLOCKED par la CI, pas DIRTY) | `gh pr view --json mergeStateStatus` |
| 7 | Rapports des phases précédentes | `docs/readiness/final99/` (phase 2–3), `docs/v28`, `docs/v29`, `docs/v30` (PR ouvertes) | — |
| 8 | Migrations Alembic | 104 révisions, **une seule tête** `20261214_0004` | `backend/alembic/versions` |
| 9 | Fonctionnalités présentes | inventaire `docs/readiness/INVENTAIRE-FONCTIONNEL.md` ; parcours V27 (18 scénarios) ; balayage des menus en cours (`07_RAPPORT_TESTS.md`) | — |
| 10 | Tests | 453 fichiers de tests backend, 219 fichiers Vitest, 51 parcours Playwright (dont 33 parcours « real stack ») ; CI de `main` verte | `git ls-files` ; `gh run list` |
| 11 | Versions déployées | **PROD** `42cd75e9` (image du 14-12), schéma `20261213_0001` (relevé du 15-12) ; **REC** `d9d24f96`, schéma `20261214_0004` ; **DÉMO** interface ≡ `9f09d9b0`, API `cfe845fb` | `docker inspect`, journaux |
| 12 | Ressources VPS | voir `05_AUDIT_VPS_OVH.md` : **disque 91 %**, swap pleine | `df`, `free` |
| 13 | Git / Docker / PostgreSQL | PostgreSQL 16.15 en PROD et en REC ; Docker 29.1.3 ; images construites sur le VPS | `postgres --version` |
| 14 | Travaux depuis le 16-12 | #818 (scan des cartes), #819 (audit V30), #820 (Vite) | — |
| 15 | Consignes | `CLAUDE.md`, `backend/CLAUDE.md`, `src/CLAUDE.md`, `AGENTS.md` lus | — |

## 2. Matrice d'état

VERT = complet et testé · ORANGE = partiel ou qualification insuffisante · ROUGE = bloquant, absent ou en erreur · GRIS = non vérifiable.

| Domaine | État | Preuve | Fichier | Risque | Action corrective | Dépend de | Priorité | Critère d'acceptation |
|---|---|---|---|---|---|---|---|---|
| CI des PR | ROUGE | Security Scan rouge (Vite) | `package.json` | élevé | #820 Vite 7.3.8 | — | P0 | 6/6 verts sur toutes les PR |
| Dette TypeScript | ORANGE | 119 erreurs sur `main`, 39 sur #792 | `scripts/check-ts-baseline.mjs` | moyen | P405 | #820 | P0 | 0 erreur, sans `any`/`ts-ignore` |
| Gouvernance des données / RGPD élève sans compte | ORANGE | #799 non fusionnée ; lacune identifiée | `backend/app` (RGPD) | élevé (mineurs) | P404 | décision propriétaire si RLS/migration | P0 | anonymisation testée, finances conservées |
| Promesses de sécurité inexactes | ROUGE | `Privacy.tsx` annonce AES-256 inexistant | `src/pages/public/Privacy.tsx` | élevé (juridique) | P403 | — | P0 | texte exact, test |
| Mentions légales | ROUGE | absentes | — | élevé | informations éditeur à fournir | humain | P0 | page validée par un humain |
| Release candidate | ORANGE | #817 vise `5d9b9798`, `main` = `9f09d9b0` | `docs/v29` | moyen | P402 | #820 | P0 | SHA unique, rejoué en REC |
| Recette alignée sur la RC | ROUGE | REC en `d9d24f96` | — | élevé | P408 (accord requis) | P402 | P0 | REC = SHA RC, parcours rejoués |
| Multi-tenant / RLS | VERT (REC) | #759, #790 (IDOR réels refusés), 136/136 tables restaurées sous RLS | `SECURITY_REPORT.md` | — | relecture humaine | — | P1 | relecture signée |
| Migrations | ORANGE | NUMERIC rejouée en REC (25,5 s) ; pas en PROD | `MIGRATION_VALIDATION.md` | moyen | fenêtre de maintenance | accord PROD | P0 | répétition sur la RC |
| Restauration | ORANGE | 48,2 s en REC ; perte max 24 h ; copie distante réelle non restaurée | `BACKUP_RESTORE_REPORT.md` | élevé | P426 | accord | P0 | restauration B2 isolée chronométrée |
| Performance | ROUGE au-delà de 50 | p95 ≈ 1 s à 50, 1,8–30 s à 100 | `PHASE3_AUDIT.md` | élevé | P410/P411 | hôte calme | P1 | p95 < 500 ms à la cible choisie |
| Hors ligne | ORANGE | émulation Chromium seulement | `OFFLINE_FIRST_REPORT.md` | moyen | P419/P420 | appareils | P1 | essai sur appareil réel |
| Supervision | GRIS | aucune preuve d'alerte reçue | `deploy/vps/scripts/surveillance.py` | élevé | P427 | canal autorisé | P1 | alerte reçue sur incident simulé |
| Mobile Money réel | ROUGE (bloqué) | bac à sable seulement | `MOBILE_MONEY_STATUS.md` | élevé | P413 | contrats opérateurs | P2 | transaction réelle autorisée et réconciliée |
| WhatsApp / SMS | ORANGE | aucun envoi réel (interdit sans accord) | `WHATSAPP_VALIDATION.md` | moyen | P414 | accord | P1 | envoi de test autorisé |
| IA | ORANGE | données synthétiques seulement (DPIA) | `AI_GATEWAY_REPORT.md` | moyen | P422 | DPIA | P2 | DPIA validée |
| Disque du VPS | ROUGE | 91 % utilisé, 9,4 Go libres | `05_AUDIT_VPS_OVH.md` | élevé (tous produits) | nettoyage ciblé autorisé | accord | P0 | < 80 % |
| Badges : photo et classe | ORANGE | classe non transmise à la page Badges | `school_life.py` `_card_row` | faible | lot badges (PR en cours) | — | P1 | classe et photo visibles, test anti-fuite |

## 3. Ce qui n'est pas refait

Les chantiers validés en phase 3 (#759, #790, #791, #795, #797, #809–#815, #818) ne sont pas repris ; seules leurs réserves
figurent dans `02_POINTS_ROUGES.md`.
