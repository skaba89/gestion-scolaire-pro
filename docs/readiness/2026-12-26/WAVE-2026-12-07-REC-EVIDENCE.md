# Vague du 7 décembre 2026 — preuves réelles (CI, REC isolée, production)

Rapport daté. Chaque résultat ci-dessous provient d'une exécution réelle ; les limites
sont indiquées. Les fichiers de preuve bruts sont conservés sur le VPS dans
`~/gsp-rec/evidence/` (non versionnés : journaux, dumps et captures de données fictives).

## 1. Production

| Élément | Constat |
|---|---|
| Avant | `bde342e2` (en retard de 40 commits sur `main`, dont #649 et #650) |
| Déploiement | `2de4de8a` le 2026-12-07 vers 07:20 UTC, accord du mainteneur, `deploy/vps/deploy.sh` |
| Sauvegarde avant déploiement | `pg_dump` 144 tables + images `*:rollback-bde342e2` |
| Vérifié après | `/api/health/ready` healthy `2de4de8a`, schéma `20261130_0002`, 7 conteneurs sains, correctif WhatsApp #649 présent dans les images |
| Non déployé à ce jour | #698 (Mobile Money, migration `20261207_0001`), #699, #700 (fusionnées sur `main` = `2c4af5b6`) |

## 2. REC isolée

- Projet Compose `gsp-rec` sur le VPS partagé, autorisé par le mainteneur le 2026-12-07.
- Réseau interne Docker sans accès Internet. Test sentinelle depuis l'API et le worker
  vers CinetPay, PayTech, Meta (WhatsApp), Resend, Groq et `1.1.1.1` : **6/6 bloqués**
  (DNS et IP directe).
- Seule entrée : `127.0.0.1:18080` (aucune route du proxy public). Ressources bridées
  (API 1,5 CPU et 1 Go, PostgreSQL 1 CPU et 768 Mo).
- Rôle runtime `rec_app` NOSUPERUSER NOBYPASSRLS ; secrets générés pour la REC.
- Données strictement fictives : `scripts/ci/seed_e2e.py`, structure Université
  La Source chargée par l'API, factures et encaissements créés par l'API dans deux
  établissements (« universite-la-source-demo », « temoin-e2e »).
- **Écart avec la production** : `ENFORCE_MFA=false` sur la REC (chargement des données
  par l'API) ; la MFA reste couverte par la CI.

## 3. Restauration complète (chantier E)

Exercice `restore-20261207T075055Z`, image `2de4de8a` :

| Étape | Résultat |
|---|---|
| `pg_dump -Fc` réel | 619 806 octets, 144 entrées TABLE DATA, SHA-256 `2557a9cd68742f5b…` |
| `pg_restore --exit-on-error` dans une **instance distincte** (`gsp-rec2`) | 0 erreur |
| Empreinte source / restaurée | **identique** : comptes exacts des 144 tables, MD5 des factures, paiements, élèves et utilisateurs, 135 tables en RLS FORCE, 135 politiques, 523 contraintes |
| Alembic | `20261130_0002 (head)` |
| RLS sous `rec_app` | sans contexte : 0 facture ; contexte ULS : 15 factures propres, 0 facture et 0 paiement de l'autre établissement |
| Redémarrage API, worker, Redis, MinIO, frontend | `healthy`, `rls: active` |
| Contrôles métier/sécurité par l'API après restauration | **20/20** (8 rôles, isolation, `X-Tenant-ID` falsifié, IDOR facture et encaissement, reçu, écriture + rejeu idempotent) |
| Grand livre après écriture | 0 écart facture/paiements |
| Écriture postérieure à la sauvegarde | absente de la restauration (RPO = écritures depuis le dernier dump) |
| **RTO mesuré** | **100,1 s** (incident → service restauré et validé ; inclut environ 60 s d'attente de la limite de connexion) |
| Parcours Playwright Chromium sur l'instance restaurée (build de production) | **67/69** (16,2 min). 2 échecs reproductibles, P2 : fenêtre d'accueil qui recouvre le menu (test 08), collecte du menu restreint (test 23, l'assertion de sécurité « aucune entrée hors périmètre » passe) |

RPO réel de la production : il dépend de la planification (dump local à minuit, copie
chiffrée B2 à 3 h), donc jusqu'à environ 24 h. Il n'est pas mesuré par cet exercice.

## 4. Notifications WhatsApp (chantier D)

Exercice `whatsapp-20261207T075728Z` : worker ARQ et Redis réels, configuration
WhatsApp factice, sorties bloquées.

| Scénario | Résultat en base |
|---|---|
| 5 échecs, deux relances concurrentes | 5 sources → 5 relances, 1 par source |
| Même `_job_id` ×3 | 1 mis en file, 2 dédupliqués |
| Worker arrêté, relances en file, redémarrage | aucune action pendant la panne ; après reprise, 4 sources → 4 relances, sans perte ni doublon |
| Nouvelles relances après épuisement | 0 nouvel événement |
| Invariant global (48 événements) | au plus 1 relance par événement, `retry_count` ≤ 3, 0 envoi réel |

Le cas « délai dépassé → UNCERTAIN » n'est pas reproduit sur la REC : un DNS bloqué
produit un échec certain. Il reste couvert par les tests PostgreSQL de #649.

## 5. Mobile Money (chantier C) — PR #698, fusionnée

Réservation PostgreSQL et paiement `PENDING` validés avant l'appel opérateur, une
initiation active par facture, `UNCERTAIN` sur issue inconnue. 25 tests sur PostgreSQL 16
réel (opérateur simulé) : 20 initiations simultanées → 1 appel opérateur, y compris sous
NOBYPASSRLS ; crash avant et pendant l'appel ; webhooks rejoués et concurrents ; isolation.
CI : 6/6 jobs. **Aucun opérateur réel activé** ; `PayTechGateway` garde `"env": "prod"`.

## 6. Charge métier (chantier F) — défaut P1 découvert et corrigé

Six parcours (admissions, dossiers élèves, notes et absences, accès parents, facturation
manuelle, exports et tableaux de bord). Chaque utilisateur virtuel a sa propre adresse
IP de test ; aucune dérogation aux limites de débit. Mesures de 60 s par parcours et par
palier.

| Image | 10 utilisateurs | 25 utilisateurs | 50 utilisateurs |
|---|---|---|---|
| `2de4de8a` (production) | 0 % d'erreur, p95 236–513 ms | **7–100 % d'erreurs**, p95 30 s | **100 % d'erreurs** |
| #699 seule (`d0e045c6`, sur `main`) | 0 %* | 0 %* | 0 %* sur les parcours synchrones ; **charge mixte async : 20 %** |
| #700 (pool d'authentification dédié, fusionnée) | **0 %**, p95 274–676 ms, p99 ≤ 913 ms | **0 %**, p95 945–1563 ms, p99 ≤ 2,1 s | **0 %**, p95 1,8–3,7 s, p99 ≤ 8,8 s ; mixte async 0 %, p95 1,69 s |

\* Hors parcours admissions, faussé lors de cette campagne par le quota de 1 000 élèves
(règle produit, réponse 429).

Cause (DB-POOL-DEADLOCK-01) : attente circulaire sur le pool SQLAlchemy entre `get_db`
et l'authentification, aggravée par des attentes de pool dans la boucle d'événements
(`get_current_user` async, `QuotaMiddleware`). Signature observée : 30 connexions
`idle in transaction`, CPU au repos. La production a le même dimensionnement par
processus.

Après chaque campagne : 0 écart facture/paiements, 0 paiement rattaché à une facture
d'un autre établissement, contrôles métier 19/19. Production surveillée pendant les
campagnes : 100 % de réponses 200, latence maximale 158 ms.

**Objectifs de préqualification** (p95 ≤ 1 s, p99 ≤ 2,5 s, erreurs ≤ 1 %) :

| Palier | Statut avec #700 |
|---|---|
| 10 utilisateurs | atteints |
| 25 utilisateurs | erreurs atteint ; p95 légèrement au-dessus sur 3 parcours |
| 50 utilisateurs | erreurs atteint ; p95 et p99 non atteints |

Le débit plafonne à environ 35–40 requêtes/s, limite CPU de la REC bridée.

## 7. CI

| SHA | Jobs |
|---|---|
| `2de4de8a` | 6/6 (run 47769521124) |
| `c47d35be` (#698) | 6/6 |
| `18bd7a98` (#699) | 6/6 |
| `2c4af5b6` (#700, `main` actuel) | 6/6 (run 47820822017) |

Suites locales sur PostgreSQL 16 avec base neuve (branche #700) : 4630 réussis,
1 ignoré. SQLite : 3211 réussis, 1420 ignorés.

## 8. Recalcul de maturité

| Domaine | 04/12 | 07/12 (`18bd7a98`, avant #700) | 07/12 (`main` = `2c4af5b6`, #700 fusionnée) | Justification |
|---|---:|---:|---:|---|
| Fonctionnalités et parcours | 16 | 17 | 17 | initiation Mobile Money fiable ; 67/69 E2E sur build de production restauré |
| Sécurité, RBAC, MFA, RLS | 15 | 16 | 16 | P0 WhatsApp et isolation du webhook **déployés** ; P0 Mobile Money corrigé sur `main` (non déployé) ; RLS vérifiée après restauration |
| Qualité et tests | 13 | 13 | 13 | +27 tests PostgreSQL réels ; 2 E2E fragiles sur build de production |
| Fiabilité et reprise | 7 | 10 | 11 | restauration complète réelle (RTO 100 s, empreinte identique) ; reprise worker WhatsApp ; interblocage résolu seulement avec #700 |
| Performance et observabilité | 4 | 5 | 6 | campagne réelle 10/25/50 ; `main` encore fragile en charge mixte ; p95 non atteint à 50 utilisateurs |
| UX/UI et accessibilité | 7 | 7 | 7 | inchangé (fenêtre d'accueil bloquante relevée) |
| Documentation et institutionnel | 6 | 7 | 7 | preuves datées et reproductibles (ce document) |
| **Total** | **68** | **75** | **77** | |

Le score de 77 s'applique au **code de `main` (`2c4af5b6`) qualifié sur REC** ; l'image REC testée (`0d8c253c`) a un arbre identique au code de #700. La **production**
(`2de4de8a`) n'en bénéficie pas encore : elle n'a ni #698 ni le correctif du pool, et
cède dès 25 utilisateurs simultanés.

## 8 bis. Compléments du 7 décembre au soir (#701 à #706)

### Production

| Élément | Constat |
|---|---|
| 15 h UTC | `b50bfb7b` déployé (#698 à #701) ; sauvegarde `pg_dump` 144 tables, images `*:rollback-2de4de8a` ; migration `20261207_0001` appliquée, `payment_initiations` en RLS ENABLE + FORCE, droits du rôle runtime vérifiés |
| 19 h UTC | `0d469dfd` déployé (#703 à #705) ; sauvegarde `pg_dump` 145 tables, images `*:rollback-b50bfb7b` ; `healthy` `0d469dfd`, Alembic `20261207_0001 (head)`, 7 conteneurs sains, journaux sans erreur hors l'avertissement passlib connu |
| 20 h 35 UTC | `97606892` déployé (#706) ; sauvegarde `pg_dump` 145 tables, images `*:rollback-0d469dfd` ; `healthy` `97606892`, Alembic `20261207_0001 (head)`, 7 conteneurs sains, socket sans jeton refusée (401), 90/90 réponses 200 après redémarrage, journaux sans erreur hors l'avertissement passlib connu |
| PayTech | `PAYTECH_ENV=test` dans l'API ; aucun établissement de production n'a de clé PayTech et aucune initiation n'est enregistrée : le changement de valeur par défaut est sans effet sur un encaissement réel |

### REC : requalification de `b50bfb7b` (campagne `campaign-20261207T151449Z`)

Mêmes six parcours, mêmes paliers, image de production `b50bfb7b`.

| Palier | Erreurs | p95 | Remarque |
|---|---|---|---|
| 10 utilisateurs | 0 % | 261–604 ms | objectifs atteints |
| 25 utilisateurs | 0 %, sauf **une** réponse 502 (accès parents) | 800 ms – 1,9 s | 502 : recyclage d'un worker gunicorn (`--max-requests`) pendant une requête |
| 50 utilisateurs | 0 %, sauf admissions 41 % | 2 – 4,3 s | les erreurs d'admission sont des 429 de quota (voir ci-dessous) |

Après la campagne : 0 écart facture/paiements, 0 paiement rattaché à un autre
établissement, contrôles métier OK ; production surveillée : 273/273 réponses 200,
latence maximale 116 ms.

### REC : requalification de `97606892` (campagne `campaign-20261207T203805Z`)

Image de production `97606892` (#705 et #706 inclus), mêmes parcours et paliers.

| Palier | Erreurs hors admissions | p95 (5 parcours hors exports) | Exports et tableaux de bord, p95 |
|---|---|---|---|
| 10 utilisateurs | 0 % | 303–360 ms | 823 ms |
| 25 utilisateurs | 0 % (plus de 502) | 943 ms – 1,18 s | 3,38 s |
| 50 utilisateurs | 0 % | 1,73 – 2,37 s | 5,55 s |

- **Admissions : 50 % d'erreurs à chaque palier, toutes des 429 `QUOTA_EXCEEDED`** sur la
  création d'élève. L'établissement témoin était déjà à 1 024 élèves pour une limite de 1 000 :
  le correctif #705 refuse désormais toute création. Le compte reste à **1 024** après la
  campagne (aucun dépassement supplémentaire) ; aucune réponse 5xx.
- **Exports et tableaux de bord plus lents que l'après-midi** (p95 à 25 utilisateurs :
  1,9 s → 3,4 s). Les trois étapes concernées agrègent les factures et encaissements de
  l'établissement, que chaque campagne enrichit (2 870 factures en fin de campagne). Cause
  probable : volume de données accru, **non confirmée** ; #705 et #706 ne touchent pas ces
  routes. À mesurer sur volume constant avant le 26 décembre.
- Après la campagne : 0 écart facture/paiements, 0 paiement rattaché à un autre
  établissement, contrôles métier OK ; production surveillée : 276/276 réponses 200.

### Défaut découvert : dépassement du quota d'élèves sous concurrence (corrigé, #705)

L'établissement témoin a atteint **1 024 élèves pour une limite de 1 000** : le middleware
comptait dans sa propre session avant l'insertion, et les créations simultanées passaient
toutes le contrôle. La création revérifie désormais le quota sous
`pg_advisory_xact_lock` par établissement, dans la transaction de l'insertion. Test sur
PostgreSQL 16 réel, rôle NOBYPASSRLS, vrai JWT : limite 5, 3 élèves existants, 12 créations
simultanées → **exactement 2 acceptées, 10 refusées (429 `QUOTA_EXCEEDED`), 5 en base** ;
quota non partagé entre établissements ; offre illimitée non plafonnée.

### Autres corrections

| PR | Correction | Preuve |
|---|---|---|
| #703 | E2E 08 et 23 : la visite guidée (fenêtre d'accueil après 1 s) interceptait les clics | Les deux passent sur la REC avec le correctif ; le témoin sans correctif échoue sur la fenêtre |
| #704 | `PAYTECH_ENV` (`test` par défaut, `prod` explicite, toute autre valeur refusée au démarrage) | tests dédiés ; CI 6/6 |
| #706 | WebSocket (`realtime.py`) : relecture du compte hors boucle d'événements, sur le pool d'authentification | test de régression qui échoue sur l'ancien code ; suite complète PostgreSQL 16 : 4 643 réussis, 1 ignoré ; CI 6/6 |

Suite complète sur PostgreSQL 16 (branche #705) : 4 633 réussis, 1 ignoré. CI 6/6 sur
#703, #704, #705 et `main` `0d469dfd`.

### Écart non corrigé : 502 au recyclage d'un worker gunicorn

Une réponse 502 sur 8 687 requêtes à 25 utilisateurs (1 sur 1 664 du parcours accès parents) : nginx reçoit
« Connection reset by peer » quand gunicorn recycle un worker (`--max-requests 1000`). Une
relance par nginx est inopérante ici (une seule adresse amont). Décision : aucun
changement avant le 26 décembre ; le retrait de `--max-requests` reste possible si le
symptôme se reproduit.

## 9. Risques résiduels

| Priorité | Risque | État au 7 décembre, 19 h UTC |
|---|---|---|
| P1 | Interblocage du pool en production | **résolu** : #700 en production |
| P2 | `realtime.py` (WebSocket) : session synchrone dans un gestionnaire async | **résolu** : #706 en production |
| P2 | 95 points d'entrée async utilisent la session synchrone | ouvert |
| P2 | Budget de connexions en production d'environ 96/100 au pire cas | ouvert |
| P2 | PayTech figé en `"env": "prod"` | **résolu** : #704 ; aucune recette opérateur en sandbox |
| P2 | E2E 08 et 23 fragiles sur build de production | **résolu** : #703 |
| P2 | Quota d'élèves dépassable sous concurrence | **résolu** : #705 en production |
| P3 | 502 isolée au recyclage d'un worker gunicorn | accepté jusqu'au 26 décembre |
| — | p95 au-dessus de 1 s à 25 utilisateurs sur 3 parcours, et à 50 utilisateurs | ouvert (REC bridée à 1,5 CPU) |
| P2 | Exports et tableaux de bord : p95 3,4 s à 25 utilisateurs sur `97606892` (volume de données accru, cause non confirmée) | ouvert, à mesurer sur volume constant |
| — | RPO de production jusqu'à environ 24 h | ouvert |

## 10. Décisions

| Environnement | Décision |
|---|---|
| CI `main` | GO |
| REC | GO pour la qualification fonctionnelle et la reprise ; GO performance jusqu'à 25 utilisateurs avec `main` (#700) |
| Production `97606892` (depuis le 7 décembre, 20 h 35 UTC) | GO démonstration jusqu'à 10 utilisateurs simultanés (objectifs atteints) ; jusqu'à 25 : erreurs dans l'objectif, p95 jusqu'à 1,9 s, décision du mainteneur |
| Paiements Mobile Money réels | NO-GO (P0-E non réalisé) |
| Déploiement national | NO-GO |
