# P608 — Protocole de test mobile et hors ligne (propriétaire)

- **Date** : 2026-12-19. **Base** : `origin/main`, lecture du code.
- **Statut** : protocole **à exécuter par le propriétaire** sur des appareils physiques. Aucun résultat d'appareil n'est revendiqué ici. Les parcours Playwright simulés (phase 4) **ne valent pas** test sur appareil.
- Ce protocole complète celui de la phase 5 (`docs/final99/phase5/10_MOBILE_OFFLINE_FIRST.md`, 8 étapes Android).
- **Données** : comptes de **recette ou de démo** uniquement, avec des données fictives. Jamais la production. Aucune capture ne doit montrer de nom réel d'élève.

## 1. Ce que le code prévoit (à confirmer sur appareil)

| Élément | Code | Attendu sur appareil |
|---|---|---|
| Cache du service worker | `vite.config.ts` : Workbox `CacheFirst` sur les ressources statiques de même origine, **jamais `/api`** ; 100 entrées, 7 jours | L'interface s'ouvre hors ligne ; aucune réponse d'API n'est servie depuis le cache |
| Base hors ligne | IndexedDB `SchoolFlowOfflineDB` (Dexie, `src/lib/offlineDb.ts`) : appels et notes en attente, élèves, classes et matières en cache, chaque ligne avec son `tenantId` | Saisie possible sans réseau, envoi au retour du réseau |
| Purge à la déconnexion | `App.tsx` (`auth:clear-cache`) → `purgeAllOfflineData()` (`src/offline/purge.ts`) : vide la file, les brouillons et le cache des élèves | Après déconnexion, plus aucune donnée dans IndexedDB |
| Session expirée sans déconnexion | `purgeOfflineReferenceData()` : les saisies non envoyées sont **gardées pour leur auteur**, les données de référence sont effacées ; `settleKeptOfflineWork()` efface les saisies gardées si un **autre** utilisateur se connecte | Rien ne passe d'un utilisateur à l'autre |
| Envoi avant déconnexion | `flushBeforeLogout()` : délai de 8 s, renvoie le nombre de saisies non envoyées | Avertissement si des saisies vont être perdues |
| Application native | Capacitor `com.schoolflow.pro` (`capacitor.config.ts`) | Se teste séparément de la PWA (§3, colonne « APK ») |

**Constat (ORANGE)** : la base IndexedDB n'est **pas chiffrée** (aucun chiffrement dans `offlineDb.ts`). Les noms d'élèves mis en cache, des mineurs, sont lisibles par quiconque accède au profil du navigateur tant que la session reste ouverte. La correction possible : chiffrement AES-GCM avec une clé WebCrypto non exportable, propre à chaque utilisateur. C'est un changement important (stockage de données de mineurs) qui demande un **plan et un OK**. Il touche aussi une décision RGPD.

## 2. Matériel et relevés

Pour chaque appareil, noter :
- le modèle, la version d'Android ou d'iOS, le navigateur et sa version ;
- le mode testé : PWA installée, navigateur, ou APK ;
- le réseau : Wi-Fi, 4G, 3G, ou « 3G lente » imposée par les outils de Chrome ;
- le SHA de la version testée, lu sur `/api/health/ready`.

Appareils visés :
- au minimum 1 Android d'entrée de gamme (≤ 3 Go de RAM) et 1 Android récent ;
- 1 iPhone si possible (Safari : pas de Background Sync, quotas de stockage plus stricts).

Inspection de la base : sur Android, avec Chrome sur ordinateur, ouvrir `chrome://inspect`, raccorder le téléphone en USB avec le débogage activé, puis aller dans **Application > IndexedDB > SchoolFlowOfflineDB**. Sur iPhone : Safari sur Mac, menu Développement.

## 3. Grille de test

Chaque ligne se note OK / KO / NA, avec une capture (anonymisée) et un commentaire.

| # | Scénario | Étapes | Attendu | PWA Android | APK Android | iPhone |
|---|---|---|---|---|---|---|
| M1 | Installation | Ajouter à l'écran d'accueil, relancer depuis l'icône | Plein écran, bonne icône | | | |
| M2 | Connexion par rôle | Enseignant, puis administrateur, puis parent | Menus du rôle, aucun débordement horizontal | | | |
| M3 | Scan de badge | Page Scan, autoriser la caméra, badge imprimé | Élève reconnu, un seul passage enregistré | | | |
| M4 | Appel hors ligne | Ouvrir la classe en ligne, **mode avion**, faire l'appel | Bandeau « hors ligne », appel « en attente » | | | |
| M5 | Persistance | Fermer l'application en mode avion, la rouvrir | L'appel est toujours en attente | | | |
| M6 | Synchronisation | Réactiver le réseau | Envoi automatique ; sur ordinateur, l'appel apparaît **une seule fois** | | | |
| M7 | Réseau lent | 3G lente : ouvrir le tableau de bord, une liste d'élèves, puis enregistrer un appel | Pas d'écran blanc ; indicateur de chargement ; enregistrement abouti ou erreur claire | | | |
| M8 | Coupure pendant l'envoi | Couper le réseau **pendant** la synchronisation, puis le rétablir | Aucun doublon, aucune perte | | | |
| M9 | Déconnexion avec saisies en attente | Mode avion, faire un appel, se déconnecter | Avertissement du nombre de saisies non envoyées | | | |
| M10 | Purge à la déconnexion | Se déconnecter (réseau actif), inspecter IndexedDB | `pendingAttendance`, `cachedStudents`… **vides** | | | |
| M11 | Changement d'utilisateur | Enseignant A hors ligne → session expirée → enseignant B se connecte | B ne voit **rien** de A ; les saisies de A sont effacées | | | |
| M12 | Même utilisateur après expiration | A hors ligne → session expirée → A se reconnecte | Les saisies de A sont **conservées** puis envoyées | | | |
| M13 | Changement d'établissement | Compte rattaché à 2 établissements de recette : basculer | Aucune donnée de l'établissement précédent ; `tenantId` cohérent dans IndexedDB | | | |
| M14 | Lisibilité | Tableaux, formulaires, boutons, en portrait et paysage | Pas de texte coupé ; cibles tactiles ≥ 44 px | | | |
| M15 | Mise à jour | Après un déploiement en recette, rouvrir l'application | Nouvelle version chargée (`autoUpdate`), pas d'écran blanc | | | |

## 4. Critères de sortie

- **VERT** : M1 à M13 OK sur au moins 2 Android, M14 et M15 sans KO bloquant.
- **ORANGE** : iPhone non testé, ou KO non bloquant documenté avec un ticket.
- **ROUGE** : tout doublon (M6, M8), toute perte de saisie (M5, M8, M12) ou toute fuite entre utilisateurs ou établissements (M10, M11, M13). Un ROUGE bloque la diffusion mobile.

## 5. Restitution

Envoyer la grille remplie et les captures. Je consignerai les résultats sans les modifier dans ce document (§6), avec la date, l'appareil et le SHA. Un KO donne lieu à un correctif avec un test de régression rouge avant la correction.

## 6. Résultats

Aucun pour l'instant. Le test Android annoncé pour le 18-12 n'a pas été reçu.

## 7. Plan : chiffrement des données hors ligne (décidé le 2026-12-19, par délégation du propriétaire)

**Constat** : `SchoolFlowOfflineDB` (Dexie) stocke en clair :
- les noms et matricules des élèves (`cachedStudents` : `firstName`, `lastName`, `registrationNumber`) ;
- les appels et notes en attente (`pendingAttendance.reason`, `pendingGrades.score`, `comments`) ;
- la file d'envoi (`offline_actions`, `src/offline/outbox.ts`).

**Décision** : chiffrer le **contenu** des enregistrements, mais pas les champs d'index. `tenantId`, `classroomId`, `synced`, `syncStatus`, `createdAt` et `localId` restent en clair, car aucun ne contient de nom.

| Élément | Choix |
|---|---|
| Algorithme | AES-GCM 256 (`crypto.subtle`), IV aléatoire de 12 octets par enregistrement ; `localId` ou `id` en données authentifiées (un chiffré déplacé sur une autre ligne est refusé) |
| Clé | `generateKey(..., extractable: false)`, une par **utilisateur et établissement**, conservée dans une table Dexie dédiée (un `CryptoKey` se stocke sans être exportable) |
| Déconnexion | `purgeAllOfflineData()` **supprime aussi la clé** (effacement cryptographique) : si la purge d'une table échoue, ses données restent illisibles |
| Session expirée (V15) | la clé de l'auteur est conservée tant que ses saisies non envoyées le sont ; elle est effacée par `settleKeptOfflineWork()` si un autre utilisateur se connecte |
| Migration | à l'ouverture, les lignes en clair existantes sont chiffrées puis réécrites (version Dexie 3), sans perte de saisie non envoyée |
| Contexte non sécurisé | sans `crypto.subtle` (HTTP hors localhost), le mode hors ligne **refuse de mettre en cache** les données nominatives au lieu de les écrire en clair |

**Ce que cela protège** :
- la lecture des fichiers du navigateur par une autre application ou une copie à froid, pour les données déjà purgées ;
- l'inspection rapide de la base (outils de développement) ;
- les restes après une purge incomplète.

**Ce que cela ne protège pas** (limite assumée et affichée) : une personne qui utilise le navigateur **avec la session ouverte** lit les données comme l'application.

**Tests requis (rouges avant)** :
- vitest : un enregistrement écrit puis relu en brut ne contient ni `firstName` ni `lastName` ;
- un chiffré déplacé sur une autre ligne est refusé ;
- après déconnexion, la clé est supprimée et l'ancien chiffré est illisible ;
- la migration des lignes en clair se fait sans perte ;
- en contexte non sécurisé, aucune écriture nominative ;
- E2E « hors connexion » existants inchangés.

**Lot** : une PR frontend (`src/lib/offlineDb.ts`, `src/offline/outbox.ts`, `src/offline/purge.ts` et un nouveau `src/offline/crypto.ts`), sans changement d'API ni de schéma serveur. Elle sera implémentée après les lots IA en cours. Des essais sur appareil (M10, M11) suivront la livraison.
