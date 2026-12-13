# Vague du 13 décembre 2026 — performance sur données réalistes

Rapport daté. Exécutions réelles sur la REC isolée du VPS (données fictives, opérateurs de
paiement simulés). Fichiers bruts non versionnés : `~/gsp-rec/evidence/wave-20261213/`.

**Référence** : `11b5a1d4` (code identique à `main` `71f83f49` au début de la vague).
**Production** : `e0e134b9`, non modifiée, `healthy`, RLS active.

## 1. Synthèse

| Contrôle | Commit | Attendu | Observé | Statut |
|---|---|---|---|---|
| CI de `main` | `71f83f49` | 6/6 jobs | 6/6, run [48977552938](https://github.com/skaba89/gestion-scolaire-pro/actions/runs/48977552938) | PASS |
| Paiements et isolation, PostgreSQL 16 jetable | `71f83f49` | 0 échec | 514 réussis, 0 ignoré, 175 s | PASS (opérateurs simulés) |
| E2E d'isolation × 10, passage 1 | `845e99c2` (API) | 70/70 | **69/70** : connexion coupée, pas de fuite (section 4) | **FAIL** |
| E2E d'isolation × 10, passage 2 | `11b5a1d4` | 70/70 | 70/70 | PASS |
| Charge, 10 utilisateurs | `11b5a1d4` | p95 ≤ 1 000 ms | 7 parcours sur 7 conformes | PASS |
| Charge, 25 utilisateurs | `11b5a1d4` | p95 ≤ 1 000 ms | 2 parcours non conformes | **FAIL** |
| Charge, 50 utilisateurs | `11b5a1d4` | p95 ≤ 1 000 ms | 6 parcours non conformes sur 7 | **FAIL** |
| Erreurs en charge | `11b5a1d4` et correctifs | ≤ 1 % | 0 % ; refus de quota attendus comptés à part | PASS |
| Grand livre après charge | idem | 0 écart | 0 écart, 0 paiement lié à une facture d'un autre établissement | PASS |
| Restauration, retour arrière | `11b5a1d4` | — | non rejoués ; preuves du 12 décembre, valables jusqu'au 15 | REPORTÉ |
| Sandbox Wave / Orange Money | — | recette opérateur | non exécutée | **BLOCKED** (accès et accord requis) |

Responsable de revue : _à renseigner_. Aucune relecture indépendante n'a eu lieu. Verdict du
portail P0/P1 : **NO_GO**.

## 2. Pourquoi les mesures précédentes étaient trop favorables

La REC ne contenait **aucune note et aucune présence**. Les campagnes des 7 et 12 décembre
mesuraient donc des listes vides. La REC contient maintenant 20 120 notes et 60 360 présences
fictives pour 1 006 élèves (graine versionnée, #740).

## 3. Charge

40 s par parcours, boucle fermée, API à 3 CPU et 4 workers, PostgreSQL à 2 CPU. Autres services
de l'hôte : 17 à 34 % du CPU pendant les deux campagnes complètes. p95 en ms.
« Correctifs » = #738 et l'index de #739.

| Parcours | 10 : réf. → correctifs | 25 : réf. → correctifs | 50 : réf. → correctifs |
|---|---|---|---|
| Admissions | 783 → 407 | 587 → 649 | **1 231 → 1 214** |
| Dossiers élèves | 167 → 151 | 532 → 431 | **1 032 → 1 376** |
| Notes et présences | 403 → 328 | **1 414 → 1 157** | **3 142 → 2 840** |
| Portail parent | 198 → 178 | 548 → 571 | **1 430 → 1 360** |
| Facturation manuelle | 225 → 276 | 612 → 509 | **1 182 → 1 011** |
| Exports et tableaux de bord | 741 → 504 | **2 519 → 1 586** | **4 861 → 3 692** |
| Admissions hors quota (429 attendus) | 116 → 81 | 231 → 238 | 432 → 538 |

En gras : au moins une des deux valeurs dépasse 1 000 ms.

**Dispersion.** Cinq passages de la version corrigée : exports à 25 utilisateurs entre 1 435 et
1 586 ms ; notes et présences à 25 entre 1 074 et 1 201 ms ; dossiers élèves à 50 entre 986 et
1 495 ms. La référence n'a qu'un passage complet. Le gain sur les exports est net ; celui des
dossiers élèves, du portail parent et des admissions n'est pas démontré.

### Causes

| Cause | Mesure | Suite |
|---|---|---|
| Collectes Python sur 344 000 objets permanents | 183 à 244 ms par collecte complète | #738 |
| Export CSV | 45 % du CPU du parcours exports | #738 |
| Tri de toutes les notes | 30 ms → 0,19 ms avec index | #739 |
| Contexte RLS réévalué à chaque ligne | statistiques de présence : 96 ms → 14 ms en transaction annulée | plan soumis à approbation : `P1-RLS-PREDICATE-PERFORMANCE-APPROVAL-PLAN.md` |
| Routage et intergiciels | environ 15 % et 23 % du CPU du parcours exports | à étudier (touche les middlewares) |

## 4. E2E d'isolation : l'échec du passage 1

Le test « l'admin témoin ne peut modifier ni supprimer un étudiant d'un autre établissement » a
échoué à sa cinquième répétition sur `socket hang up`. Ce n'est **pas** un défaut d'isolation :

- les trois écritures précédentes du même test ont reçu 404 ;
- l'API a coupé la connexion à 09:22:39, seconde où un worker gunicorn se recyclait
  (`--max-requests 1000`) ; le relais de la REC consigne `Connection reset by peer` ;
- aucun étudiant n'a été modifié en base.

C'est l'écart déjà décrit le 7 décembre. Reproduction : à travers nginx, 12 réponses 502 pour
32 000 requêtes et 9 recyclages ; en accès direct, 407 coupures pour 32 000 requêtes et 32 recyclages.
En production, aucune réponse 502 dans les journaux conservés sur 7 jours, pour 23 recyclages.

Hypothèse testée puis **écartée** : espacer les recyclages n'améliore pas les p95, car ils sont
rares quand le trafic passe par nginx. Aucun changement proposé.

## 5. Corrections apportées au rapport du 12 décembre

- Il indique que `deploy/vps/deploy.sh` étiquette les images de retour arrière. **C'est
  inexact** : le script ne le fait pas. #737 l'ajoute.
- `/api/v1/...` sans préfixe répond 401 en production sur une route publique. #736 corrige le routage ; la production le recevra au prochain déploiement.

## 6. PR de la vague

État au 13 décembre, 12 h UTC : #736 (`882211d5`), #737 (`2d3f768b`) et #738 (`ec976202`) fusionnées
par le mainteneur, CI de `main` réussie après chacune, **aucune déployée**. #739 et #740 ouvertes,
prêtes pour relecture.

| PR | Objet | Fichiers de production | Migration |
|---|---|---|---|
| #736 | routage nginx de `/api/v1` | `docker/nginx.conf` | non |
| #737 | conservation des images de retour arrière | `deploy/vps/` | non |
| #738 | tas de démarrage, export CSV | `main.py`, `payments.py`, `csv_safety.py` | non |
| #739 | index des notes récentes | `models/grade.py` | `20261213_0001`, additive |
| #740 | outil et données de charge | aucun | non |

Aucun fichier commun entre ces PR. Ordre conseillé pour la suite : #740, puis #739 (migration).

## 7. Décisions

| Environnement | Décision |
|---|---|
| REC | GO fonctionnel, isolation et intégrité financière ; **NO-GO performance au-delà de 10 utilisateurs** |
| Production | inchangée ; tout déploiement attend l'accord du mainteneur |
| Paiements Mobile Money réels | **NO-GO** |
| Déploiement national | **NO-GO** |
