# 03 — Suivi des pull requests, phase 4

- **Date** : 2026-12-17 (mis à jour au fil de la campagne).
- **SHA de base** : `main` `9f09d9b0`.
- Aucune PR n'est fusionnée sans l'accord explicite du propriétaire ; aucune auto-fusion.

| PR | Lot | Objet | CI au départ | Cause réelle | Action | État |
|---|---|---|---|---|---|---|
| #820 | P406 | Vite 7.3.8 + copie de Vite de Vitest 8.3.8 | Security Scan rouge au 1er passage | la 1re version ne corrigeait que la copie principale ; Vitest embarque sa propre copie (8.3.5) | 2e commit : `overrides.vitest.vite ~8.3.7` | CI en cours |
| #819 | P401 | Audit final V30 | E2E rouge | panne GitHub : dépôt apt Microsoft en 403 (aucun lien avec le code) | job relancé ; preuves à actualiser après #820 | en cours |
| #817 | P402 | Dossier RC | Security Scan rouge (Vite) | faille Vite | mise à jour avec `main` après #820 ; SHA de la RC à porter à la tête retenue | en attente de #820 |
| #816 | P403 | Documentation commerciale V28 | Security Scan rouge (Vite) | faille Vite | sous-agent : retrait des promesses non démontrées, correction `Privacy.tsx` (AES-256) | en cours |
| #799 | P404 | Gouvernance des données | Security Scan rouge (Vite) | faille Vite ; test de la lacune à requalifier | sous-agent : xfail strict documenté ou correction ; plan pour tout changement RLS/migration | en cours |
| #792 | P405 | Dette TypeScript | Security Scan rouge (Vite) | faille Vite ; 39 erreurs restantes | sous-agent : objectif 0 erreur sans `any`/`ts-ignore` | en cours |
| (nouvelle) | badges | Photo et classe sur les cartes élèves | — | classe non transmise par `_card_row` | sous-agent : champ additif, requête groupée, test anti-fuite | en cours |

## Règles appliquées

- Mise à jour des branches par fusion de `main` (pas de rebase, pas de force push).
- Un échec CI d'infrastructure est relancé une fois ; un échec répété est analysé comme un défaut.
- Aucun test supprimé ni affaibli ; aucun délai augmenté.
