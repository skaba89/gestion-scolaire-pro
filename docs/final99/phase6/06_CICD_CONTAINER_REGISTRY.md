# 06 — CI/CD et registre d'images (P601) — premier état

- **Date** : 2026-12-18, vers 17 h UTC. **SHA** : `main` `48a226a05ebe75c67bdbf1ac41b17ce3547f49bc`.
- **Environnement** : poste local ; lecture seule GitHub et GHCR, **sans identifiants** de registre.

## Publication du `main` courant (run 50337282222, 18-12 16:23 → 16:24 UTC)

| Image | Étiquette | Empreinte publiée | Utilisateur | Variables d'environnement |
|---|---|---|---|---|
| `ghcr.io/skaba89/gestion-scolaire-pro-api` | SHA complet `48a226a0…f49bc` | `sha256:6581c9e8…189d` | `appuser` | `PATH`, `LANG`, `GPG_KEY` (identifiant public de la clé Python), `PYTHON_VERSION`, `PYTHON_SHA256`, `RELEASE_SHA` |
| `ghcr.io/skaba89/gestion-scolaire-pro-frontend` | SHA complet | `sha256:113b6a2f…0e71` | **non défini (root)** | `PATH` |

Les deux images portent les étiquettes OCI `revision` et `source`. Commandes : `gh run view 50337282222 --log`, `docker manifest inspect`, `docker buildx imagetools inspect --format '{{json .Image}}'` (noms de variables seulement).

## Constats

| Exigence du brief | Constat | Couleur |
|---|---|---|
| Tags = SHA Git complets | oui | VERT |
| Images API et frontend publiées | oui, en ~1 min | VERT |
| Worker réutilise l'image API | à vérifier dans `deploy/vps/` lors du lot P601 | GRIS |
| Authentification au registre / droits des packages | les manifestes se lisent **sans identifiants** : packages publics | ORANGE (décision : public voulu ? Toute modification de visibilité exige ton accord) |
| Secrets dans les images | aucune variable sensible ; couches non inspectées | ORANGE (scan de contenu à faire) |
| SBOM et provenance | aucune trace dans les journaux de publication | ORANGE |
| Vulnérabilités | workflow `image-scan.yml` vert sur `93ada99` ; pas encore sur `48a226a` | ORANGE |
| VPS ne construit plus les images ; image absente ⇒ arrêt avant migration ; SHA démarré = SHA demandé ; images de rollback conservées | non exercé (aucun déploiement depuis #835), non vérifiable d'ici | GRIS |
| Mesures avant/après (CPU, RAM, durée, interruption) | aucune | GRIS |

## Lecture du code (`publish-images.yml`, `deploy/vps/deploy.sh` sur `48a226a`)

| Exigence | Code | Couleur |
|---|---|---|
| Le VPS ne construit plus les images | `deploy.sh:19-38` télécharge `ghcr.io/…:<SHA complet de HEAD>` ; construction locale seulement avec `DEPLOY_BUILD_LOCAL=1` | VERT (code), non exercé |
| Image absente ⇒ arrêt avant migration | `deploy.sh:27-31` : `exit 4` avant `alembic upgrade head` (ligne 40) | VERT (code), non exercé |
| Worker = image API | `deploy.sh:34` | VERT (code) |
| Images de rollback conservées | `deploy.sh:12` : `images-rollback.sh preserver` avant remplacement | VERT (code), non exercé |
| SHA démarré = SHA demandé | `deploy.sh:52-54` **affiche** `release_sha` mais ne le **compare** pas à `HEAD` (et l'image porte un SHA court de 8 caractères) | **ORANGE** |
| Aucun déploiement avant validation des contrôles | `publish-images.yml:13-16` publie à **chaque push sur `main`, indépendamment du résultat de la CI** ; `deploy.sh` ne vérifie pas l'état de la CI du commit | **ROUGE** (une image d'un commit en échec est déployable) |
| Packages publics | `deploy.sh:29` suppose un paquet public (pas de `docker login` sur le VPS) : visibilité cohérente avec le dépôt public | ORANGE (à confirmer par toi) |
| Actions épinglées | `actions/checkout@v4` (étiquette mobile, pas un SHA) | ORANGE |
| SBOM, provenance, scan de l'image publiée | absents de `publish-images.yml` | ORANGE |

## Prochaines actions (plan P601, à valider : changement CI et déploiement)

1. **Porte de qualité** : publier seulement après la CI verte du même commit (`workflow_run` sur « CI » avec `conclusion == success`, ou étape de vérification de l'état des contrôles), et faire vérifier par `deploy.sh` l'état « success » des contrôles requis du commit avant tout téléchargement.
2. **SHA démarré** : `deploy.sh` compare `release_sha` renvoyé par `/api/health/ready` au SHA court de `HEAD` et échoue sinon (avec retour arrière documenté).
3. **Chaîne d'approvisionnement** : épingler les actions par SHA ; SBOM et provenance (`docker buildx build --sbom=true --provenance=mode=max`) ; scan Trivy de l'image publiée ; `USER` non privilégié pour le frontend (nginx non root, port > 1024, à vérifier avec Caddy).
4. Avec ton accord et un accès en lecture seule : exercer un déploiement en recette et mesurer CPU, RAM, durée et interruption, avant/après.

## Mise à jour du 2026-12-19 — porte de qualité livrée (#837) et observée

Code : `publish-images.yml` est déclenché par `workflow_run` après « CI » sur `main` ; le job `gate` exige une CI `push` réussie du **même SHA** ; actions épinglées par SHA ; `docker buildx build --sbom=true --provenance=mode=max`. `deploy.sh` compare désormais `release_sha` au SHA court de `HEAD` et échoue (code 5, indication de retour arrière) en cas d'écart.

Observé sur GitHub (preuves = identifiants de runs) :

| Commit `main` | CI | Publication | Constat |
|---|---|---|---|
| `238963c2` | 50346456206 **annulée** | `workflow_run` 50352122380 **skipped** | une CI non réussie ne publie plus rien |
| `b0dd27ff` (#837) | 50352058689 succès | 50355437426 succès | publication après la CI verte |
| `d09c8266` | 50357640042 succès | 50361244004 succès | idem |
| `8e4f4000` | 50431703219 succès | 50433562882 succès : jobs « CI verte du commit », « Publish api », « Publish frontend » | journal : `generating sbom using docker.io/docker/buildkit-syft-scanner`, `exporting attestation manifest sha256:37c642ff…`, `pushing manifest for …-api:8e4f4000…@sha256:54c7fcb7…` |

Couleurs mises à jour :

| Exigence | Avant | Maintenant |
|---|---|---|
| Aucune publication avant validation des contrôles | ROUGE | **VERT** (code + 4 observations) |
| SBOM et provenance | ORANGE | **VERT** pour la production (attestations BuildKit poussées avec l'image) ; non vérifiées côté VPS (pas de `docker buildx imagetools inspect` exécuté d'ici, Docker local indisponible) |
| Actions épinglées (publication) | ORANGE | **VERT** pour `publish-images.yml` |
| SHA démarré = SHA demandé | ORANGE | **VERT (code)**, non exercé (aucun déploiement depuis) |
| Scan de l'image publiée | ORANGE | ORANGE (`image-scan.yml` vert sur `8e4f4000`, mais il construit sa propre image : le scan du digest publié reste à faire) |
| Frontend exécuté en root | ORANGE | ORANGE (inchangé) |
| Déploiement exercé, mesures avant/après | GRIS | GRIS (pas d'accès au VPS depuis ce poste) |

Effet : l'image publiée est maintenant une **liste de manifestes** (image + attestation) ; `docker pull` par étiquette la résout normalement, mais le premier déploiement après #837 devra le confirmer.
