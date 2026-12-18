# 01 — Audit différentiel (P501)

- **Date** : 2026-12-17, 19 h 55–20 h 30 UTC.
- **SHA** : `main` `d270e3ec` (code applicatif identique à RC3 `b4981d78` : les commits suivants sont des tests et de la documentation).
- **Environnement** : VPS OVH partagé, en lecture seule. Le dépôt est lu depuis le worktree `~/gsp-p500`.
- **Méthode** : `git log`, `gh pr list`, `gh run view`, `docker ps` / `docker inspect` (variables `RELEASE_SHA`), `curl` sur `/health`, `df`, `free`.

## Baseline annoncée et état réel

| Élément | Baseline de la mission | Constaté le 17-12 à 20 h UTC | Écart |
|---|---|---|---|
| `main` | `d270e3ec` | `d270e3ec` (#819 fusionnée à 19 h 38) | aucun |
| PR ouvertes | 0 | 0 au départ ; #825 ouverte ensuite par la phase 5 | — |
| CI `main` | verte | run 50140489929 : Frontend 1532/1532, Browser Smoke 3/3, E2E 70/70 (12,6 min), Backend PostgreSQL **5083 passés, 2 ignorés, 1 xfail** | la baseline indiquait 5077 : 6 tests ajoutés depuis |
| Score | 59–60 | #821 fusionnée à 19 h 06 avec **59/100**. Le commit `6d7125b1` (alerte reçue, 60/100) a été poussé après la fusion : il est repris ici, dans `docs/final99/phase4/` | à corriger : fait dans cette PR |
| Alerte de supervision | — | `ALERT_EMAIL` ajouté en production le 17-12 à 19 h 29 UTC, avec l'accord du propriétaire ; **réception confirmée** par le propriétaire | acquis |

## Environnements

| Environnement | Version (`RELEASE_SHA`) | Révision Alembic | Santé | Remarque |
|---|---|---|---|---|
| LOCAL / `main` | `d270e3ec` | head `20261214_0004` (montants NUMERIC exacts) | CI verte | — |
| REC `~/gsp-rec` | `b4981d78` (RC3) | `20261214_0004` | conteneurs `healthy` ; 20/20 contrôles métier, 70/70 parcours (17-12) | voir phase 4, rapport 06 |
| DÉMO `~/gsp-demo` | `073dd240` | non relevée | `healthy` | commit de la branche de #822 (badges) **avant fusion**, pas un SHA de `main` ; IA locale (Ollama + passerelle DSIG) |
| PROD | `42cd75e9` | `20261213_0001` (exercice B2 du 17-12) | `GET /health` 200 | **52 commits de retard** sur `main` ; la migration NUMERIC n'est pas appliquée ; mise à jour soumise à l'accord du propriétaire |

## Hôte partagé

| Mesure | Valeur | Commande |
|---|---|---|
| Disque | 74 % (26 Go libres) | `df -h /` |
| Mémoire | 11,4 Gio au total, 3,8 Gio disponibles | `free -m` |
| Swap | **4095 / 4095 Mio (plein)** | `free -m` |
| Charge | 2,8 (1 min) | `uptime` |

Avec la swap pleine, les chargements de modèles IA et les campagnes de charge restent risqués (voir 08 et 06).

## Travaux concurrents

La commande `ListAgents` liste 4 autres sessions : site vitrine DSIG, MineFleet, et deux sessions sur la passerelle IA DSIG. **Aucune ne travaille sur Gestion Scolaire Pro.** Les sessions IA gèrent les conteneurs `gsp-demo-ia-*` : la phase 5 ne les modifie pas.

## Nouveaux constats

1. **Test ignoré en CI** : `test_family_receipt_pdf_text_content` est ignoré parce que l'outil `pdftotext` est absent du runner. Le contenu du reçu PDF familial n'a donc jamais été vérifié en CI. Correction : **#825**, qui passe par `pypdf`, déjà en dépendance.
2. **Deuxième test ignoré** : `TestSqliteIsGracefullyNotApplicable` est ignoré sous PostgreSQL par conception. Ce test vise SQLite et s'exécute dans le job SQLite. Statut justifié.
3. **xfail strict** : `test_rgpd_student_without_account_gap.py` documente la lacune RGPD de #799 (P504). Il n'est pas masqué.
4. **IA en production** : `AI_PROVIDER_MODE` n'est pas défini, donc le mode `external` s'applique par défaut. **Aucune clé de fournisseur ni passerelle DSIG n'est configurée** (présence vérifiée sans afficher de valeur). En production, l'assistant est donc indisponible et **aucune donnée ne part vers une IA externe**. Le mode sans IA est celui qui s'applique.
5. **Journalisation IA** : `backend/app/api/v1/endpoints/core/ai.py` écrit l'e-mail de l'utilisateur dans les journaux à chaque requête de chat ou d'audit. Il y a 23 appels `logger.*` contenant `email` dans `backend/app`. C'est une donnée personnelle dans les journaux (P512) : à corriger.
6. **Audit IA** : `POST /ai/audit` envoie au modèle un `data` arbitraire fourni par le client. Le composant `AIAuditButton` n'est importé nulle part, donc il s'agit de code mort côté interface. Il faudra le retirer ou le protéger avant toute activation (DPIA).
7. **IA de démo** : un délai dépassé au démarrage de llama-server a été observé le 17-12 à 12 h 21 UTC, avec la swap pleine. La session IA l'a corrigé à 14 h 26 UTC. Depuis, 5 chargements ont pris de 5,1 à 6,6 s. Détails dans 08.

## Limites

- Lecture seule : aucune commande n'a modifié le VPS, à l'exception de l'ajout d'`ALERT_EMAIL`, autorisé et décrit dans la phase 4, rapport 14.
- La révision Alembic de la production provient du rapport de l'exercice B2 de 17 h 19 UTC. Elle n'a pas été relue directement dans la base de production.
