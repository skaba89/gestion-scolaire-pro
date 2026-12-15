# F13 — Consolidation UI/UX premium (audit réel)

Date : 2026-12-15
Branche : `final99-phase2/f13-ui-ux-consolidation`
Périmètre : préserver et consolider la direction de design posée par la PR #783 (palette saphir/bleu nuit, sidebar claire), sans refonte ni changement esthétique subjectif.

## 1. Ce qui a été vérifié

### 1.1 Direction de design existante (PR #783, commit `8fe22a2c`)
`git show 8fe22a2c --stat` depuis `main` confirme le périmètre déjà posé :
- `src/index.css` : passage du `--primary`/`--ring`/`--sidebar-*` du bleu nuit (`211 55% 20%`) vers le saphir (`224 76% 48%`), sidebar passée en fond clair (`--sidebar-background: 0 0% 100%`), item actif en saphir plein.
- `src/lib/palette.ts` : `DEFAULT_PALETTE` aligné sur le saphir (`#1d4fd7`), avec `FORMER_DEFAULTS` qui liste explicitement l'ancien bleu nuit (`#17324f`) comme valeur historique à ignorer lors de la détection de personnalisation école.
- `AdminLayout.tsx`, `SidebarLink.tsx`, `HomeBlocks.tsx`, `BadgeTable.tsx`, `BadgeDetailDialog.tsx`, `StudentCareers.tsx`, `ParentChildOverview.tsx`, 3 pages dashboard (admin/department/student) : alignées sur ces tokens.

Cette direction n'a pas été modifiée : aucune valeur de `--primary`, `--sidebar-*`, `DEFAULT_PALETTE` n'a été touchée dans ce travail.

### 1.2 PR/branches ouvertes en conflit potentiel
`gh api repos/skaba89/gestion-scolaire-pro/pulls?state=open` (10 PR ouvertes, #785–#794) : aucune ne porte sur l'UI/UX/F13/design — elles couvrent F02 à F15/F19 (perf HTTP, dette TS, RLS, offline, exports, reçu PDF, etc.). Pas de doublon à craindre côté PR.

`gh api repos/skaba89/gestion-scolaire-pro/branches` : branches anciennes `feat/design-dashboards`, `feat/design-palette-menu`, `feat/design-settings`, `fix/ui-lot1-visible-bugs`, `fix/ui-lot2-finish`, `fix/ui-no-dead-ends`, `fix/ui-demo-findings`, `fix/small-ui-defects` existent mais sont des branches orphelines sans PR ouverte (déjà fusionnées ou abandonnées) — non pertinentes pour ce travail.

### 1.3 État de référence (baseline, avant tout changement)
Depuis le worktree isolé `/tmp/gsp-f13`, sur `origin/main` (commit `a2552bd9`, après fusion de la PR #784/F19) :

```
npm ci                → OK
npm run build          → OK (vite build, succès, warnings de taille de chunk préexistants, non liés à F13)
npm run type-check     → ✓ TypeScript: 119 errors, baseline 119 — no new error.
npm run lint           → ✖ 1650 problems (0 errors, 1650 warnings)   [baseline préexistant]
```

`ts-baseline.json` sur `main` : 54 fichiers, **119 erreurs au total**. La PR #792 (F05, réduction 119→39) est encore **ouverte**, donc `main` n'a pas encore ce baseline réduit — aucune régression introduite ici par rapport à l'état réel de `main`.

### 1.4 Recherche d'incohérences visuelles réelles et vérifiables par lecture de code

Quatre vérifications objectives (pas de jugement esthétique) :

1. **Couleurs codées en dur contredisant la nouvelle direction (ancien bleu nuit `#17324f` / `211 55% 20%`)** : recherche exhaustive (`grep -rn "17324f\|211 55% 20%\|210 45% 31%"`). Les seules occurrences restantes sont dans le **thème sombre** (`.dark`, non touché par #783, qui ne portait que sur le thème clair) et dans `palette.ts` où elles sont **intentionnellement listées comme anciennes valeurs à détecter** (`FORMER_DEFAULTS`). Aucune incohérence : le thème clair est entièrement saphir, le thème sombre garde sa propre cohérence (fond sidebar sombre, texte lisible), et `palette.ts` fait exactement son travail de migration.

2. **Classes Tailwind dupliquées/contradictoires** : script d'analyse statique sur tous les `className` de `src/**/*.tsx` (hors modificateurs `sm:`/`dark:`/`hover:` qui sont des surcharges légitimes), recherche de valeurs concurrentes pour un même préfixe (`p-`, `m-`, `w-`, `h-`, `gap-`, `rounded-`, `flex-`, etc.) dans une même chaîne statique. Sur ~2900 `className` analysés, aucune vraie contradiction trouvée : les correspondances initiales (`gap-x-*`/`gap-y-*`, `flex-1`/`flex-col`, `rounded-2xl`/`rounded-bl-md`) sont des utilitaires Tailwind orthogonaux (axes différents), pas des conflits.

3. **Tokens de couleur centralisés** : les 3 pages tableau de bord (`admin/Dashboard.tsx`, `department/DepartmentDashboard.tsx`, `student/StudentDashboard.tsx`) utilisent toutes de façon cohérente le même jeu de composants partagés `HomeHeader`/`FigureStrip`/`HomeSection`/`HomeEmpty` de `src/components/dashboard/home/HomeBlocks.tsx` — pas de duplication de logique de présentation entre elles.

4. **Boutons/formulaires sans composant partagé** : 51 fichiers utilisent une balise `<button>` brute hors de `src/components/ui/`. Examen : il s'agit majoritairement d'éléments non représentables par le composant `Button` partagé sans changement de comportement (icônes de réaction de message, items de sélecteur d'emoji, bascules d'onglets personnalisées, boutons de fermeture de dialogue natifs, pages publiques avec charte graphique propre au site vitrine). Remplacer ces usages par `<Button>` serait une refonte de comportement non demandée et risquée (taille de clic, focus, styles spécifiques), pas une correction d'incohérence ponctuelle. Aucun cas trouvé où un composant bouton/formulaire strictement équivalent existe déjà dans la même page et est ignoré par erreur.

## 2. Conclusion honnête

**Aucune incohérence visuelle concrète et vérifiable par lecture de code n'a été trouvée** au-delà de ce que la PR #783 a déjà corrigé. La direction de design saphir/sidebar claire est appliquée de façon cohérente dans le thème clair, le thème sombre garde sa propre cohérence interne, les tokens centralisés (`palette.ts`, `index.css`, `tailwind.config.ts`) sont bien la source unique de vérité, et les 3 pages dashboard réutilisent les mêmes composants partagés.

Conformément à la consigne, **aucun changement cosmétique arbitraire n'a été fait** et **aucune PR n'est ouverte** pour ce chantier : il n'y a rien de concret à y mettre sans tomber dans un jugement esthétique subjectif ou une refonte non demandée.

## 3. Travaux restants / limites de l'environnement

- **Captures d'écran réelles** : impossibles depuis cet environnement cloud sans navigateur piloté (pas d'instance Playwright avec affichage, pas d'accès réseau à une instance déployée de l'app pour un rendu visuel). Cette vérification visuelle finale devra être faite dans un environnement avec navigateur (ex. `npm run test:e2e` avec captures, ou revue manuelle) — non réalisée ici, et ce rapport ne prétend pas l'avoir fait.
- Si un test de smoke Playwright existant (`tests/e2e`) doit confirmer l'absence d'erreur console après un changement visuel, cela reste à faire **le jour où un changement UI réel sera identifié** — aucun changement n'a été fait ici qui nécessiterait de relancer ce test.
- Si de futures PR (F02 HTTP, F05 dette TS, etc.) modifient des fichiers partagés comme `index.css`/`palette.ts`/`tailwind.config.ts`, une revue de cohérence F13 pourra être relancée à ce moment-là avec la même méthode.
