# Guide d'installation

> V28 du 2026-12-16. Ce guide oriente vers les procédures existantes et ne les recopie pas. La référence pour la production est [`deploy/vps/README.md`](../../deploy/vps/README.md) ; en cas d'écart, c'est elle qui fait foi.

## Prérequis

| Élément | Valeur |
|---|---|
| Serveur | Linux (Ubuntu) avec Docker et le plugin compose |
| Services lancés | `postgres` (16, avec RLS), `redis`, `minio`, `api` (FastAPI), `worker` (ARQ), `frontend` (nginx), `db-backup` |
| Réseau | Ports 80 et 443 seulement, derrière un proxy TLS (Caddy en production) |
| Outils | `git`, `rclone` (sauvegardes hors site), `qrencode` (double authentification de secours) |
| Développement | Node (version dans `.nvmrc`), Python 3.11 |

Les capacités nécessaires (mémoire, processeur) ne sont pas encore qualifiées : voir V29 et `docs/readiness/2026-12-26/REC-HOST-CAPACITY-PREFLIGHT.md`.

## A. Poste de développement ou d'essai

```bash
cp .env.docker.example .env.docker      # valeurs factices à remplacer, jamais committer
docker compose --env-file .env.docker up -d --build
```

- Interface : port du service `frontend`. API : `/api/v1`.
- `SECRET_KEY` doit faire au moins 32 caractères, et `BOOTSTRAP_SECRET` est obligatoire hors `DEBUG` : sans eux, l'API refuse de démarrer.
- Pour envoyer des e-mails sans rien expédier dehors, un récepteur local comme Mailpit suffit. C'est ce que fait la copie de démonstration.

## B. Production (un seul VPS)

Suivez **dans l'ordre** la section « Remise en route sur un nouveau VPS » de `deploy/vps/README.md`, qui compte 10 étapes :
1. système et pare-feu ;
2. dépôt et `.env.docker` (`chmod 600`) ;
3. DNS ;
4. démarrage des services de données ;
5. restauration éventuelle ;
6. rôle restreint `schoolflow_app` (`docs/POSTGRES_APP_ROLE.md`) ;
7. `deploy.sh` (applique les migrations) ;
8. sauvegardes B2 ;
9. SMTP ;
10. surveillance.

Points de vigilance :
- **Deux rôles PostgreSQL :**
  - `schoolflow_app`, sans contournement de la RLS, pour l'application ;
  - `schoolflow`, réservé aux migrations.

  Ne jamais donner le rôle propriétaire à l'API.
- **Configuration :** `DEBUG=False` et `ENFORCE_MFA=true`. `BACKEND_CORS_ORIGINS` et `FRONTEND_URL` doivent porter le vrai domaine.
- **Sauvegarde de la configuration :** gardez une copie de `.env.docker` et des deux clés de chiffrement des sauvegardes **hors du serveur**. Sans elles, les sauvegardes sont illisibles.
- **Migrations :** elles ne s'exécutent jamais au démarrage de l'API, seulement par `deploy.sh`.

## C. Créer le premier établissement

Depuis le compte plateforme, ouvrez **Créer un établissement** (`create-tenant`) : nom, profil, puis administrateur. L'administrateur reçoit un e-mail d'activation, donc le SMTP doit fonctionner : sans lui, la création est annulée (erreur 503). Ce parcours a été démontré en V27, avec un récepteur local.

## Vérifier l'installation

- `GET /api/health/ready` doit répondre `healthy`.
- Connexion de l'administrateur, puis création d'une classe.
- Sauvegarde : `sudo ./deploy/vps/scripts/surveillance.py --test-email`.
