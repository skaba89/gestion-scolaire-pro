# 03 — Plan des 15 chantiers de la phase 6

- **Date** : 2026-12-18, vers 17 h UTC. **SHA** : `main` `48a226a0`.
- Règles du dépôt applicables (`CLAUDE.md`, `AGENTS.md`) : tout changement **important** (auth/MFA, RBAC, RLS/tenant, migration, finance/paiements, middleware, contrat d'API, CI/infra/Docker, dépendances, suppression, plus de 3 fichiers de production) exige un **plan écrit puis un « OK » explicite** du propriétaire avant implémentation. `git push`, déploiements et commandes cloud demandent confirmation.
- Exécution : **un seul agent, séquentiellement** (mémoire du poste limitée ; pas de sous-agents), worktrees et branches `final99/phase6/p6xx-…` distincts, une PR par lot.

## Tableau de suivi

| ID | Priorité | Vague | Ce qui peut avancer **sans décision** | Ce qui attend une décision ou un accès | Statut |
|---|---|---|---|---|---|
| P601 CI/CD | P0 | A | audit du code fait (06) | plan porte de qualité + SHA + SBOM (changement CI) ; mesures sur le VPS | **audit fait, plan à valider** |
| P602 Sécurité | P0 | A | relecture des 22 journaux avec e-mail ; inventaire des dépendances non figées | 3 défauts P1 (auth/RBAC : plan) ; rafraîchissement du lockfile `semver` (dépendances) ; rapport privé | à lancer |
| P603 Gouvernance | P0 | B | tests 1–12 rédigés en xfail documentés **sans** retirer le xfail existant | décisions D1–D11 (option B), règles de conservation | **bloqué** (décisions) |
| P604 Textes publics | P0 | A | correction de `STATUT_ACTUEL.md` (Mobile Money et SMS non en production) | « Hébergé en France » (localisation réelle ?) ; retrait de l'interrupteur et des mentions Stripe ; mentions légales (informations DSIG) | partiellement faisable |
| P605 Release candidate | P0 | C | liste des contrôles RC à rejouer | accès VPS lecture seule ; accord recette ; fenêtre de production | **gris** |
| P606 Performance | P0 | A | analyse statique des N+1, COUNT, exports synchrones ; plan exports asynchrones | campagne de charge (environnement isolé, accord, budget CPU/RAM) | analyse statique livrée (`11_PERFORMANCE_SCALABILITE.md`, 2026-12-18) ; implémentation en attente d'OK |
| P607 IA Gateway | P1 | A | audit du connecteur existant (#711) ; jeu d'évaluation synthétique (100 scénarios) sans appel modèle | accès au Gateway ; exécution des évaluations ; DPIA ; aucune donnée réelle | audit (`12_DSIG_AI_GATEWAY.md`) et jeu v1 (`13_QUALIFICATION_IA_RAG.md`) livrés le 2026-12-19 ; exécution en attente d'accord |
| P608 Mobile | P1 | A | protocole de test pour le propriétaire | essais sur appareils physiques (propriétaire) | protocole livré (`14_MOBILE_OFFLINE_FIRST.md`, 2026-12-19) ; résultats d'appareils attendus |
| P609 Data/BI | P1 | A | référentiel KPI proposé (définitions candidates) | choix des définitions abandon/impayés/recouvré | définitions candidates livrées (`15_DATA_ENGINEERING_BI.md`, 2026-12-18) ; décisions D-KPI-1 à 6 attendues |
| P610 Sauvegardes | P1 | A | relecture des scripts MinIO/B2 | exercice sur serveur isolé (dépense possible) ; alerte sur panne simulée | à lancer |
| P611 Mobile Money | P1 | B | revue du code fournisseurs, scénarios simulés | sandbox (identifiants), contrats, transactions réelles | **bloqué** (contrats) |
| P612 WhatsApp/SMS | P1 | B | scénarios P0 simulés | sandbox, opt-in, envois réels | **bloqué** (accord) |
| P613 SYSCOHADA/RH/paie | P2 | B | comparaison des options A/B/C (B = Kora Finance) | règles comptables et sociales (professionnels) | étude |
| P614 Modules scolaires | P2 | B | inventaire et parcours E2E primaire/lycée | périmètre (cantine, transport, internat…) | étude |
| P615 Commercial | P1 | A | benchmark daté (sources publiques) | prix, offres, contact d'établissements | benchmark livré (`21_BENCHMARK_CONCURRENTIEL.md`, 2026-12-19) ; positionnement et prix = décision propriétaire |

## Graphe des dépendances (résumé ; détail en 04 à venir)

- P601 (porte de qualité) **avant** P605 (release candidate).
- P602 (P1 corrigés) et P604 (mentions légales) **avant** tout GO pilote.
- P609 (définitions KPI) **avant** P607-B/C (l'assistant lit les mêmes indicateurs).
- P603 (décisions D1–D11) **avant** son implémentation et avant le GO pilote.
- P611/P612 : contrats et sandbox **avant** toute qualification réelle.
- Fichiers partagés à ne pas modifier en parallèle : `.github/workflows/*`, `deploy/vps/*`, `backend/alembic/versions/*` (une seule head), `backend/app/core/security.py`, `src/lib/permissions.ts`.

## Ordre d'exécution proposé (séquentiel)

1. Livrables d'audit (cette PR, documentation seule).
2. P604 « sûr » : `STATUT_ACTUEL.md` corrigé (documentation).
3. P601 : plan porte de qualité / SHA / SBOM → **ton OK** → PR.
4. P606 : analyse statique et plan des exports asynchrones.
5. P609 : référentiel KPI candidat → tes choix.
6. P607 : audit du connecteur et jeu d'évaluation synthétique.
7. P602 : plans des 3 P1 → **ton OK** → PR une par une.

## Décisions et accès demandés (regroupés)

1. **Accès VPS en lecture seule** (utilisateur, hôte, méthode) pour comparer REC/DEMO/PROD et mesurer.
2. **Visibilité des images GHCR** : publiques voulues ? (le déploiement actuel en dépend).
3. **P601** : OK pour le plan « publier seulement après CI verte + vérifier le SHA démarré + SBOM/provenance » ?
4. **Hébergement** : localisation exacte du VPS OVH (ville/pays) et chiffrement réellement configuré, pour corriger « Hébergé en France » et la FAQ.
5. **Stripe** : OK pour retirer l'interrupteur des réglages et les mentions « Paiement Stripe » de la documentation intégrée ?
6. **Mentions légales** : raison sociale, siège, RCCM, NIF, responsable de publication, contact, hébergeur.
7. **RGPD** : décisions D1–D11 de l'annexe A1 de la phase 5 (option B).
8. **Sécurité P1** : inscription publique STUDENT/PARENT sans validation voulue ? Qui attribue les rôles institutionnels ?
9. **KPI** : définition de l'abandon, des impayés, source du « recouvré ».
10. **Charge** : environnement isolé, créneau et budget CPU/RAM pour 10/25/50/100 utilisateurs.
11. **Dépendances** : OK pour rafraîchir le lockfile (`semver`) et figer les dépendances Python ?
12. **Production** : mise à jour de la démo et de la production sur `main` (fenêtre, sauvegarde préalable).
13. **Mobile** : résultat du test Android du 18-12, s'il a eu lieu.

### Décisions reçues le 18-12 (fin d'après-midi)

- Publication de ces livrables : **accordée**.
- Point 2 : images GHCR **publiques voulues**.
- Point 3 (P601) : **OK** pour publier seulement après la CI verte, vérifier le SHA démarré, épingler les actions, SBOM et provenance.
- Point 4 : **retirer « Hébergé en France »** en attendant la localisation confirmée ; corriger `STATUT_ACTUEL.md` (Mobile Money et SMS).
- Point 5 : **retirer** l'interrupteur et les mentions Stripe.
