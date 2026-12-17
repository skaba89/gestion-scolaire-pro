# 02 — Points rouges et orange (actualisés)

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).
- Un point ne quitte cette liste qu'avec une preuve. Statut « bloqué » = accès, décision ou tiers attendu.

## Rouges

| # | Point | Preuve | Action | Statut |
|---:|---|---|---|---|
| R3 | Pas de mentions légales ; éditeur non identifié | absence de page | informations officielles DSIG | **bloqué** (propriétaire) |
| R5 | Swap du VPS pleine (4095/4095 Mio), disque 74 % | `free -m`, `df -h` (17-12, 20 h) | plan de capacité, séquencement des charges | **bloqué** (accord, dépense éventuelle) |
| R6 | Performance : p95 1,8–30 s à 100 utilisateurs | campagne du 15-12 | plan P506 (annexe A2) ; #827 (N+1 parents) | ouvert ; aucune nouvelle mesure |
| R7 | Mobile Money jamais essayé en réel ; pas de remboursement | annexe A4 | contrats, essai autorisé | **bloqué** |
| R10 | Lacune RGPD « élève sans compte » ; export limité à soi-même | xfail strict ; annexe A1 | option B à valider (11 décisions) | **bloqué** (décisions D1–D11) |
| R11 | **Nouveau.** Fichier déposé enregistré avec le type déclaré par l'envoyeur (dépôt public d'admission compris) | test : `'text/html' == 'image/png'` sur `main` | **#829** | **corrigé sur `main`** (`3d72c439`) ; production et démo encore concernées (déploiement à autoriser) |
| R12 | **Nouveau.** Valeurs inventées dans l'onglet financier du tableau de décision (« 14.2k € », « +12.5% ») | test vitest en échec sur `main` | **#828** | **levé sur `main`** (`1a65bb5a`) |
| R13 | **Nouveau.** Trois défauts de sécurité P1 (second facteur, inscription publique, rôles institutionnels) | revue statique (détail privé) | plans à valider | ouvert |
| R14 | **Nouveau.** Production en `42cd75e9`, 52 commits de retard, schéma `20261213_0001` | `docker inspect`, exercice B2 | mise à jour RC après accord | **bloqué** (accord) |

## Levés depuis la phase 4

| # | Point | Preuve |
|---|---|---|
| R8 | Restauration B2 | réussie le 17-12 (RTO 19 s, RPO 17 h), phase 4 rapport 14 |
| R9 | Alerte de supervision jamais reçue | `ALERT_EMAIL` ajouté le 17-12 à 19 h 29 UTC (accord), **réception confirmée par le propriétaire** ; reste l'alerte sur panne simulée |

## Orange

- ~~Test du reçu PDF familial jamais exécuté en CI~~ → **levé** : #825 fusionnée, test PASSED en CI PostgreSQL.
- E-mail des utilisateurs dans les journaux de l'assistant IA, détail d'erreur renvoyé au client → **#826** ; 22 autres journaux avec e-mail (auth, worker) → plan.
- KPI : taux d'abandon structurellement à 0 (`DROPPED` jamais écrit, l'application écrit `WITHDRAWN`) ; trois définitions des impayés ; recouvré tiré de deux sources → définitions à décider (annexe A3).
- Notes, présences, fiches élèves modifiées sans audit ni historique (annexe A3).
- Exports CSV et PDF synchrones ; seuls bulletins groupés et imports passent par le worker (annexe A2).
- Promesses publiques : FAQ « hébergé en Europe, chiffré au repos » contredite par la page Confidentialité ; interrupteur « Carte bancaire via Stripe » dans les réglages (annexe A4).
- `STATUT_ACTUEL.md` annonce Mobile Money et SMS « en production » (inexact).
- Pas de SBOM pour les images de production ; dépendances Python non figées ; 2 alertes `semver` (outillage de build) (annexe A3).
- Hors ligne et mobile : aucun appareil réel testé (test Android prévu le 18-12 par le propriétaire).
- Démo sur `073dd240` (branche de #822 avant fusion), pas un SHA de `main`.
