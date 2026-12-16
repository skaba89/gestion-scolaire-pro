# F07 — Audit DSIG AI Gateway (lecture seule)

Date : 2026-12-15. Dépôt audité : `skaba89/gestion-scolaire-pro`, branche `main` (8fe22a2c). Dépôt `dsig-ai-gateway` et service distant réel : **non consultés, non appelés** (hors périmètre et hors autorisation de cette session).

## 1. Ce qui est intégré

Côté `gestion-scolaire-pro`, l'intégration tient dans deux fichiers Python :

- `backend/app/core/config.py` — paramètres :
  - `AI_PROVIDER_MODE` (`external` par défaut, ou `dsig_only`), lu via `os.getenv`.
  - `DSIG_AI_GATEWAY_URL` — URL **configurable**, via `os.getenv`, jamais en dur.
  - `DSIG_AI_GATEWAY_KEY` — clé lue via `get_secret(...)` (jamais littérale dans le code).
  - `DSIG_AI_SYNTHETIC_DATA` (bool, défaut `False`) et `DSIG_AI_TIMEOUT_SECONDS` (défaut 60 s, validé entre 5 et 180 s).
  - Un validateur modèle refuse de démarrer si `AI_PROVIDER_MODE=dsig_only` et que l'URL n'est pas `http(s)://...`, que la clé fait moins de 32 caractères, **ou que `DSIG_AI_SYNTHETIC_DATA` n'est pas activé** (garde-fou RGPD, cf. §4).
- `backend/app/services/groq_service.py` — `_DsigGatewayClient` (POST `/v1/chat`) et `GroqService` :
  - En mode `dsig_only`, **aucun client externe (Groq/OpenRouter/Gemini/GLM) n'est instancié** : la passerelle DSIG est le fournisseur exclusif, sans repli.
  - En mode `external` (par défaut), la passerelle DSIG n'est pas utilisée ; comportement inchangé (Groq → OpenRouter → Gemini → GLM).

## 2. Configuration (URL / clé)

Conforme aux bonnes pratiques : URL et clé **toujours** via variables d'environnement / gestionnaire de secret (`get_secret`), jamais en dur. Aucune valeur par défaut non vide pour la clé. La clé n'est **jamais journalisée** : les logs n'exposent que le statut HTTP et un `x-request-id` (vérifié par le test `test_key_never_logged_even_on_rejection`, voir §5).

## 3. Gestion des erreurs / indisponibilité

Le client échoue **toujours explicitement**, jamais de réponse inventée ni de repli externe en mode `dsig_only` :
- Erreur réseau/timeout (`httpx.HTTPError`) → `DsigGatewayError("unavailable")`.
- HTTP 200 mais payload invalide (JSON corrompu, `text` absent/vide, `usage`/tokens de type incorrect) → échec explicite (**fail-closed**), pas de succès fabriqué.
- HTTP 401/403 → `misconfigured`.
- HTTP 429 → `quota` ou `busy` selon le code d'erreur renvoyé.
- HTTP 413/422 → `too_large`.
- Tout le reste → `unavailable`.
- Prompt trop long (système + dernier message, qui ne sont jamais tronqués) → refusé **avant** l'appel réseau (`too_large`), contrairement à l'historique qui peut être tronqué.

Pas de retry automatique implémenté côté client ; chaque échec remonte un message utilisateur clair (`_DSIG_ERRORS`) en français.

## 4. Données personnelles d'élèves

Point RGPD identifié et déjà traité dans le code : le mode `dsig_only` **refuse de démarrer** si `DSIG_AI_SYNTHETIC_DATA` n'est pas à `1`/`True` — garde-fou explicite tant qu'une DPIA (étude d'impact RGPD) sur l'envoi de données à la passerelle n'est pas conclue. D'après `docs/STATUT_ACTUEL.md` (entrée du 2026-12-09, GSP-AI-01), ce mode est à ce stade en **DEV uniquement**, avec sujet RGPD ouvert pour les données de mineurs. Aucun flux réel vers la passerelle n'a été observé envoyant des données d'élèves non synthétiques dans le code audité ; cela reste cependant à confirmer avec un accès réel à la passerelle et à son traitement interne (hors périmètre ici, cf. §7).

## 5. Tests réels exécutés

Environnement : PostgreSQL 16 (cluster local déjà actif), Redis local démarré, venv Python avec `backend/requirements.txt` installé.

### `backend/tests/test_dsig_gateway_provider.py` — **37/37 PASSED**

Entièrement simulé (`httpx.MockTransport`, aucun réseau réel). Sortie réelle :

```
collected 37 items
...
======================== 37 passed, 1 warning in 0.26s =========================
```

Couvre : réponse via passerelle sans fournisseur externe construit même avec `GROQ_API_KEY` présent ; streaming à fragment unique ; échecs explicites (indisponible/quota/occupé/mal configuré) sans jamais basculer vers un fournisseur externe ; troncature du prompt (historique perdu en premier, système/dernier message jamais coupés, refus si dépassement) ; non-journalisation de la clé ; fail-closed sur réponse 200 invalide (9 variantes) ; non-JSON en 200 ; erreurs malformées ne provoquant ni crash ni repli ; mode par défaut n'utilisant pas la passerelle ; validation de configuration (acceptation complète, refus de chaque champ manquant individuellement).

### `backend/tests/d08_gateway_http.py` — **non exécutable ici (recette opt-in, 2 tests en échec contrôlé)**

Ce fichier n'est pas un test unitaire mais une **recette d'intégration** qui appelle une vraie passerelle HTTP locale (`D08_SCHOOL_URL`, jetons `D08_*`, SHA/digest de build attendus) sur deux backends scolaires synthétiques. Sans cette infrastructure réelle (gateway + pile synthétique), les deux tests échouent **proprement** par `assert`/`pytest.fail` explicites (ex. `D08_GATEWAY_SHA doit...`, `D08_GATEWAY_SCHOOL_KEY doit contenir un jeton...`), sans exception non gérée. Conformément au périmètre de cette mission, **aucune tentative n'a été faite de simuler, héberger ou contacter un vrai service DSIG AI Gateway** (ni local type production, ni distant) pour faire passer ce fichier : ce test nécessite un accès réel à la passerelle, hors périmètre de cet audit.

## 6. Vérification anti-doublon (PR / branches)

- Aucune PR ouverte ni branche active ne porte sur F07/DSIG/gateway à la date de l'audit.
- Quatre PR liées à ce sujet existent mais sont **fermées et fusionnées** : #711 (GSP-AI-01, passerelle exclusive), #712 (fail-closed sur réponse 200 invalide), #732 et #733 (préparation de la recette D08). Leur contenu utile est déjà sur `main` (vérifié par diff ligne à ligne) ; la branche `feature/gsp-ai-01-dsig-gateway` contient même une régression obsolète (elle retirerait la validation stricte déjà présente sur `main` si on la fusionnait telle quelle — à ne pas réutiliser).
- La branche `docs/final99-phase2-audit-2026-12-15` (même date) liste explicitement F07 comme **`PENDING`**, non traité — confirme qu'aucun rapport équivalent n'existait avant celui-ci.

## 7. Risques identifiés

- **RGPD/mineurs** : le garde-fou `DSIG_AI_SYNTHETIC_DATA` est bien présent côté code, mais son application et la conclusion de la DPIA dépendent d'un processus externe au code ; à ne pas considérer comme résolu tant que cette DPIA n'est pas formellement close.
- **Pas de retry/backoff** : un échec de la passerelle (timeout, 429 busy) renvoie immédiatement un message d'erreur à l'utilisateur, sans nouvelle tentative automatique. Comportement actuellement voulu (` sans aucun repli externe`), mais à signaler si une meilleure disponibilité perçue est attendue.
- **Recette D08 non vérifiable ici** : son contenu (contrôle de cadence `GATEWAY_MIN_INTERVAL_SECONDS`, isolation multi-tenant via la passerelle, OCR/RAG réels) n'a pu être exécuté réellement faute d'accès à une instance de la passerelle — voir ci-dessous.

## 8. Ce qui resterait à vérifier avec un accès réel à la passerelle (hors périmètre de cette session)

- Exécution réelle de `backend/tests/d08_gateway_http.py` contre une vraie instance DSIG AI Gateway + pile synthétique (jetons, tenants, SHA/digest de build) pour valider : isolation multi-tenant via la passerelle, cadence minimale entre requêtes, comportement OCR et RAG, mode dégradé administratif.
- Confirmation côté `dsig-ai-gateway` (dépôt séparé, non audité ici) que la passerelle n'enregistre/ne retransmet elle-même aucune donnée d'élève réelle, et que son propre traitement respecte les contraintes RGPD jusqu'ici uniquement vérifiées côté client.
- Vérification en conditions réelles du comportement de la passerelle sous charge/429 (quota) pour confirmer que le code appelant réagit comme attendu (actuellement validé uniquement via mock).
- Statut final de la DPIA mineurs avant toute activation de `dsig_only` hors DEV.

## Conclusion

Aucun défaut fonctionnel évident n'a été trouvé côté `gestion-scolaire-pro` justifiant une correction dans le cadre de cet audit en lecture seule : le code est déjà fail-closed, sans repli externe en mode exclusif, avec clé/URL configurables et jamais journalisées, et un garde-fou RGPD explicite. Aucune modification fonctionnelle n'a donc été apportée.
