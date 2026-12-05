# Triage du parcours E2E « URL d'un autre établissement »

## Preuve

La CI de la PR #656 (run `47449064560`) a échoué sur
`tests/e2e/journeys/02-isolation-and-roles.spec.ts:95` :
`page.waitForURL(/temoin-e2e\/admin\/students/)` dépasse 60 s,
y compris au retry. Cinq autres jobs CI étaient verts.

## Contrat et tests fournis

Les tests unitaires de `src/lib/tenant-path.test.ts` couvrent
la fonction pure `ownTenantPath()` :
- rediriger l'URL d'un autre établissement vers le tenant authentifié ;
- préserver la sous-route, sans accorder de droits via une URL ;
- ne pas rediriger le `SUPER_ADMIN` ni l'utilisateur de son propre tenant ;
- rejeter les URL sans préfixe correspondant et les contextes incomplets.

Exécution dans le dépôt :

```bash
npx vitest run src/lib/tenant-path.test.ts
```

## Attention : une réussite unitaire ne clôture pas l'incident E2E

Le code `TenantRoute.tsx` attend actuellement l'alignement du contexte
sur le tenant indiqué **dans l'URL** avant de rendre `ProtectedRoute.tsx`,
qui décide de la redirection vers le tenant authentifié.

Cela suggère une interaction entre les deux gardes de routage, mais la cause
doit être confirmée par les traces Playwright et par un test navigateur réel.
La fonction pure `ownTenantPath()` n'est pas nécessairement fautive.

Un correctif de `TenantRoute` / `ProtectedRoute` affecterait les frontières
de sécurité. Le dépôt impose donc un plan validé par un humain avant
modification. Ne pas désactiver le test E2E, augmenter simplement son timeout,
ni autoriser l'URL étrangère par défaut.

## Critères de clôture

1. Navigation URL étrangère → URL du tenant propriétaire sur navigateur réel.
2. Aucun flash d'identité ou de données de l'école étrangère.
3. Les accès API étrangers continuent de répondre 403/404.
4. Le parcours et la CI complète passent sur le même SHA candidat.
5. Le correctif ne modifie pas les droits du SUPER_ADMIN.

## Anomalie supplémentaire identifiée (non corrigée dans ce lot)

La fonction actuelle utilise `pathname.startsWith(`/${urlSlug}`)` sans vérifier la frontière de segment. Ainsi, pour un slug `ecole-a`, le chemin `/ecole-aa/admin/students` partage ce préfixe et peut être transformé en une route inattendue. Ce cas doit être traité comme une correction de routage à risque sécurité, avec plan et validation humaine, plus un test de régression dédié avant fusion. Les tests de cette PR ne prétendent pas démontrer que ce cas est résolu.
