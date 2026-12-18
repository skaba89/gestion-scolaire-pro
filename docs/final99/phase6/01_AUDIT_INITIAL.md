# 01 — Audit initial (différentiel) de la phase 6

- **Date** : 2026-12-18, vers 17 h UTC.
- **SHA** : `main` `48a226a05ebe75c67bdbf1ac41b17ce3547f49bc` (#835).
- **Environnement** : poste Windows du propriétaire, Claude Code, lecture seule sur GitHub et GHCR. **Aucun accès au VPS depuis ce poste** (pas de configuration SSH) : REC, DEMO et PROD ne sont pas vérifiables d'ici.
- **Base** : phase 5, `d270e3ec` (17-12, 20 h 30 UTC), score 60/100.

## Commandes exécutées

| Commande | Résultat |
|---|---|
| `git log d270e3ec..origin/main` | 11 commits : #825, #829, #828, docs phase 5, #826, #831, #827, #832, #833, #834, #835 |
| `gh pr list --state open` | **0 PR ouverte** |
| `gh run list --branch main` | CI `48a226a` verte, publication d'images verte, scan d'images vert sur `93ada99` |
| `gh run view 50337282208 --log` | voir « Tests » ci-dessous |
| `gh run view 50337282222` | images API et frontend publiées (voir 06) |
| `docker manifest inspect` / `docker buildx imagetools inspect` (sans identifiants) | les deux images sont **lisibles publiquement** ; aucune variable d'environnement sensible |
| `gh api /users/skaba89/packages` | refusé : le jeton n'a pas le droit `read:packages` |
| `grep` ciblés sur `src/` et `docs/STATUT_ACTUEL.md` | promesses publiques inexactes toujours présentes (voir 02) |

## Tests sur `main` `48a226a` (CI run 50337282208, 6/6 contrôles verts)

| Suite | Résultat réel |
|---|---|
| Backend Tests (PostgreSQL) | **5 098 réussis**, 1 ignoré, 1 xfail (lacune RGPD, strict, conservé) |
| Backend (SQLite, sans RLS) | 3 432 réussis, 1 668 ignorés (tests PostgreSQL non applicables) |
| Frontend (Vitest) | **1 538 réussis** (226 fichiers) |
| E2E Journeys (pile réelle) | **70/70** |
| Browser Smoke | 3/3 |
| Security Scan | vert |

Les tests ignorés et xfail ne sont pas comptés comme réussis.

## Travaux concurrents

| Élément | Constat | Décision |
|---|---|---|
| Clone principal `gestion-scolaire-pro` | branche `docs/deploy-2026-12-03`, un PDF non suivi (`RÉPUBLIQUE 2.pdf`) | non touché |
| Worktree `gsp-wt-ai01` | branche `feature/gsp-ai-01-dsig-gateway`, PR #711 **fusionnée**, aucune modification locale | non touché (nettoyage à décider par le propriétaire) |
| Autres agents (Codex, Cursor) | aucune PR ouverte, aucune branche active récente détectée | à reconfirmer avant chaque lot |

## Évolution depuis la phase 5

| PR | Apport | Effet sur les points |
|---|---|---|
| #826 | plus d'e-mail dans les journaux de l'assistant IA | orange « journaux IA » partiellement levé (22 autres journaux restent) |
| #827 | enfants d'un parent chargés en 3 requêtes | aucune nouvelle mesure de charge |
| #831 | test « échue aujourd'hui » stable à minuit | qualité |
| #832 | liste des inscrits complète | défaut fonctionnel levé |
| #833 | déploiement attend un hôte calme, images construites une à une | protection du VPS |
| #834 | service worker hors ligne plus effacé à chaque page | à confirmer sur appareil réel |
| #835 | la production télécharge les images construites par la CI | non encore exercé en production (voir 06) |

## Limites

REC, DEMO, PROD, ressources du VPS, révision Alembic déployée et image réellement démarrée : **gris** (non vérifiables depuis ce poste). Le rapport de sécurité privé de la phase 5 n'est pas dans le dépôt et n'a pas été relu ici.
