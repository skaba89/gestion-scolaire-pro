# Notes de version — campagne FINAL99 Phase 2

Référence : dépôt `skaba89/gestion-scolaire-pro`, état au 15 décembre 2026. Liste établie à partir des
Pull Requests réellement ouvertes dans cette campagne (branches `final99-phase2/*` et `fix/ci-flaky*`),
via `gh api repos/skaba89/gestion-scolaire-pro/pulls?state=all&per_page=100`. Une ligne par PR, un
résumé factuel de ce qu'elle apporte réellement — aucune extrapolation au-delà du contenu de la PR.

**Aucune des PR listées ci-dessous n'est fusionnée dans `main` au 15 décembre 2026, à l'exception de la
PR #784 (F19).** Elles sont donc à considérer comme des livrables en revue, pas comme des changements déjà
en production. La production (`42cd75e9`) n'a pas été modifiée par cette campagne.

| PR | Chantier | État | Ce qu'elle apporte réellement |
|---:|---|---|---|
| #784 | F19 — pack OVH | fusionnée | 15 scripts de préparation VPS OVH (lecture seule, garde-fou `PENDING_OVH_ACCESS`), `OVH_EXECUTION_GUIDE.md`, `OVH_PENDING_TASKS.md` ; aucune exécution réelle faute d'accès au VPS. |
| #785 | F08 — reçu PDF famille | ouverte | Nouvel endpoint `GET /api/v1/payments/families/{parent_id}/receipt/{receipt_number}/pdf/` : génère un reçu PDF serveur (WeasyPrint) pour un encaissement famille couvrant plusieurs enfants, chose qui n'existait qu'en JSON auparavant. Portée strictement filtrée par famille (404 inter-familles). |
| #786 | F07 — audit DSIG AI Gateway | ouverte | Audit en lecture seule de l'intégration DSIG AI Gateway existante (clé/URL en variables d'environnement, jamais journalisée, gestion fail-closed des erreurs). Aucun code modifié. |
| #787 | F02 — performance HTTP | ouverte | Mesure HTTP réelle (p50/p95/p99) sur 4 endpoints métier, environnement isolé jetable (PostgreSQL 16 + Redis), tenant synthétique à 1 000 élèves. Aucun nouveau problème de performance trouvé sur ce périmètre ; aucune correction de code proposée. |
| #788 | F06 — audit offline-first/PWA | ouverte | Confirmation de l'audit PWA existant (relecture de code + build réel + 60/60 tests `vitest` offline). Correction mineure : deux icônes PWA qui étaient en réalité des JPEG mal nommés, régénérées en PNG réel. Test E2E Playwright offline non exécuté (pas de démon Docker disponible), signalé comme tel plutôt que fabriqué. |
| #789 | F03 — export CSV impayés | ouverte | Nouvel endpoint `GET /api/v1/payments/invoices/export/` (CSV des factures en retard), même patron de sécurité que l'export paiements déjà en production. 73 tests backend passés. Qualification réelle des exports CSV existants (`EXPORT_QUALIFICATION.md`). |
| #790 | F14 — audit sécurité | ouverte | Preuves HTTP réelles (pas une relecture de code) sur RLS, IDOR, SQLi, rate limiting, environnement jetable avec MFA TOTP réel. Aucune vulnérabilité exploitable trouvée dans le périmètre testé ; aucun correctif de code. 133/133 tables avec RLS forcée confirmées. |
| #791 | F15 — couverture scolaire/universitaire | ouverte | Audit de la couverture fonctionnelle scolaire et universitaire (LMD) par appels HTTP réels sur un établissement universitaire chargé réellement. 295 tests ciblés passés, 0 échec ; balayage de 314 routes GET × 9 rôles sans erreur 5xx. Aucun défaut bloquant trouvé. |
| #792 | F05 — dette TypeScript | ouverte | Réduction mesurée de la dette TypeScript : 119 → 39 erreurs (`npm run type-check`, ratchet `scripts/check-ts-baseline.mjs`). |
| #793 | F12 — qualification démo | ouverte | Qualification réelle (contre-vérifiée par requêtes SQL indépendantes) du jeu de données et d'un échantillon des scénarios de démonstration documentés. |
| #794 | F04 — test de charge au-delà de 50 utilisateurs | ouverte | Prolonge F02 au-delà de 50 utilisateurs concurrents. Résultat honnête : 0 % d'erreur jusqu'à 50 utilisateurs, effondrement net entre 50 et 60 (saturation du pool de connexions DB d'un seul worker uvicorn). 500 utilisateurs non atteints de façon représentative ; le rapport le dit explicitement plutôt que d'extrapoler. |
| #795 | F10 — validation WhatsApp | ouverte | Audit et validation de l'intégration WhatsApp Cloud API déjà existante (destinataires fictifs uniquement) ; aucun nouveau canal créé. |
| #796 | F13 — consolidation UI/UX | ouverte | Audit de consolidation UI/UX qui préserve la direction de design posée par la PR #783 (palette, sidebar), sans la modifier. |
| #797 | F09 — Mobile Money bac à sable | ouverte | Vérification de l'intégration Mobile Money existante (idempotence, gestion des échecs) en mode strictement bac à sable — aucun appel réseau vers un fournisseur réel, aucune clé API réelle. |

## Hors périmètre de cette liste

Les chantiers du prompt maître qui n'ont, à ce jour, aucune PR ouverte identifiable (ex. F01, F11, F16, F17, F18 lui-même,
F20) ne figurent pas ci-dessus : seules les PR réellement constatées sur GitHub sont listées, conformément à la règle de
ce document.
