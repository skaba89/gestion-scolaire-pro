# 05 — Audit du VPS OVH (lecture seule)

- **Date** : 2026-12-17, 06 h 48 UTC.
- **SHA** : `main` `9f09d9b0` (sans objet pour l'hôte).
- **Environnement** : VPS OVH partagé, Ubuntu, accès local (l'agent travaille sur l'hôte).
- **Mode** : lecture seule, sauf la suppression de 17 images de test **appartenant à la démo** (voir § 4).

## 1. Ressources

| Ressource | Valeur | Commande | Lecture |
|---|---|---|---|
| Processeurs | 6 | `nproc` | — |
| Mémoire | 11 Gio ; 3,1 Gio disponibles | `free -h` | — |
| Swap | **4 Gio, pleine** | `free -h` | ROUGE : toute charge supplémentaire ralentit tous les produits |
| Disque `/` | **96 Go, 91 % utilisés, 9,1 Go libres** (9,4 Go après nettoyage ciblé) | `df -h /` | ROUGE : une construction d'images peut remplir le disque |
| Inodes | 21 % | `df -i /` | correct |
| Charge | 3,82 / 2,56 / 2,19 (dont un test navigateur de la démo à 1 CPU) | `uptime` | — |
| Docker | 29.1.3 ; 55 conteneurs actifs ; images 29,96 Go dont 22,44 Go récupérables ; volumes 10,38 Go dont 6,29 Go non attachés ; cache de construction 5 Go | `docker system df` | le gros de l'espace récupérable appartient à plusieurs projets : **aucun nettoyage global sans accord** |

## 2. Gestion Scolaire Pro

| Environnement | Conteneurs | Version | Base |
|---|---|---|---|
| Production | 7 (`gestion-scolaire-pro-*` : API, worker, interface, PostgreSQL, Redis, MinIO, sauvegarde) | `RELEASE_SHA=42cd75e9` | PostgreSQL 16.15 ; schéma `20261213_0001` (relevé du 15-12) |
| Recette | 7 (`gsp-rec-*`) | `d9d24f96` | PostgreSQL 16.15 ; schéma `20261214_0004` |
| Démonstration | 9 (`gsp-demo-*`, dont passerelle IA et Ollama locaux) | interface ≡ `9f09d9b0`, API `cfe845fb` | schéma `20261214_0004` |

`https://academy-guineenne.org/` → 200 en 0,07 s (2026-12-16).

## 3. Autres produits DSIG sur l'hôte (non modifiés)

Kora (démo et production), MineFleet (démo, final99), CodeRoute (production), GeoVision, DSIG (recette, aperçu), proxy commun
Caddy `vps-proxy-caddy-1` (2.11.6). Aucun n'a été touché.

## 4. Seule action effectuée

Suppression par nom de 16 étiquettes `gsp-demo-frontend:*` et de `gsp-demo-api:3f5a0c98`, images de test construites
par l'agent pour la démo, aucune en service. Images conservées : celle en service (`v27scan-5882bf46`) et deux versions de
retour (`main-5d9b9798`, `cfe845fb`). Gain : 0,3 Go (couches partagées).

## 5. Non vérifié (et pourquoi)

- Certificats TLS, configuration Caddy, services systemd, journaux de sauvegarde de la production : lecture possible mais
  non faite dans cette passe ; à faire en lecture seule dans P407-bis.
- Schéma de production du jour : non relu (pas de connexion à la base de production).

## 6. Actions demandant un accord

1. Nettoyage ciblé de l'espace disque (images et volumes non attachés **identifiés projet par projet**, jamais `docker system prune -a`).
2. Toute opération sur la recette (alignement sur la RC, P408).
