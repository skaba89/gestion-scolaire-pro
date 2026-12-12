# Vague du 12 décembre 2026 — requalification REC de `11b5a1d4`

Rapport daté. Chaque résultat provient d'une exécution réelle sur la REC isolée du VPS
(`~/gsp-rec`, réseau interne sans Internet, données strictement fictives, opérateurs
de paiement simulés). Les fichiers bruts restent sur le VPS dans
`~/gsp-rec/evidence/wave-20261212/` et `~/gsp-rec/evidence/load/` (non versionnés).

**Candidat** : `11b5a1d4cf0ded756e55d8a6c55adf4dd9ca049f` (`main` après #711 à #733).
`main` est depuis passé à `882f3f2d` (#734), qui ne modifie que `docs/STATUT_ACTUEL.md` :
le code est identique à celui du candidat.

**Production** : `e0e134b9` (depuis le 2026-12-08), non modifiée par cette vague.

## 1. Synthèse

| Contrôle | Résultat | Statut |
|---|---|---|
| CI | 6/6 jobs, run [48883298414](https://github.com/skaba89/gestion-scolaire-pro/actions/runs/48883298414), `GO_CI` | PASS |
| Mobile Money | 25/25 tests PostgreSQL 16 réels (`run_p0_finance_rec.py`), opérateur simulé | PASS (simulé) |
| Isolation des établissements | 190/190 tests PostgreSQL sous NOBYPASSRLS ; E2E 70/70 (7 tests × 10) | PASS |
| Sécurité | CI Security Scan vert ; issues P0 #675, #676 et #719 ouvertes | EN ATTENTE (décision humaine) |
| Restauration | instance distincte, empreinte identique, RTO 89,5 s | PASS |
| Intégrité financière | 0 écart facture/paiements après restauration et après charge | PASS |
| Performance (REC alignée sur la production) | 10 utilisateurs : atteint ; 25 : atteint sauf exports ; 50 : p95 dépassé | **FAIL** |
| Retour arrière | `11b5a1d4` → `e0e134b9` en 32,3 s, puis retour en 43,9 s | PASS |
| Observabilité | sondes cron, alerte disque réelle levée puis close, copie hors site quotidienne | PASS |

Aucun contrôle n'a reçu de relecture indépendante : le manifeste
`evidence/OPERATIONAL-11b5a1d4.json` laisse `reviewed_by` vide. Le portail
`evaluate_operational_p0_p1.py` rend donc **NO_GO** tant qu'un relecteur humain n'a pas signé.

## 2. Préalables REC

- Images construites depuis `11b5a1d4` : API, worker, frontend (build de production).
- Sorties réseau : l'API et le worker ne résolvent aucun nom externe (`Temporary failure in name resolution`).
- Rôle runtime `rec_app` : `rolsuper = f`, `rolbypassrls = f`.
- Schéma : Alembic `20261207_0001` (head) ; 131/131 tables en RLS ENABLE + FORCE.
- Établissements fictifs : `universite-la-source-demo` et `temoin-e2e`.

## 3. Mobile Money (simulé)

`scripts/qualification/run_p0_finance_rec.py` sur une base PostgreSQL 16 jetable
(loopback, `rec_synthetic`, migrée à `head`) : **25 réussis** en 44,7 s. Couvre
l'initiation concurrente (une seule initiation active par facture), les crashs avant et
pendant l'appel, les webhooks rejoués et l'isolation.

Premier lancement : 6 échecs, car la base jetable n'était pas migrée. Une fois migrée
comme en CI, 25/25.

**Aucun opérateur réel ni sandbox opérateur** n'a été appelé : la recette Orange/Wave en
sandbox reste à faire, et les paiements réels restent NO-GO.

## 4. Isolation des établissements

- **PostgreSQL** : 190 réussis, 0 ignoré (flux Wave/Orange Money, suites RLS sous rôle
  restreint, isolation et clés étrangères croisées).
- **E2E** : `run_p0_tenant_rec.py` avec `02-isolation-and-roles.spec.ts --repeat-each=10`,
  sur le build de production de la REC (`127.0.0.1:18080`), Chromium
  (image `mcr.microsoft.com/playwright:v1.57.0-noble`) : **70/70** de 07:27:54 à 07:32:31 UTC.
- Une première série contre le serveur de développement Vite a donné 66/70 : 4 pages
  blanches, dues à une compilation à froid de plus de 30 s sous forte charge de l'hôte.
  Ce n'étaient pas des fuites. Elle n'est pas retenue, mais elle est conservée.
- Note de configuration : la CSP du frontend autorise `http://localhost:*` et non
  `127.0.0.1`. `E2E_API_ORIGIN` doit donc utiliser `localhost`.

## 5. Retour arrière

Sur la REC, bascule des images de `11b5a1d4` vers celles de la production
(`e0e134b9`), puis retour.

| Étape | Durée | Santé | Contrôles métier |
|---|---|---|---|
| `11b5a1d4` → `e0e134b9` | 32,3 s | `healthy`, `rls: active`, schéma à jour | exit 0 |
| `e0e134b9` → `11b5a1d4` | 43,9 s | `healthy`, `rls: active`, schéma à jour | exit 0 |

Aucune migration entre les deux versions : le retour arrière ne touche pas au schéma.

**Écart en production** : les images `*:rollback-*` n'existent plus sur l'hôte. Avant le
prochain déploiement, il faut étiqueter les images courantes comme images de retour
arrière (ce que fait `deploy/vps/deploy.sh`).

## 6. Restauration (`restore-20261212T080112Z`)

| Étape | Résultat |
|---|---|
| `pg_dump -Fc` | 2 405 349 octets, 145 entrées TABLE DATA |
| Écriture marqueur après le dump | absente de la restauration (les 2 marqueurs présents sont antérieurs au dump) |
| `pg_restore` dans une instance distincte (`gsp-rec3`) | exit 0 |
| Empreinte source / restaurée | identique |
| RLS sous `rec_app` | sans contexte : 0 facture ; contexte ULS : 3 323 factures propres, 0 facture et 0 paiement du témoin |
| Alembic | `20261207_0001 (head)` |
| Santé applicative | `healthy`, `release_sha` `11b5a1d4`, `rls: active` |
| Contrôles métier par l'API | PASS |
| Grand livre après écriture | 0 écart |
| **RTO mesuré** | **89,5 s** (incident déclaré → service restauré et validé) |

Le RPO de production reste celui de la planification (dump à minuit, copie chiffrée B2
à 3 h), soit jusqu'à environ 24 h.

## 7. Charge métier

Mêmes six parcours et mêmes paliers que le 7 décembre. Mesures de 60 s par parcours et par
palier. Chaque utilisateur virtuel attend 0,2 à 0,6 s entre deux itérations (6,5 à 7,5 s
pour la facturation et les admissions).

### Campagnes écartées

- **`campaign-20261212T073241Z`** : l'hôte partagé était saturé par d'autres projets
  (charge 12 à 28 pour 6 cœurs). Le p95 atteignait 1,6 s dès 10 utilisateurs, avec un débit
  2,7 fois plus faible que le 7 décembre. Résultats non retenus, mais conservés.
- **`campaign-20261212T092251Z`** (hôte calme, REC dans sa configuration du 7 décembre) :
  - aucune régression par rapport à `97606892` ;
  - débit plafonné à 35–40 requêtes/s ;
  - p95 non atteint à 25 et 50 utilisateurs (25 utilisateurs : 917 ms à 1,47 s ; exports 3,03 s) ;
  - admissions à 50 % d'erreurs, toutes des 429 `QUOTA_EXCEEDED` : le témoin comptait
    1 024 élèves pour une limite de 1 000.

  Cette campagne a révélé que **la REC n'était pas représentative de la production** :

  | | Production | REC jusqu'alors |
  |---|---|---|
  | Workers gunicorn | 4 | 2 |
  | CPU de l'API | sans plafond | 1,5 |
  | CPU PostgreSQL | sans plafond | 1,0 |
  | Mémoire PostgreSQL | 1 Go | 768 Mo |
  | `shared_buffers` | 256 Mo | 192 Mo |

### Campagne retenue : `campaign-20261212T182723Z` (REC alignée sur la production)

Corrections avant la campagne, toutes limitées à la REC :

- `compose.rec.yml` : `WORKERS=4`, API à 3 CPU et 1,5 Go, PostgreSQL à 2 CPU, 1 Go et
  `shared_buffers=256MB`. La REC reste plus bridée que la production, qui n'a pas de
  plafond CPU.
- Jeu de données fictif : quota `max_students` du témoin porté à 20 000 par
  `tenants.settings.quotas`, le mécanisme d'override prévu par `quota.py`. Le parcours
  admissions devient ainsi mesurable. La règle de quota elle-même reste couverte par les
  tests de #705.

La campagne a démarré à 18:27 UTC, lancée automatiquement après 4 relevés de charge
inférieure à 4 (2,67 au départ). La swap de l'hôte était presque pleine (4 001 / 4 095 Mo).

| Palier | Erreurs | p95, 5 parcours interactifs | p99, 5 parcours interactifs | Exports et tableaux de bord, p95 / p99 |
|---|---|---|---|---|
| 10 utilisateurs | 0 % | 136–242 ms | ≤ 308 ms | 667 ms / 910 ms |
| 25 utilisateurs | 0 % | 356–570 ms | ≤ 804 ms | **2,05 s** / **2,66 s** |
| 50 utilisateurs | 0 % | 950 ms – **1,27 s** | ≤ 1,65 s | **3,98 s** / **4,91 s** |

- **Débit doublé** : 70 requêtes/s, contre 35–40 auparavant.
- **Admissions à 0 % d'erreur** à tous les paliers ; le témoin compte désormais 1 749 élèves.
- À 50 utilisateurs, trois parcours interactifs respectent p95 ≤ 1 s (admissions 960 ms,
  dossiers 976 ms, facturation 950 ms). Deux le dépassent : notes et absences (1,07 s),
  accès parents (1,27 s).
- **Exports et tableaux de bord : seul parcours hors objectif à 25 utilisateurs.**
  L'étape la plus lente est l'export CSV des paiements :

  | Étape | p50 à 25 utilisateurs | p95 à 25 utilisateurs |
  |---|---|---|
  | Export CSV des paiements | 1,36 s | 2,52 s |
  | Vue d'ensemble financière | 561 ms | 1,39 s |
  | Indicateurs du tableau de bord | 548 ms | 1,35 s |

  - À vide, l'export de 4 693 paiements (415 Ko) prend 318 à 716 ms. La requête SQL ne
    prend que 18,6 ms (`EXPLAIN ANALYZE`) ; le reste du temps est passé en Python.
  - Sous charge, ces exports occupent le CPU et ralentissent aussi les deux autres étapes,
    qui ne prennent que 40 à 100 ms à vide.
- **Défaut relevé** : le fichier exporté commence par deux BOM UTF-8
  (`EF BB BF EF BB BF`). Le code ajoute `"\ufeff"`, puis encode en `utf-8-sig`.
- Après la campagne : 0 écart facture/paiements, 0 paiement rattaché à un autre
  établissement, contrôles métier OK (19/19).
- Production surveillée pendant la campagne : **265/265 réponses 200**, latence maximale 141 ms.

**Objectifs** (p95 ≤ 1 s, p99 ≤ 2,5 s, erreurs ≤ 1 %) :

| Palier | Statut |
|---|---|
| 10 utilisateurs | **atteints** sur les six parcours |
| 25 utilisateurs | atteints sur cinq parcours ; **exports hors objectif** (p95 2,05 s, p99 2,66 s) |
| 50 utilisateurs | erreurs atteint ; p95 dépassé sur deux parcours interactifs (jusqu'à 1,27 s) et sur les exports |

La performance reste **FAIL** au sens du programme (10, 25 et 50 utilisateurs). Les
écarts sont désormais localisés : l'export CSV des paiements, puis la saturation CPU à
50 utilisateurs.

## 8. Observabilité

- `surveillance.py` tourne en cron toutes les 5 minutes et contrôle l'API, le disque, la
  copie hors site et le dump.
- Une alerte réelle a été levée puis close pendant la vague : le disque est monté de
  63 % à 83 % à cause des images de test. Il est revenu à 79 % après nettoyage.
- Le dump nocturne et la copie chiffrée B2 de 3 h sont OK jusqu'au 12 décembre.

## 9. Risques résiduels

| Priorité | Risque | État |
|---|---|---|
| P0 | Issues #675, #676, #719 ouvertes | décision humaine requise |
| P1 | Export CSV des paiements coûteux en CPU (p95 des exports à 2,05 s pour 25 utilisateurs) | ouvert, correctif à planifier |
| P1 | p95 jusqu'à 1,27 s pour 50 utilisateurs (saturation CPU, environ 70 requêtes/s) | ouvert |
| P3 | Double BOM UTF-8 dans l'export CSV des paiements | ouvert |
| P2 | Images de retour arrière absentes en production | à recréer avant tout déploiement |
| P2 | Hôte partagé : charge des autres projets jusqu'à 28 et swap pleine | rend les mesures dépendantes de l'horaire |
| — | Mobile Money non testé en sandbox opérateur | ouvert |
| — | RPO de production jusqu'à environ 24 h | ouvert |

## 10. Décisions

| Environnement | Décision |
|---|---|
| CI `main` (`11b5a1d4` / `882f3f2d`) | GO_CI |
| REC | GO qualification fonctionnelle, isolation, restauration et retour arrière ; GO performance à 10 utilisateurs ; à 25 utilisateurs, GO sauf exports ; **NO-GO à 50 utilisateurs** |
| Portail opérationnel P0/P1 | **NO_GO** : performance FAIL, sécurité en attente, aucune relecture indépendante |
| Production `e0e134b9` | inchangée ; GO démonstration jusqu'à 10 utilisateurs simultanés ; 25 utilisateurs possibles si l'on évite les exports massifs pendant la démonstration (décision du mainteneur) |
| Déploiement de `11b5a1d4` en production | non demandé ; nécessite l'accord du mainteneur et la recréation des images de retour arrière |
| Paiements Mobile Money réels | NO-GO |
| Déploiement national | NO-GO |

Les preuves expirent après 72 h (portail). Avant le gel du 24 décembre, il faudra relancer
la vague sur le candidat final.
