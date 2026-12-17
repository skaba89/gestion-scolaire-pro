# 03 — Suivi des pull requests, phase 4

- **Date** : 2026-12-17 (mis à jour au fil de la campagne).
- **SHA de base** : `main` `9f09d9b0` ; état au 2026-12-17 16 h UTC : `main` `29dd5f1f`.
- Aucune PR n'est fusionnée sans l'accord explicite du propriétaire ; aucune auto-fusion.

| PR | Lot | Objet | CI au départ | Cause réelle | Action | État |
|---|---|---|---|---|---|---|
| #820 | P406 | Vite 7.3.8 + copie de Vite de Vitest 8.3.8 | Security Scan rouge au 1er passage | la 1re version ne corrigeait que la copie principale ; Vitest embarque sa propre copie (8.3.5) | 2e commit : `overrides.vitest.vite ~8.3.7` | fusionnée par accord → `c80a546d`, CI 13/13 |
| #819 | P401 | Audit final V30 | E2E rouge | panne GitHub : dépôt apt Microsoft en 403 (aucun lien avec le code) | job relancé ; preuves à actualiser après #820 | CI verte ; contenu à actualiser (RC2, REC) |
| #817 | P402 | Dossier RC | Security Scan rouge (Vite) | faille Vite | mise à jour avec `main` après #820 ; SHA de la RC à porter à la tête retenue | RC2 `6c5c5386` ; fusionnée par le propriétaire → `721e625c` |
| #816 | P403 | Documentation commerciale V28 | Security Scan rouge (Vite) | faille Vite | sous-agent : retrait des promesses non démontrées, correction `Privacy.tsx` (AES-256) | fusionnée par accord → `2cfdcc90` |
| #799 | P404 | Gouvernance des données | Security Scan rouge (Vite) | faille Vite ; test de la lacune à requalifier | sous-agent : xfail strict documenté ou correction ; plan pour tout changement RLS/migration | fusionnée par accord → `6c5c5386` (5077 passed, 1 xfailed strict) ; 3 décisions RGPD en attente |
| #792 | P405 | Dette TypeScript | Security Scan rouge (Vite) | faille Vite ; 39 erreurs restantes | sous-agent : objectif 0 erreur sans `any`/`ts-ignore` | fusionnée par accord → `a06a75e2` ; 0 erreur TypeScript |
| #823 | balayage | Onglet WhatsApp masqué aux rôles sans droit, 400 du compte plateforme, libellé Élève/Étudiant des badges | — | défauts trouvés par le balayage des menus | 3 correctifs + tests | fusionnée par accord → `b4981d78` (RC3) |
| #824 | test | Parcours des cycles rejouable sur base réutilisée | — | cycle archivé gardant le niveau d'une série précédente | nettoyage en fin de test, 2 passages PASS en REC | fusionnée par accord → `29dd5f1f`, CI 6/6 |
| #822 | badges | Photo et classe sur les cartes élèves | — | classe non transmise par `_card_row` | sous-agent : champ additif, requête groupée, test anti-fuite | fusionnée par accord → `0c2f4260` |

## Règles appliquées

- Mise à jour des branches par fusion de `main` (pas de rebase, pas de force push).
- Un échec CI d'infrastructure est relancé une fois ; un échec répété est analysé comme un défaut.
- Aucun test supprimé ni affaibli ; aucun délai augmenté.
