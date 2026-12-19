# P606 — Performance et scalabilité (analyse statique, mise à jour phase 6)

- **Date** : 2026-12-18. **Base** : `origin/main` après la fusion de #837 (`b0dd27ff`).
- **Méthode** : lecture du code uniquement (`git grep` / `git show` sur `origin/main`). Aucune charge, aucune base, aucun conteneur, aucun test exécuté pour ce document.
- **Référence** : l'inventaire complet E1–E16, la configuration et le protocole de mesure sont dans `docs/final99/phase5/annexes/A2_P506_P507_PERFORMANCE_EXPORTS.md` (SHA `d270e3ec`). Ce document ne le recopie pas. Il revérifie chaque constat sur le code actuel et fixe le plan de P606.
- **Aucun gain n'est revendiqué.** Les gains attendus restent des hypothèses tant qu'ils n'ont pas été mesurés selon le protocole A2 §7.

## 1. Changements du code depuis A2

Les commits touchant `backend/app` ou `backend/alembic` entre `d270e3ec` et `origin/main` sont les suivants :

| Commit | Effet performance |
|---|---|
| `211549c6` #827 — enfants du parent chargés en 3 requêtes au lieu de 2 + N (P506) | **Corrige E9** (N+1 de `/parents/children/`). Fusionné avec la CI verte ; pas de mesure de latence. |
| `d50ff374` #826 (P512, journaux de l'assistant) | Aucun |
| `3d72c439` #829 (P505 F1, type de fichier détecté) | Aucun |

## 2. Revérification des constats sur `origin/main`

| # | Constat A2 | Preuve sur `origin/main` | État |
|---|---|---|---|
| E1/E2 | Exports CSV synchrones, 5 000 lignes, bloc unique | `finance/payments.py` : `LIMIT 5000` aux lignes 330 et 825, `StreamingResponse` aux lignes 361 et 858 | **Ouvert** |
| E3/E4 | `overview` et `dashboard-kpis` sans cache | Aucun cache dans `core/analytics.py`. Dans `finance/payments.py`, le seul « cache » est l'idempotence des écritures (l. 613), qui ne concerne pas ces agrégats | **Ouvert** |
| E5 | `attendance/stats` sans période par défaut | Fichier non modifié depuis A2 | **Ouvert** |
| E6/E7/E8 | Faux `total`, `count()` à chaque page | Fichiers non modifiés depuis A2 | **Ouvert** (P2) |
| E9 | N+1 `/parents/children/` | Corrigé par #827 | **Fermé** (non mesuré) |
| E10/E12/E13 | Index manquants sur `invoices(tenant_id, created_at)`, `payments(tenant_id, payment_date)`, `student_check_ins(tenant_id, student_id, checked_at)` | `student_check_ins` n'a d'index que sur `tenant_id`, `session_id` et `kiosk_device_id`. Les deux autres index sont absents | **Ouvert** |
| E14 | WeasyPrint dans la requête | Fichiers non modifiés depuis A2 | **Ouvert** |
| E15 | `bcrypt` dans la boucle d'événements à la connexion | `core/auth.py:307` est en `async def login`, et `verify_password` est appelé directement vers la ligne 331. `run_in_threadpool` n'est utilisé que pour le chargement de l'utilisateur (`security.py:635`) | **Ouvert** |
| E16 | `async def` avec une `Session` synchrone | Un comptage brut des lignes `async def` sous `endpoints/` donne 137, toutes fonctions confondues. Ce n'est pas la même métrique que les 103 endpoints à `Session` d'A2, donc les deux nombres ne se comparent pas | **Ouvert** (à recompter avec la méthode A2) |
| §3 | Pas de clé `cpus:` dans le compose du VPS | `git grep "cpus:" deploy/vps` ne trouve rien | **Ouvert** |
| §3 | Pool `pool_size` / `max_overflow` configurables, sans `pool_timeout` ni `pool_recycle` explicites | `core/database.py:31-32,82-83` | **Ouvert** |
| §4 | Table `jobs` jamais purgée | Aucun `DELETE FROM jobs` ni aucune purge dans `backend/app` | **Ouvert** |

Bilan : **1 constat fermé (E9) ; les autres sont toujours présents.** Aucun constat P0 n'a été identifié. Les P1 d'A2 §5 sont inchangés.

## 3. Plan P606 : exports asynchrones (P1-1)

Il reprend le rang 3 d'A2 §6. Le contrat est précisé ci-dessous pour une décision. **Rien n'est implémenté**, car le changement est important : nouvel endpoint, finance, plus de 3 fichiers. Il exige un plan écrit et un « OK » explicite.

1. **Rétrocompatibilité.** `GET /payments/export/` et `GET /payments/invoices/export/` restent synchrones et ne changent pas sous le seuil. Au-delà, ils répondent comme aujourd'hui tant que la bascule n'est pas activée. La bascule est un réglage, désactivé par défaut.
2. **Nouveaux endpoints** :
   - `POST /payments/exports/` (filtres identiques) renvoie `202` avec `{job_id}`. `job_id` vaut `hash(tenant, utilisateur, filtres, jour)`, ce qui rend l'appel idempotent.
   - `GET /payments/exports/{job_id}/` renvoie l'état, la progression et, une fois terminé, un lien.
3. **Worker ARQ.** Le travail SQL et CSV s'exécute via `asyncio.to_thread`, pour ne pas bloquer la boucle (cf. A2 §4). Le fichier est déposé dans le stockage objet (`core/storage.py`), sous un préfixe par tenant.
4. **Lien de téléchargement.** Il passe par l'API, avec contrôle du tenant, du créateur et de la permission `payments:read`. Il n'y a pas d'URL publique MinIO. Le lien expire au bout d'une durée **à décider**, 24 h étant proposé.
5. **Audit.** L'événement `EXPORT_*` est émis à la création, avec les mêmes champs qu'aujourd'hui, plus un événement au téléchargement.
6. **Purge.** Les fichiers et les lignes `jobs` de plus de N jours sont purgés. Cela couvre aussi la dette « jobs jamais purgés ». La durée N relève d'une **règle de conservation des données**, qui demande une validation propriétaire.
7. **Tests requis** :
   - rouge avant / vert après ;
   - cross-tenant sur l'état et le lien ;
   - parent limité à ses enfants ;
   - compte restreint par cycle ;
   - 403 sans `payments:read` ;
   - idempotence (deux POST donnent un seul job) ;
   - expiration du lien ;
   - suite PostgreSQL (RLS réelle).
8. **Front.** Un bouton « Préparer l'export » s'affiche au-delà du seuil, avec suivi d'état. Le flux actuel ne change pas sous le seuil.

## 4. Lots à faible risque proposés ensuite (chacun avec plan + OK)

| Lot | Contenu | Pourquoi maintenant | Changement important ? |
|---|---|---|---|
| L1 | Migration d'index `CONCURRENTLY IF NOT EXISTS` sur les 3 index de E10/E12/E13 | Tris paginés ; à valider par `EXPLAIN (ANALYZE, BUFFERS)` en recette avant/après | Oui (migration) |
| L2 | `login` : `verify_password` via `run_in_threadpool` | Le processus est figé à chaque connexion ; pic du matin non mesuré | Oui (auth) |
| L3 | `pool_timeout` court (échec 503 rapide) + `cpus:` explicites api/postgres sur le VPS | Protège les autres produits de l'hôte mutualisé | Oui (infra, modification du VPS) |
| L4 | Cache TTL 30–60 s de `overview` / `dashboard-kpis` (comptes non restreints, clé tenant + périmètre) | Parcours le plus lent ; tests cross-tenant obligatoires | Oui (finance) |
| L5 | Période par défaut pour `attendance/stats` et la moyenne des notes | Coût borné dans le temps | Oui (décision produit : sens des chiffres) |

## 5. Campagne de charge

- La campagne n'est **pas lancée**. Elle demande un environnement isolé, un accord, un budget CPU/RAM du VPS mutualisé et un créneau (décisions D-perf du plan 03).
- L'outil versionné est `scripts/qualification/run_rec_business_load.py`. Le protocole est celui d'A2 §7 : ordre ABBA, 3 passages, la dispersion est publiée, et un gain n'est retenu que s'il dépasse la dispersion.
- Il n'y a **pas d'accès au VPS depuis ce poste**. Les mesures de recette, de démo et de production restent « non vérifiées » dans ce document.

## 6. Décisions humaines requises

1. OK sur le plan des exports asynchrones (§3) : seuil de bascule, durée de validité du lien, durée de conservation des fichiers et des `jobs`.
2. Ordre des lots L1–L5.
3. Accès en lecture seule au VPS et créneau/budget de la campagne de charge.

### Décisions retenues (2026-12-18, par délégation du propriétaire)

| Sujet | Décision | Raison |
|---|---|---|
| Seuil de bascule asynchrone | **1 000 lignes** ; le comportement synchrone ne change pas en dessous | La plupart des exports d'établissement restent instantanés |
| Validité du lien | **24 h**, téléchargement par l'API uniquement | Usage du jour même ; aucune URL MinIO publique |
| Conservation des fichiers d'export | **7 jours**, puis purge | Ce sont des données financières nominatives : le minimum utile |
| Conservation des lignes `jobs` | **30 jours** (statut seulement ; les résultats volumineux sont purgés avec les fichiers) | Assez pour le support et le diagnostic |
| Ordre des lots | 1) **L2** login hors de la boucle d'événements ; 2) **exports asynchrones** (§3) ; 3) **L1** index ; 4) **L4** cache ; 5) **L5** période, alignée sur D-KPI-6 ; **L3** (VPS) seulement quand l'accès au VPS existe | Du plus petit gain sûr au plus large ; L1 exige un `EXPLAIN` en recette ; L3 touche l'hôte mutualisé |

Les durées de conservation sont des valeurs de configuration, modifiables sans migration. Elles restent à rapprocher de la politique RGPD (décisions D1–D11) lorsqu'elle sera arrêtée.

## 7. Effet sur le score

Aucun. E9 est corrigé mais non mesuré. Les autres constats sont ouverts et aucune mesure nouvelle n'existe. La dimension performance de `26_SCORE_MATURITE.md` est **inchangée**.
