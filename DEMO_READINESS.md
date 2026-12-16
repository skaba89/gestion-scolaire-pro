# F12 — Qualification réelle du jeu de données et des scénarios de démonstration

**Date de la vérification :** 2026-12-15 (session Claude Code cloud, environnement jetable isolé).
**Commit de référence :** `a2552bd9` (`origin/main`, avant ce travail).
**Méthode :** PostgreSQL 16 local jetable + Redis local, migrations Alembic appliquées
jusqu'à la tête (`20261214_0004`), script de seed exécuté réellement, API démarrée sous
un rôle restreint `NOBYPASSRLS` dédié, scénarios rejoués par de vrais appels HTTP contre
cette API. Aucune capture d'écran : cet environnement cloud n'a pas de navigateur
piloté pour la démonstration ; cette répétition reste donc à faire en vrai avant le
26 décembre (voir plus bas).

## 1. Jeu de données — comptages réels vérifiés

Exécution réelle de `backend/scripts/seed_demo_presentation.py` (rôle propriétaire,
`DEMO_SEED_ALLOW=1`), puis **contre-vérification indépendante par requêtes SQL directes**
(pas seulement le résumé imprimé par le script) :

| Établissement | Classes attendues | Élèves attendus | Classes réelles | Élèves réels |
|---|---:|---:|---:|---:|
| Groupe scolaire Les Flamboyants | 13 | 170 | 13 | 170 |
| École primaire Les Manguiers | 6 | 72 | 6 | 72 |
| Collège Le Fouta | 4 | 56 | 4 | 56 |
| Lycée Le Milo | 3 | 42 | 3 | 42 |
| Université Les Palmiers | 5 | 80 | 5 | 80 |
| Centre de formation Le Niger | 3 | 36 | 3 | 36 |
| **Total** | **34** | **456** | **34** | **456** |

**Aucun écart.** Les chiffres annoncés dans `docs/readiness/final99/DEMO_SCENARIOS.md`
(6 établissements, 34 classes, 456 élèves) sont exacts et reproductibles. Le script a
aussi produit 6 080 notes, 9 120 présences, 1 824 factures, 1 278 paiements, et les
comptes de connexion (fichier de identifiants chiffré non versionné,
`DEMO_CREDENTIALS_FILE`, droits 600, mots de passe tirés à chaque chargement).

Sur les **18 scénarios demandés**, ce document référence un chiffre implicite distinct
(18) qui n'a pas été recompté séparément ici : il correspond à la liste de
`DEMO_SCENARIOS.md` §« Les 18 scénarios demandés », qui reste la référence à jour.

## 2. Scénarios rejoués réellement (appels HTTP contre l'API démarrée)

Rôle restreint vérifié au démarrage : `/health/ready` renvoie `"rls":"active"`,
`"schema":"up_to_date"` ; le rôle de connexion applicatif (`gsp_f12_app`) a été créé
`NOSUPERUSER NOBYPASSRLS` (distinct du rôle propriétaire utilisé uniquement pour le
seed), conformément à l'avertissement que l'application émet elle-même si elle
détecte un rôle qui contourne la RLS.

| # scénario (doc) | Rôle | Appel réel | Résultat |
|---|---|---|---|
| 15 — Tableaux de bord | Direction | `GET /analytics/dashboard-kpis/` | 200 — KPI cohérents (170 élèves, 21 enseignants, 13 classes, taux de recouvrement 62,6 %) |
| 1 — Admissions (lecture) | Secrétariat | `GET /admissions/` | 200 — candidatures fictives visibles |
| 7 — Appel | Enseignant | `POST /attendance/` (absence réelle sur un élève de CP1 A) | 201 — créé, visible ensuite |
| 10, 11 — Facture, encaissement | Comptabilité | `GET /payments/invoices/` puis `POST /payments/register/` (facture impayée soldée) | 200 puis 201 — facture passée à `PAID` |
| 12 — Reçu | Comptabilité | `GET /payments/{id}/receipt/` | 200 — reçu HTML horodaté, nom de l'établissement correct, référence `DEMO-F12-TEST` |
| 13 — Portail parent | Parent | `GET /parents/dashboard/` | 200 — **exactement deux enfants** retournés, conforme au mode d'emploi |
| 16 — Isolation multi-établissement | Admin (groupe scolaire) → id réel d'un élève du Collège Le Fouta | `GET /students/{id_autre_tenant}` | **404** (pas de fuite, pas de 500) |
| 16/20-23 — Vue plateforme | Compte plateforme | `GET /tenants/` | 200 — les 6 établissements visibles, changement d'établissement possible |

**Aucune erreur 5xx** observée sur l'ensemble de la session (journal serveur grep'é
pour les statuts HTTP et les traces ; néant). Une limite de débit sur `/auth/login/`
(5 tentatives/minute par IP) a été rencontrée pendant les tests eux-mêmes — c'est un
comportement de sécurité réel et correct, pas un défaut, mais **à anticiper pendant la
répétition générale** : ouvrir les sessions des différents rôles en les espaçant plutôt
qu'en rafale.

## 3. Écarts trouvés avec le script/la documentation existante

- Aucun écart fonctionnel ou de comptage. Le script et la documentation
  (`DEMO_SCENARIOS.md`) sont exacts.
- Point opérationnel à noter (pas un défaut applicatif) : la connexion utilise le
  schéma OAuth2 `username`/`password` en formulaire (`/api/v1/auth/login/`, avec la
  barre oblique finale), pas un JSON `{email, password}` — à connaître pour quiconque
  rejoue les scénarios par script plutôt qu'à l'écran.
- Aucun défaut bloquant (pas de 500, pas d'incohérence de données) trouvé sur
  l'échantillon testé : **aucune correction de code n'a été nécessaire** pour ce
  chantier.

## 4. Ce qui reste à faire avant le 26 décembre

1. **Répétition réelle à l'écran**, chronomètre en main, sur la version candidate,
   pour les versions 10 et 30 minutes — non faite ici : cette session n'a ni
   navigateur piloté ni environnement visuel pour capturer de vraies captures d'écran.
   Seuls des appels API ont été vérifiés.
2. Scénarios du mode d'emploi encore marqués « à répéter » dans
   `DEMO_SCENARIOS.md` (création d'établissement, affectation enseignant,
   communication ciblée, changement d'établissement à l'écran) : non rejoués ici,
   car ils supposent une interface, pas seulement l'API.
3. Scénario 17 (IA) : toujours à ne pas montrer avant le rapport de validation,
   inchangé.
4. Scénario 18 (hors connexion) : couvert par le parcours E2E existant (E2E 11),
   non rejoué ici faute de client offline dans cet environnement.
5. Prendre les captures réelles pendant la répétition à l'écran — aucune ici n'a
   été fabriquée ni inventée.

## 5. Preuves

- Comptages SQL indépendants : requêtes directes `psql` sur la base jetable
  (`SELECT count(*) FROM tenants|classes|students`), reproduites ci-dessus.
- Résumé du script de seed : « Démonstration prête : 6 tenants, 34 classes,
  456 students, 6080 grades, 9120 attendance, 1824 invoices, 1278 payments. »
- Appels HTTP réels listés en §2, exécutés contre `http://127.0.0.1:8012` (uvicorn,
  rôle DB `gsp_f12_app`, `NOSUPERUSER NOBYPASSRLS`), journal serveur disponible le
  temps de la session.
- Environnement jetable détruit après vérification (base, rôles, venv locaux à ce
  worktree ; aucune donnée ni identifiant publiés).
