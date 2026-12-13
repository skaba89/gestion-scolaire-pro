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
| Performance | 10 utilisateurs : atteint ; 25 et 50 utilisateurs : p95 non atteint | **FAIL** |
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
arrière. _Correction du 13 décembre : contrairement à ce qui était écrit ici,
`deploy/vps/deploy.sh` ne le fait pas ; voir #737._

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

Mêmes six parcours et mêmes paliers que le 7 décembre. Mesures de 60 s par parcours et
par palier, en boucle fermée sans temps de réflexion.

### Campagne écartée : `campaign-20261212T073241Z`

Hôte partagé saturé par d'autres projets (charge 12 à 28 pour 6 cœurs) : p95 de 1,6 s
dès 10 utilisateurs, soit 2,7 fois moins de débit que le 7 décembre. **Résultats non
retenus**, mais conservés.

### Campagne retenue : `campaign-20261212T092251Z`

Lancée automatiquement après 4 relevés consécutifs de charge inférieure à 4 (charge 2,98
au départ). La swap de l'hôte était presque pleine (4 077 / 4 095 Mo).

| Palier | Erreurs hors admissions | p95, 5 parcours hors exports | Exports et tableaux de bord, p95 / p99 |
|---|---|---|---|
| 10 utilisateurs | 0 % | 259–316 ms (p99 ≤ 553 ms) | 975 ms / 1,36 s |
| 25 utilisateurs | 0 % | 917 ms – 1,47 s (p99 ≤ 3,16 s) | 3,03 s / 3,92 s |
| 50 utilisateurs | 0 % | 1,75 – 2,33 s (p99 ≤ 3,07 s) | 6,83 s / 8,61 s |

- **Admissions : 50 % d'erreurs à chaque palier.** Ce sont toutes des 429
  `QUOTA_EXCEEDED`, comme le 7 décembre : l'établissement témoin compte 1 024 élèves pour
  une limite de 1 000. C'est une règle produit (#705) appliquée à un jeu de données hors
  quota, pas une défaillance. Ce parcours n'est pas mesurable tant que le jeu de données
  n'est pas corrigé.
- **Pas de régression par rapport à `97606892`** (campagne du 7 décembre, 20 h 38). Les
  écarts sont de quelques pour cent sur les parcours synchrones, et le débit plafonne
  toujours à environ 35–40 requêtes/s, limite CPU de la REC bridée (API 1,5 CPU). Un A/B
  contre `e0e134b9` n'est donc pas nécessaire.
- **Exports et tableaux de bord** : encore plus lents (p95 à 10 utilisateurs : 823 → 975 ms).
  Le volume a augmenté (4 000 factures et 3 976 paiements, contre 2 870 factures le 7 au
  soir). Cela confirme la dépendance au volume de données ; la cause exacte n'est pas
  isolée.
- Après la campagne : 0 écart facture/paiements, 0 paiement rattaché à une facture d'un
  autre établissement, contrôles métier OK (19 contrôles).
- Production surveillée pendant la campagne : **267/267 réponses 200**, latence maximale 135 ms.

**Objectifs** (p95 ≤ 1 s, p99 ≤ 2,5 s, erreurs ≤ 1 %), hors admissions :

| Palier | Statut |
|---|---|
| 10 utilisateurs | atteints (exports à 975 ms : marge de 25 ms) |
| 25 utilisateurs | erreurs atteint ; p95 non atteint sur 3 parcours sur 5 et sur les exports |
| 50 utilisateurs | erreurs atteint ; p95 et p99 non atteints |

Le programme exige des mesures à 10, 25 et 50 utilisateurs. La performance est donc
**FAIL** pour cette vague.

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
| P1 | p95 au-dessus de 1 s à 25 et 50 utilisateurs (REC à 1,5 CPU, hôte partagé) | ouvert |
| P2 | Exports et tableaux de bord sensibles au volume (p95 6,8 s à 50 utilisateurs) | ouvert, cause non isolée |
| P2 | Images de retour arrière absentes en production | à recréer avant tout déploiement |
| P2 | Parcours admissions non mesurable (témoin au-dessus du quota) | jeu de données à corriger |
| P2 | Hôte partagé : charge des autres projets jusqu'à 28 et swap pleine | rend les mesures dépendantes de l'horaire |
| — | Mobile Money non testé en sandbox opérateur | ouvert |
| — | RPO de production jusqu'à environ 24 h | ouvert |

## 10. Décisions

| Environnement | Décision |
|---|---|
| CI `main` (`11b5a1d4` / `882f3f2d`) | GO_CI |
| REC | GO qualification fonctionnelle, isolation, restauration et retour arrière ; **NO-GO performance au-delà de 10 utilisateurs** |
| Portail opérationnel P0/P1 | **NO_GO** : performance FAIL, sécurité en attente, aucune relecture indépendante |
| Production `e0e134b9` | inchangée ; GO démonstration jusqu'à 10 utilisateurs simultanés (inchangé depuis le 7 décembre) |
| Déploiement de `11b5a1d4` en production | non demandé ; nécessite l'accord du mainteneur et la recréation des images de retour arrière |
| Paiements Mobile Money réels | NO-GO |
| Déploiement national | NO-GO |

Les preuves expirent après 72 h (portail). Avant le gel du 24 décembre, il faudra relancer
la vague sur le candidat final.
