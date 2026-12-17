# 06 — Qualification de la RC2 en recette (lot P408)

- **Date** : 2026-12-17, 11 h 47 – 12 h 40 UTC.
- **SHA qualifié** : `6c5c5386` (RC2). `main` est ensuite passé à `721e625c` (#817, documentation seule : aucun code modifié).
- **Environnement** : recette `gsp-rec` sur le VPS OVH partagé (projet compose séparé, réseau interne, données fictives,
  frontend 127.0.0.1:18080). PostgreSQL 16, schéma `20261214_0004`. **Production non touchée** (`42cd75e9`).
- **Autorisation** : accord du propriétaire le 2026-12-17 (« ok » à la proposition de déployer la RC2 en recette et de rejouer les parcours).
- **Nature des tests** : tests **réels** sur la stack de recette (API, worker, PostgreSQL avec RLS, Redis, MinIO).
  Mobile Money : mode **test/sandbox** uniquement, aucune transaction réelle. Aucun envoi réel.

## Commandes exécutées

| Étape | Commande | Résultat |
|---|---|---|
| Images | `docker build` API (`RELEASE_SHA=6c5c5386`) et frontend (`VITE_API_URL=/api`) depuis `git archive 6c5c5386`, conteneurs bridés `--cpu-shares 128` | images `gsp-rec-{api,worker,frontend}:6c5c5386` |
| Sauvegarde | `pg_dump -Fc` avant arrêt | `sauvegardes/predeploy-20261217T114725Z.dump`, 8,7 Mo, relisible (`pg_restore --list`) |
| Migrations | `alembic upgrade head` | aucune à appliquer (déjà `20261214_0004`), code 0 |
| Redémarrage | `docker compose up -d --wait api worker frontend` | santé 200 ; **coupure ≈ 34 s** (11:47:28 → 11:48:02) |
| Intégrité | totaux financiers avant/après (36 colonnes) | identiques |
| Droits | tables sans `SELECT` pour `rec_app` | aucune |
| RLS | tables `relrowsecurity` + `relforcerowsecurity` | 138 |
| Contrôles métier | `tools/business_check.py --write` | **20/20** |
| Parcours | Playwright, `playwright.journeys.config.ts` de la RC2, 1 worker, conteneur `--cpus 1 --memory 2g` | **70 passed, 0 échec, 0 ignoré** (29,2 min) |

## Écarts et incidents

1. **Script de mise à jour** : `tools/maj_rec.sh` s'arrêtait après l'arrêt de l'API lorsqu'aucune migration n'était
   à jouer (`grep` sans résultat + `pipefail`). Étapes terminées à la main, script corrigé (`|| true`).
   La coupure de 34 s inclut ce temps.
2. **Quota d'élèves de la recette** : le 1er essai des parcours a échoué dès l'inscription (HTTP 429, `max_students`
   1006/1000 sur le tenant fictif ULS, accumulé par les campagnes précédentes). C'est le contrôle de quota qui
   fonctionne, pas une régression. Le quota du tenant ULS **de recette** a été porté à 20 000, comme le tenant
   témoin ; essai interrompu conservé (`evidence/e2e-rc2-6c5c5386-essai1-quota`), puis série complète rejouée.

## Couverture des 70 parcours

Inscription et affectation, isolation et rôles, notes et bulletin PDF, frais / facture / Mobile Money (sandbox) puis
solde en espèces, présences enseignant, règles académiques, historiques, concurrence d'inscription, alertes précoces,
portails par rôle (admin : 65 entrées de menu, 0 défaut), hors ligne (confidentialité, synchronisation des présences),
admission → inscription, réinscription et transfert, rendez-vous parents-enseignants, e-learning, modules et cycles,
LMD (UE, ECUE, compensation, rattrapage), devoirs notés, historique des badges, menus restreints par cycle, et
dix parcours finance anti-IDOR / RBAC / idempotence (factures, paiements, reçus, exports).

## Preuves (hors dépôt, sur le VPS)

- `~/gsp-rec/evidence/maj-6c5c5386-20261217T114725Z/` : `journal.txt`, `totaux_avant.txt`, `totaux_apres.txt`,
  `totaux_diff.txt` (vide), `business_check.json`, `alembic.txt`.
- `~/gsp-rec/evidence/e2e-rc2-6c5c5386/` : `run.log`, `results.json`.

## Limites

- La recette n'est pas la production : volumétrie, réseau et charge différents. Aucune mesure de performance ici.
- Navigateur Chromium sans interface sur le serveur : **pas** un test sur appareil réel (Android prévu le 2026-12-18
  par le propriétaire, à consigner séparément).
- #823 (correctifs du balayage des menus) n'est pas dans la RC2 : sa fusion produirait une RC3 à requalifier.
- La recette a été mise en pause vers 12 h 52 UTC par une autre session (accord du propriétaire, banc d'un autre
  projet) ; images et données inchangées.

## Retour arrière

`REC_SHA=d9d24f96` (images conservées) ou `pg_restore` de `sauvegardes/predeploy-20261217T114725Z.dump`.

## Actions restantes

- Décider de la fusion de #823 (puis RC3 et nouvelle qualification courte).
- Test sur appareil Android réel.
- Toute action en production : accord explicite séparé, fenêtre de maintenance, sauvegarde et images de retour arrière.

## Addendum : RC3 `b4981d78` (15 h 11 – 15 h 45 UTC)

Accord du propriétaire. Coupure 20,6 s, aucune migration, totaux identiques, RLS 138, contrôles métier 20/20, parcours 69/70 : le parcours des cycles échouait sur un niveau laissé par la série RC2 (base réutilisée) ; niveau libéré (données fictives), parcours rejoué PASS ; test corrigé par #824. 1er essai arrêté en préparation par la limite de 5 connexions/min (contrôles métier lancés juste avant). Preuves : `~/gsp-rec/evidence/maj-b4981d78-20261217T151106Z`, `e2e-rc3-b4981d78*`. Détail : 16.
