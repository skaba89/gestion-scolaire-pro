# V29 — Release Candidate RC1 (préparée le 2026-12-16)

> **Préparation uniquement.** Rien n'a été déployé, migré ni redémarré. Le déploiement en production demande l'**autorisation explicite** du responsable, après la décision humaine GO prévue par `docs/readiness/2026-12-26/GO-NO-GO.md`.

## 1. Identité

| Élément | Valeur |
|---|---|
| Commit candidat | `6c5c5386523da0a9f426ab52f6d3625a8349c3ab` (`main` après #799, 2026-12-17). RC2 : remplace `c80a546d` et `5d9b9798`, voir § 11 |
| Tag proposé | `rc-2026-12-26-2` → `6c5c5386`. **Non créé** : à poser au gel, sur accord. |
| Production actuelle | `42cd75e9` |
| Recette (REC) | `d9d24f96` ; migrations jusqu'à `20261214_0004` déjà appliquées |
| Démonstration | `~/gsp-demo`, préservée et indépendante de la RC : API `cfe845fb`, interface `v15gate-dca9b5a5` |
| Écart avec la production | 47 commits depuis `42cd75e9` (§ 7) |
| CI sur le commit candidat | #792, #816, #822, #799 : 6/6 verts chacune sur l'arbre fusionné ; CI de `main` sur `6c5c5386` : voir § 6 |

## 2. Images Docker

Les images ne sont pas publiées dans un registre : `deploy/vps/deploy.sh` les construit sur le serveur à partir du commit, et `IMMUTABLE_RELEASES.md` décrit l'ancien circuit Azure, inactif.

| Image | Base | Construction |
|---|---|---|
| API, worker et migrations (une seule image) | `python:3.11-slim` (multi-étapes) | `backend/Dockerfile` |
| Interface | `node:22-slim` pour la construction, puis `fholzer/nginx-brotli@sha256:139a0612…` | `Dockerfile` |

**Risque :** la base Python n'est pas épinglée par empreinte, et `backend/requirements.txt` donne des plages de versions (aucun `==`). Deux constructions du même commit peuvent donc différer. Voir § 9.

## 3. Migrations

Une seule tête : `20261214_0004`. Quatre migrations manquent à la production, dans cet ordre :

| Révision | Nature | Compatible avec l'ancienne image | Risque |
|---|---|---|---|
| `20261213_0002` | Politiques RLS : contexte lu une fois par requête (#759, approuvée) | oui | Modifie des règles RLS ; preuves du 14-12, relecture humaine attendue |
| `20261214_0002` | Ajout de « Chèque » à la contrainte des modes de paiement | oui | Faible : ajout seul |
| `20261214_0003` | 2 tables de relances, vides, RLS forcée ; relances désactivées par défaut | oui | Faible |
| `20261214_0004` | Montants en `NUMERIC(14,2)` (réécriture de tables) | **non** | Coupure nécessaire : 25,5 s en recette, base de production plus petite. Contrôle préalable obligatoire (`docs/runbooks/migration-montants-exacts.md`) |

Répétition : `docs/readiness/final99/MIGRATION_VALIDATION.md`. Aucune répétition n'a été faite sur une copie de production, car elle contient des données réelles et rien n'a été fait sans accord.

## 4. Versions des dépendances

| Composant | Version |
|---|---|
| Node (construction) | 22 (`.nvmrc`) |
| React, Vite, TypeScript | ^18.3.1, ^7.3.8, ^5.8.3 (verrouillés par `package-lock.json`) ; copie de Vite de Vitest 8.3.8 (tests seulement) |
| React Query, Dexie | ^5.83.0, ^4.3.0 |
| Python | 3.11 |
| FastAPI, SQLAlchemy, Alembic, Pydantic | `>=0.139,<0.140`, `>=2.0,<2.1`, `>=1.13,<1.14`, `>=2.5,<3` (plages) |
| PostgreSQL, Redis | 16, 7 |

Depuis la production, `git diff 42cd75e9` sur les dépendances, Docker, la CI et `deploy/` ne touche que :
- `deploy/vps/README.md` et `sauvegarde-distante.sh` (archive quotidienne des fichiers déposés) ;
- `package.json` et `package-lock.json` (#820) : Vite 7.3.7 → 7.3.8 et copie de Vite de Vitest 8.3.5 → 8.3.8, correctif de la faille critique GHSA-p4f5-76q4-ffq7, avec les mises à jour de correctifs qu'elle entraîne (rolldown 1.2.19, postcss 8.5.35). **Changement de dépendance : il impose la requalification de la RC (§ 11).**

## 5. Configuration

- **Aucune nouvelle variable obligatoire** depuis la production (diff de `.env.example` et `config.py`).
- À vérifier au déploiement : `DEBUG=False`, `ENFORCE_MFA=true`, `DATABASE_URL` sur `schoolflow_app` et `DATABASE_URL_MIGRATIONS` sur `schoolflow`.
- **Relances automatiques :** désactivées par défaut. Elles le restent, puisqu'aucune ligne `enabled` n'existe.
- **IA :** si `AI_PROVIDER_MODE=dsig_only`, il faut `DSIG_AI_SYNTHETIC_DATA=1`, sinon l'API refuse de démarrer. Ce réglage n'est pas acceptable avec des données réelles tant que la DPIA n'est pas validée. **Décision humaine requise** sur le mode IA de la production.

## 6. Tests et preuves

| Preuve | Où | État |
|---|---|---|
| Contrôles CI obligatoires | GitHub Actions sur `6c5c5386` | dernière PR (#799) : 6/6 verts sur l'arbre fusionné ; CI de `main` : voir l'état sur GitHub au moment du gel |
| 18 scénarios de démonstration | V27 (`RAPPORT-V27.md`, hors dépôt) | 9 réussis, 5 réussis avec défaut, 2 partiels, 1 échec (corrigé par #811, fusionnée) |
| Hors ligne | V27 n° 18 ; #809, #810, #814 | Démontré en navigateur émulé |
| Charge HTTP en recette | #804 (V09) | p95 ≈ 1 s à 50 utilisateurs ; dégradé à 100 (jusqu'à 30 s) |
| RLS et isolation | `WAVE-2026-12-14-RLS-EVIDENCE.md`, #790 | Fait ; relecture humaine attendue |
| Sauvegarde et restauration | `BACKUP_RESTORE_REPORT.md` | Fait en recette ; relecture humaine attendue |
| Qualification de la RC en recette | — | **À faire** : déployer `6c5c5386` en recette et rejouer les scénarios (accord requis) |

## 7. Notes de version (depuis la production `42cd75e9`)

**Nouveautés**
- Hors ligne :
  - ouverture de l'application et de l'appel sans réseau ;
  - saisies gardées quand la session expire ;
  - conflits visibles (#809, #810, #814).
- Reçu PDF pour l'encaissement familial multi-enfants (#785).
- Export CSV des factures impayées (#789).
- Nouveau style de l'interface, avec des accueils centrés sur les tâches (#783, #757).
- Réglages regroupés en six espaces avec recherche (#758).

**Corrections**
- Formulaire d'ajout d'enseignant (#811).
- Accents de l'aperçu du bulletin (#812).
- L'assistant IA de l'administration coupait ses réponses à 15 s (#813).
- Réponse de l'IA et message clair quand elle est indisponible (#806, #808).
- Débordements sur téléphone (#807).
- Borne d'accueil et cartes financières (#782).
- Journal d'audit (#765).
- Relance d'une famille par parent (#766).
- Année affichée à la création d'un établissement, et message des lignes de facture (#815).
- Page Scan de l'administration : les cartes imprimées sont reconnues (#818).
- Sécurité : Vite 7.3.8 (faille critique du serveur de développement, sans effet sur l'application construite servie en production) (#820).
- TypeScript : 0 erreur (119 auparavant) ; corrige deux défauts : lignes de facture sans identifiant modifiées ensemble, tri « Plus récents » de l'annuaire public (#792).
- Page de confidentialité exacte (plus de chiffrement AES-256 annoncé) et documentation commerciale (#816).
- Badges : photo et classe de l'élève ; l'API des cartes renvoie en plus `classroom_name` et `level_name` (#822).
- Tests RGPD : lacune « élève sans compte » documentée en échec attendu (#799).
- « Chèque » accepté en base.
- Montants exacts en `NUMERIC`.

**Performance**
- RLS : contexte lu une fois par requête (#759).
- Présences : lecture des élèves du périmètre en premier (#771).

**Documentation et preuves :** F02 à F19, V03, V09 et le pack OVH (scripts jamais exécutés en réel).

## 8. Déploiement et retour arrière

À exécuter **uniquement sur autorisation**, hors des heures d'encaissement :

1. Contrôle en lecture seule des montants (`migration-montants-exacts.md` § 1). Tous les comptes doivent être à 0.
2. Dump préalable (`deploy/vps/README.md`, « Mise à jour courante »), puis vérification de la copie B2.
3. `images-rollback.sh preserver`, puis `deploy.sh`. Le script construit, applique les migrations, redémarre et contrôle `/api/health/ready` et le `release_sha`.
4. Contrôles : sommes de référence des montants identiques avant et après ; connexion ; un appel ; une facture.

**Retour arrière :**
- **Avant `20261214_0004` :** `images-rollback.sh restaurer 42cd75e9`.
- **Après `20261214_0004` :** l'ancienne image refuse le schéma. Il faut soit `alembic downgrade 20261214_0003` (procédure du runbook, sur autorisation), soit la restauration du dump préalable, avec perte des écritures faites entre-temps.

## 9. Risques résiduels

| # | Risque | Gravité | Atténuation |
|---:|---|---|---|
| 1 | Charge : dégradation nette à 100 utilisateurs simultanés | Haute pour un déploiement large | Limiter le pilote ; V09 à poursuivre |
| 2 | Un seul serveur, sans haute disponibilité | Haute | Sauvegardes hors site ; RTO et RPO mesurés en recette |
| 3 | Dépendances Python non figées : constructions non reproductibles | Moyenne | Geler un `requirements.lock` dans une PR dédiée, sur accord |
| 4 | Migration `NUMERIC` non rétrocompatible | Moyenne | Contrôle préalable, coupure courte, runbook |
| 5 | Politique de confidentialité inexacte (V28) | Haute, juridique | Correction avant diffusion commerciale |
| 6 | Mobile Money et envois réels jamais essayés | Moyenne | Désactivés ; contrats et bac à sable |
| 7 | Aucun essai sur appareil réel (iPhone, Android) | Moyenne | Essais avant le pilote |
| 8 | Preuves RLS et restauration sans relecture humaine | Moyenne | Relecture demandée |
| 9 | Reçu d'un paiement isolé non téléchargeable dans l'interface | Faible | Reçu familial disponible |

## 10. Gel

- Proposition de gel : `6c5c5386`. Seules des corrections bloquantes passent ensuite, chacune par une PR, avec CI complète et requalification adaptée.
- #816 (documentation V28) ne touche pas au code : sa fusion ne demande pas de requalification fonctionnelle, seulement la CI.
- Non intégrée : #823 (onglet WhatsApp, abonnements push du compte plateforme, libellé du tableau des badges ; interface seule). Sa fusion avant le gel donnerait une RC3 à requalifier.

## 11. Historique de la RC

| Date | Commit | Motif |
|---|---|---|
| 2026-12-16 | `5d9b9798` | dossier initial (V29) |
| 2026-12-17 (matin) | `c80a546d` | #818 (page Scan, interface seule) puis #820 (correctif de sécurité Vite, changement de dépendance). Conformément à la règle de gel, la RC est **à requalifier** : CI de `main`, déploiement en recette et rejeu des scénarios. |
| 2026-12-17 (après-midi) | `6c5c5386` | #792 (dette TypeScript, avec 2 correctifs de comportement), #816 (page de confidentialité), #822 (badges : changement additif de l'API), #799 (tests). **RC2, à requalifier** : CI de `main`, recette, rejeu des scénarios. |
