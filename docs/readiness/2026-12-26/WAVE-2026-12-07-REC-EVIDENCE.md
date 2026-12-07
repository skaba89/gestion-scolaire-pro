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

## 9. Risques résiduels

| Priorité | Risque |
|---|---|
| P1 | Production exposée à l'interblocage du pool tant que `main` (`2c4af5b6`) n'est pas déployé |
| P2 | `realtime.py` (WebSocket) : session synchrone dans un gestionnaire async |
| P2 | 95 points d'entrée async utilisent la session synchrone (latence, boucle bloquée pendant les requêtes SQL) |
| P2 | Budget de connexions en production d'environ 96/100 au pire cas avec #700 |
| P2 | `PayTechGateway` `"env": "prod"` en dur ; aucune recette opérateur en sandbox |
| P2 | E2E 08 et 23 fragiles sur build de production |
| — | RPO de production jusqu'à environ 24 h (planification des sauvegardes) |

## 10. Décisions

| Environnement | Décision |
|---|---|
| CI `main` | GO |
| REC | GO pour la qualification fonctionnelle et la reprise ; GO performance jusqu'à 25 utilisateurs avec `main` (#700) |
| Production actuelle `2de4de8a` | NO-GO pour une démonstration à plus de 10 utilisateurs simultanés |
| Production après déploiement de `main` (`2c4af5b6`) | à décider par le mainteneur (migration additive `20261207_0001`, +16 connexions possibles) |
| Paiements Mobile Money réels | NO-GO (P0-E non réalisé) |
| Déploiement national | NO-GO |
