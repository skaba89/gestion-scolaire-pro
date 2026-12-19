# DSIG AI Performance V1 – P02/P03, candidat recette

Base : `82f2a3e` ; candidat non déployé. Données synthétiques uniquement, DPIA inchangée.

## Contrat et sécurité

- `POST /api/v1/ai/chat`, format V2 : `{"messages":[{"role":"user","content":"Bonjour"}],"stream":true}`.
- `text/event-stream` : événement `delta` avec JSON `{"text":"..."}`, événement terminal `done` avec `{}`, ou `error` avec un message contrôlé. Pas de succès après une erreur ou une fin de connexion sans terminal.
- V2 sans `stream` et V1 non-streaming renvoient toujours leur JSON. V1 avec streaming conserve les événements `data:` et marque la fin par `[DONE]`.
- En `dsig_only`, le backend utilise exclusivement `POST /v1/chat/stream` (Contabo via tunnel). Le navigateur ne voit jamais la clé DSIG ni le serveur Ollama. Fermeture de la génération par déconnexion/AbortController ; timeout total côté connecteur ; aucun faux découpage d'une réponse bloquante.
- Les contrôles existants (JWT, compte, rôle staff, plan, module, limites de débit et de taille) restent exécutés par le même endpoint. Pas de modification des permissions ni du garde `DSIG_AI_SYNTHETIC_DATA`. L'indication synthétique n'est pas un filtre de contenu : la recette doit exclure réellement les données personnelles.
- Trois interfaces utilisent le flux via `apiClient` (widget général, enseignant/département, IA Insights). Annulation explicite, état de chargement, réponse partielle signalée et exclue de l'historique, annulation et effacement lors d'un changement d'établissement/compte.
- Prompt DSIG simplifié en français, 8 tours maximum et plafond existant de 6 000 caractères ; dernière question et système conservés sans troncature ; 128 tokens pour question courte sans historique, sinon plafond de 256. Si le modèle atteint la limite, le flux est marqué incomplet. Les calculs de référence restent à faire par le moteur métier, jamais par ce candidat.

## Proxy et qualification recette

Lecture statique : nginx `docker/nginx.conf` transmet `/api/` et `/api-proxy/` en HTTP/1.1, timeout de lecture 300 s, et compression amont désactivée. Le type SSE n'est pas dans `gzip_types` ; le backend renvoie `X-Accel-Buffering: no` et `Cache-Control: no-cache, no-store, no-transform`. Nginx honore cet en-tête sauf configuration contraire de l'instance. Le Caddy externe et le tunnel réels ne sont pas inspectables ici.

Avant toute activation :
1. Installer le candidat Gateway P01 en environnement de recette isolé, sans toucher à la production, conserver le tunnel et la clé côté backend.
2. Exécuter le test navigateur de recette sur GSP DEMO avec une question synthétique et observer plusieurs fragments distincts avant le terminal. Mesurer premier fragment et durée, avec et sans reverse proxy. Comparer à froid/à chaud, en même prompt. Ne jamais journaliser la question, la réponse, la clé ni un token JWT.
3. Déclencher « Arrêter » en cours de génération ; vérifier fermeture côté Gateway et libération de la file. Tester timeout, réponse longue tronquée, 401/403/429, abonnement 402, changement de tenant et utilisateur.
4. Si buffering Caddy/nginx effectivement observé, faire valider une modification ciblée de la seule route SSE en recette ; ne pas agir sur la configuration publique sans accord séparé.
5. Contrat et écrans doivent être qualifiés avant publication, le VPN/tunnel existant conservé, Ollama jamais accessible depuis Internet.

## Retour arrière

Revenir aux images candidates précédentes du backend et frontend, sans migration, sans agir sur les bases, sans arrêter le tunnel et sans retirer les services historiques. La route Gateway non-streaming reste disponible. Ne déployer ni fusionner automatiquement : les 6 checks CI doivent être verts, puis validation propriétaire.

## Preuves locales (non preuve terrain)

- Pytest ciblé route/rôles/quotas/config/connecteur : 83 réussites. Transport HTTPX simulé, progression avant consommation du deuxième fragment, fermeture, timeout, erreur terminale et limite ; ce n'est pas une inférence réelle.
- Vitest ciblé : lecteur SSE (UTF-8 fragmenté, flux interrompu), état React progressif, arrêt, plan 402 et délais. Type-check : 0 erreur. ESLint ciblé : sans erreurs. i18n : aucune nouvelle clé manquante, 5 clés FR préexistantes signalées sans blocage.
- Qualification P02 GSP DEMO, performance et non-régression de la stack réelle : **NO-GO** tant que les résultats CI complets et les preuves de terrain ne sont pas disponibles.
