# F06 — Offline-first / PWA : audit de l'existant (15 décembre 2026)

Chantier F06 du programme FINAL99 Phase 2. Aucune PR ni branche ouverte
pour "offline"/"pwa"/"f06" au moment de l'audit (`gh api .../pulls?state=open`,
`gh api .../branches` — seule #784, F19/OVH, est ouverte). Un audit antérieur
existe déjà : [`docs/mobile/PWA_AUDIT.md`](docs/mobile/PWA_AUDIT.md), daté du
15/07/2026 avec deux compléments (15/08, 22/08/2026), listé comme « périmé »
dans l'index `docs/readiness/final99/README.md` (livrable #15, OFFLINE_VALIDATION).

**Constat principal : l'audit de juillet-août n'est pas périmé sur le fond.**
Vérification directe du code ce jour : tous les constats du document restent
exacts. Ce rapport ne le reproduit pas ; il le complète par deux points
vérifiés aujourd'hui et une correction mineure appliquée.

## 1. Ce qui fonctionne réellement (preuve obtenue aujourd'hui)

- **Tests unitaires offline exécutés réellement** : `npx vitest run
  src/offline src/lib/__tests__/offline-persistence.test.ts` →
  **60/60 tests passent** (5 fichiers : `outbox.test.ts`, `purge.test.ts`,
  `syncEngine.test.ts`, `draftSync.test.ts`, `offline-persistence.test.ts`).
  La file d'actions offline (`src/offline/outbox.ts`, 260 lignes),
  la synchronisation (`syncEngine.ts`), le rejeu de brouillons
  (`draftSync.ts`) et la purge (`purge.ts`) sont des briques réelles,
  testées, pas des stubs.
- **Build frontend réel exécuté** : `npm ci` puis `npm run build`
  aboutissent sans erreur (31 s). Par défaut (`VITE_ENABLE_PWA` non défini,
  donc `false`), seuls `sw-schoolflow.js` (SW maison) et `sw.js` (SW
  killer, copié tel quel depuis `public/`) sont présents dans `dist/` ;
  aucun SW Workbox n'est généré — confirme le constat de l'audit de juillet.
- **Un vrai scénario E2E offline existe déjà** : `tests/e2e/journeys/
  11-offline-attendance-sync.spec.ts` coupe le réseau avec
  `context.setOffline(true)`, fait pointer un enseignant hors ligne,
  vérifie la non-duplication côté serveur après resynchronisation. Un
  second (`10-offline-privacy.spec.ts`) couvre la confidentialité des
  données en cache. **Je n'ai pas pu les exécuter dans cet environnement**
  : `global-setup.ts` exige deux conteneurs Docker (Postgres + API) et
  aucun démon Docker n'est disponible ici (`docker ps` échoue : pas de
  socket). Je ne fabrique donc aucune preuve d'exécution E2E — seule
  l'existence et le contenu du test sont vérifiés par lecture directe.

## 2. Point nouveau vérifié aujourd'hui : le flag VITE_ENABLE_PWA=true écrase le SW killer, pas seulement "cohabite"

L'audit de juillet dit (§1) : *« si deux SW cohabitent, le dernier
enregistré gagne le scope / »*. Test réel effectué aujourd'hui :
`VITE_ENABLE_PWA=true npm run build` → le plugin VitePWA (mode
`generateSW`) écrit son service worker généré sous le nom **`dist/sw.js`**,
c'est-à-dire **au même chemin** que le SW killer copié depuis
`public/sw.js`. Le second écrase le premier au build : il n'y a pas deux
fichiers qui "cohabitent" en production avec ce flag actif, il n'en reste
qu'un seul — celui de Workbox. Le SW killer (dont le rôle est de
désinscrire les anciens SW corrompus, cf. l'incident documenté dans
`public/sw.js`) disparaît alors complètement du build. Ce n'est pas un
risque différent de celui déjà identifié, mais une précision utile avant
toute décision sur l'activation du flag : si l'équipe veut un jour activer
`VITE_ENABLE_PWA`, il faudra explicitement renommer la sortie Workbox
(`filename` dans la config VitePWA) pour que le killer survive, ou assumer
son retrait. Aucun changement de code effectué sur ce point (hors scope
d'un audit) — juste documenté avec la preuve du build.

## 3. Correction appliquée (mineure, sûre)

Le complément du 22/08/2026 de l'audit signalait une dette assumée :
`public/pwa-192x192.png` et `public/pwa-512x512.png` étaient en réalité
des JPEG malgré leur extension `.png`, et le premier faisait 1024×1024 px
réels (pas 192×192), faute d'outil de traitement d'image disponible à
l'époque. **Un outil (`convert`/ImageMagick, et Pillow) est disponible
dans cet environnement** : j'ai régénéré les deux fichiers en PNG
véritable aux dimensions annoncées par leur nom
(`convert ... -resize 192x192` / `-resize 512x512`), vérifié avec `file`
et `identify` (preuve : PNG 192×192 et PNG 512×512, tous deux 8-bit
sRGB), et corrigé `public/manifest.webmanifest` en conséquence
(`sizes: "192x192"` au lieu de `"1024x1024"`). Aucune autre modification.

## 4. Ce qui reste à construire (inchangé par rapport à l'audit de juillet, confirmé aujourd'hui)

1. **Offline read-only des données métier** : React Query reste un cache
   mémoire volatile (`persistQueryClient`/`@tanstack/query-persist-client`
   introuvable dans le code — recherche faite aujourd'hui, aucun résultat).
   Rien n'est consultable hors ligne au-delà des assets statiques.
2. **Exécution réelle des E2E offline** dans un environnement avec Docker
   (Postgres + API) pour obtenir une preuve d'exécution, pas seulement de
   lecture de code.
3. **Décision produit sur VITE_ENABLE_PWA** (Workbox vs SW manuel) à
   trancher avant toute activation en production, avec le point du §2
   ci-dessus pris en compte.
4. **Nettoyage** `public/sw.js`/`service-worker.js` reliquats — non traité
   ici, hors scope d'un audit (changement de comportement en prod à ne pas
   faire sans validation humaine).
5. Allègement du bundle (`vendor-pdf` 619 kB, `index` 1,33 MB non gzippés)
   — confirmé par le build de ce jour, inchangé depuis juillet.

## 5. Honnêteté du score

L'offline-first de cette application est, à ce jour, **une file d'écriture
différée testée unitairement (60/60) pour un flux (présences)**, plus un
cache d'assets statiques — pas un mode hors-ligne général pour les données
métier. L'affirmation « largement fait » de l'audit de juillet concernait
l'installabilité PWA (manifest + icônes, désormais corrigées) et les
notifications, pas la lecture de données hors ligne, qui reste `🔴 à faire`
comme déjà indiqué en juillet.
