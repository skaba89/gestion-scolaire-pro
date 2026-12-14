# Academy Guinéenne — Plateforme de Gestion Scolaire

> Plateforme de gestion scolaire moderne, multi-tenant, conçue pour les établissements privés, publics et institutionnels. Architecture sécurisée, exploitation locale ou cloud.

---

## Table des matières

1. [Stack technique](#stack-technique)
2. [Prérequis](#prérequis)
3. [Démarrage rapide (Docker)](#démarrage-rapide-docker)
4. [Démarrage rapide (développement local)](#démarrage-rapide-développement-local)
5. [Premier compte administrateur](#premier-compte-administrateur)
6. [Connexion](#connexion)
7. [Services locaux](#services-locaux)
8. [Architecture](#architecture)
9. [Authentification](#authentification)
10. [Rôles et permissions](#rôles-et-permissions)
11. [Déploiement cloud (Render)](#déploiement-cloud-render)
12. [Structure du projet](#structure-du-projet)
13. [Scripts utilitaires](#scripts-utilitaires)
14. [CI/CD](#cicd)

---

## Stack technique

| Composant | Technologie |
|-----------|------------|
| **Frontend** | React 18 + Vite + TypeScript + Tailwind CSS + shadcn/ui |
| **Backend** | FastAPI (Python 3.11) + SQLAlchemy ORM + Alembic |
| **Base de données** | PostgreSQL 16 |
| **Cache** | Redis 7 |
| **Stockage** | MinIO (S3-compatible) |
| **Authentification** | JWT natif (HS256) — aucun fournisseur externe |
| **State management** | Zustand + React Context |
| **i18n** | react-i18next (5 langues : FR, EN, ES, AR, ZH) |
| **Mobile** | Capacitor (iOS/Android) |
| **Monitoring** | Prometheus + Sentry |

---

## Prérequis

- **Docker** + Docker Compose v2+
- **Node.js** 20 (voir `.nvmrc`)
- **Python** 3.11+
- **Git**

---

## Démarrage rapide (Docker)

### 1. Cloner le dépôt

```bash
git clone https://github.com/skaba89/gestion-scolaire-pro.git
cd gestion-scolaire-pro
```

### 2. Configurer les variables d'environnement

```bash
cp .env.docker.example .env.docker
```

Le fichier fonctionne tel quel avec ses valeurs `CHANGE_ME_...` par défaut (pratique
pour un premier test local). Pour un usage réel, remplacez au minimum :

```ini
# Généré avec : openssl rand -hex 32
SECRET_KEY=<votre_clé_secrète_64_caractères>
BOOTSTRAP_SECRET=<autre_clé_générée_avec_openssl>

# Mots de passe forts — SANS caractères spéciaux (@ : / # espace), qui cassent
# le parsing des URLs de connexion plus bas dans le fichier.
POSTGRES_PASSWORD=<mot_de_passe_postgres>
REDIS_PASSWORD=<mot_de_passe_redis>
MINIO_ROOT_PASSWORD=<mot_de_passe_minio_8_car_min>
ADMIN_DEFAULT_PASSWORD=<mot_de_passe_super_admin_8_car_min>
```

**Important** : si vous changez `POSTGRES_PASSWORD` ou `REDIS_PASSWORD`, reportez
la **même valeur exacte** dans `DATABASE_URL` / `DATABASE_URL_ASYNC` /
`DATABASE_URL_SYNC` et `REDIS_URL` un peu plus bas dans le fichier — rien ne les
synchronise automatiquement.

### 3. Lancer tous les services

```bash
docker compose --env-file .env.docker up -d --build
```

⚠️ Toujours passer `--env-file .env.docker` (jamais `docker compose up` seul) :
sans lui, Docker Compose retombe sur un `.env` par défaut absent ou différent,
ce qui casse le port du frontend et les identifiants MinIO.

Cela démarre : PostgreSQL, Redis, MinIO, l'API, le frontend et le service
de sauvegarde. **Aucune étape manuelle n'est nécessaire ensuite** : les migrations
Alembic s'appliquent automatiquement au démarrage de l'API, qui crée aussi
automatiquement le compte SUPER_ADMIN à partir de `ADMIN_DEFAULT_EMAIL` /
`ADMIN_DEFAULT_PASSWORD` (par défaut : `admin@schoolflow.local` / la valeur de
`ADMIN_DEFAULT_PASSWORD` dans `.env.docker`).

Vérifier que tout est sain :

```bash
docker compose --env-file .env.docker ps
curl http://localhost:8000/health/ready
```

### 4. Accéder à l'application

- **Frontend** : http://localhost:3000
- **Page de connexion** : http://localhost:3000/auth
- **API Swagger** : http://localhost:8000/docs
- **MinIO Console** : http://localhost:9001

---

## Démarrage rapide (développement local)

### 1. Lancer l'infrastructure uniquement

```bash
docker compose --env-file .env.docker up -d postgres redis minio
```

### 2. Configurer le backend

```bash
cp .env.example .env
# Adapter .env avec vos paramètres locaux
```

### 3. Installer et lancer le backend

```bash
cd backend
python -m venv venv
source venv/bin/activate  # ou venv\Scripts\activate sur Windows
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 4. Installer et lancer le frontend

```bash
# Dans un nouveau terminal
npm install
npm run dev
```

Le frontend est accessible sur http://localhost:5173 (port Vite par défaut).

---

## Premier compte administrateur

L'API crée automatiquement un compte SUPER_ADMIN (tenant_id NULL, accès à
`/super-admin`) à chaque démarrage si aucun utilisateur avec cet email n'existe
déjà — pas de script ni d'étape manuelle à lancer.

**Identifiants par défaut**, définis par `ADMIN_DEFAULT_EMAIL` /
`ADMIN_DEFAULT_PASSWORD` dans `.env.docker` (ou `.env` en dev local) :

| Champ | Valeur |
|-------|--------|
| Email | valeur de `ADMIN_DEFAULT_EMAIL` (`admin@schoolflow.local` par défaut) |
| Mot de passe | valeur de `ADMIN_DEFAULT_PASSWORD` dans votre `.env.docker` |
| Rôle | SUPER_ADMIN |

> ⚠️ **Important** : Changez `ADMIN_DEFAULT_PASSWORD` avant tout déploiement
> réel — la valeur `.env.docker.example` n'est qu'un espace réservé.

### Créer un admin personnalisé

Changez `ADMIN_DEFAULT_EMAIL` / `ADMIN_DEFAULT_PASSWORD` dans `.env.docker`
**avant** le premier démarrage, puis lancez normalement `docker compose up`.

---

## Connexion

1. Accédez à http://localhost:3000/auth
2. Entrez l'email et le mot de passe définis par `ADMIN_DEFAULT_EMAIL` / `ADMIN_DEFAULT_PASSWORD`
3. Cliquez sur "Se connecter"
4. Vous êtes redirigé vers le tableau de bord Super Admin (http://localhost:3000/super-admin)

---

## Services locaux

| Service | URL | Description |
|---------|-----|-------------|
| Frontend (dev) | http://localhost:5173 | Vite dev server |
| Frontend (Docker) | http://localhost:3000 | Nginx |
| API | http://localhost:8000 | FastAPI |
| API Docs (Swagger) | http://localhost:8000/docs | Documentation interactive |
| API Docs (ReDoc) | http://localhost:8000/redoc | Documentation ReDoc |
| MinIO Console | http://localhost:9001 | Console de gestion MinIO |
| MinIO API | http://localhost:9002 | API S3-compatible |

---

## Architecture

```
┌──────────────────┐     ┌───────────────────┐     ┌──────────────┐
│    Frontend       │────▶│   FastAPI API      │────▶│  PostgreSQL  │
│  React + Vite     │     │   (Port 8000)      │     │  (Port 5432) │
└──────────────────┘     └────────┬──────────┘     └──────────────┘
                                  │                 ┌──────────────┐
                                  ├────────────────▶│    Redis     │
                                  │                 │  (Port 6379) │
                                  │                 └──────────────┘
                                  │                 ┌──────────────┐
                                  └────────────────▶│    MinIO     │
                                                    │ (Port 9000)  │
                                                    └──────────────┘
```

L'authentification est **100% JWT natif** signée avec HS256. Aucun service d'identité externe (Keycloak, OIDC, OAuth) n'est requis.

### Flux d'authentification

1. L'utilisateur envoie email + mot de passe à `POST /api/v1/auth/login/`
2. Le backend vérifie les identifiants (bcrypt) et retourne un JWT
3. Le JWT contient : `sub` (user_id), `email`, `roles`, `tenant_id`
4. Le frontend stocke le token et l'envoie dans le header `Authorization: Bearer`
5. Le token expire après 30 min (configurable) et est rafraîchi automatiquement

---

## Rôles et permissions

| Rôle | Permissions |
|------|-------------|
| **SUPER_ADMIN** | Accès total (`*`) |
| **TENANT_ADMIN** | Accès total au tenant (`*`) |
| **DIRECTOR** | Lecture/écriture élèves, notes, présences, analytics |
| **TEACHER** | Lecture/écriture notes, présences |
| **STUDENT** | Lecture de ses propres notes et présences |
| **PARENT** | Lecture des notes et présences de ses enfants |
| **ALUMNI** | Lecture de son propre profil |
| **STAFF** | Lecture élèves et présences |
| **ACCOUNTANT** | Lecture/écriture finances, lecture élèves |
| **DEPARTMENT_HEAD** | Gestion du département |

---

## Déploiement cloud (Render + Neon)

Le fichier `render.yaml` contient la configuration complète pour Render.com.
Trois services y sont définis :

- `gestion-scolaire-pro` : frontend (React SPA + proxy `/api/*`), plan `free`
- `schoolflow-api` : backend FastAPI, plan `free`
- `schoolflow-redis` : Redis managé par Render, plan `free`

**La base de données n'est pas un service Render** : `render.yaml` est conçu
pour pointer vers un projet [Neon](https://neon.tech) externe (Postgres
serverless, plan gratuit **sans expiration à 30 jours** contrairement au
Postgres géré par Render). C'est un choix architectural déjà en place dans
le blueprint, pas quelque chose à ajouter.

### Configurer Neon (à faire manuellement — 5 minutes)

1. Créer un compte sur [console.neon.tech](https://console.neon.tech) et un
   nouveau projet (région la plus proche de `frankfurt`, où tournent les
   services Render, pour minimiser la latence).
2. Dans l'onglet **Connection Details** du projet, copier la chaîne de
   connexion **pooled** (celle avec `-pooler` dans le nom d'hôte — pas la
   chaîne directe, pour ne pas épuiser la limite de connexions de Neon).
3. Dans le dashboard Render, sur le service `schoolflow-api` → **Environment** :
   coller cette même chaîne pooled dans les trois variables `DATABASE_URL`,
   `DATABASE_URL_ASYNC` et `DATABASE_URL_SYNC` (marquées `sync: false` dans
   `render.yaml`, donc à définir à la main — le backend normalise
   automatiquement le préfixe du driver et détecte `sslmode=require`, aucune
   autre config n'est nécessaire côté code).
4. Redéployer `schoolflow-api` : les migrations Alembic s'exécutent
   automatiquement au démarrage (géré par le lifecycle de l'app, voir
   `backend/app/main.py` — ne pas les lancer manuellement dans la commande
   de build, `alembic.ini` n'a pas d'URL statique).

### Configurer le stockage fichiers (Cloudflare R2 — à faire manuellement)

Même principe que Neon : `render.yaml` déclare les variables mais ne
provisionne rien. Sans elles, signatures/logos/documents uploadés sont
perdus à chaque redéploiement (stockage local éphémère). Le backend est
compatible avec n'importe quel stockage S3-compatible ; R2 est recommandé
pour son plan gratuit (10 Go, aucun frais de sortie).

1. Créer un compte sur [dash.cloudflare.com](https://dash.cloudflare.com) →
   **R2** → créer un bucket (ex. `schoolflow`).
2. **Manage R2 API Tokens** → créer un token avec accès lecture/écriture sur
   ce bucket → noter l'**Access Key ID** et la **Secret Access Key**.
3. Dans le dashboard Render, sur `schoolflow-api` → **Environment** :
   - `MINIO_ENDPOINT` = `https://<account_id>.r2.cloudflarestorage.com`
     (⚠️ inclure `https://` — sans le schéma, `storage.py` désactive TLS et
     la connexion échoue silencieusement en repli local)
   - `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY` = les valeurs du token R2
   - `MINIO_BUCKET` a déjà la valeur `schoolflow` par défaut dans
     `render.yaml` (à adapter si le bucket a un autre nom)
4. Redéployer `schoolflow-api` — le bucket est vérifié/créé automatiquement
   au premier upload.

### ⚠️ Limites connues avant un trafic de production réel

Le plan `free` (Render + Neon) est suffisant pour une démo ou un pilote,
mais **pas pour un trafic réel** :

- Aucun autoscaling côté Render, les instances s'endorment après inactivité.
- Ressources CPU/RAM limitées, aucune garantie de SLA.
- Neon free : un seul nœud actif, pas de réplique de lecture — point de
  défaillance unique pour la lecture ET l'écriture (mais persistant, contrairement
  au Postgres gratuit de Render qui expire après 30 jours).
- R2 free : 10 Go de stockage et 1M requêtes Classe A/mois — suffisant pour
  un pilote, à surveiller si le volume de documents/signatures grossit.

Autre limite structurelle à connaître : **aucune file de jobs asynchrones**
(Celery/RQ/arq) n'est en place. Les opérations lourdes (génération de PDF,
imports en masse, envoi de notifications) s'exécutent de façon synchrone
dans la requête HTTP — acceptable à faible volume, mais bloquant et fragile
sous charge.

Avant d'ouvrir le service à un trafic réel : configurer un stockage S3
persistant (le plus urgent — sans ça, les documents uploadés ne survivent
pas à un redéploiement), migrer vers des plans payants dimensionnés, et
introduire une file de jobs asynchrones. Voir la feuille de route
production-ready (issues #19/#22/#23/#24) pour le détail des chantiers
restants (scalabilité, data/BI, mobile/offline, SaaS entreprise).

---

## Structure du projet

```
gestion-scolaire-pro/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/     # Routes API (auth, users, tenants, etc.)
│   │   ├── core/                 # Config, database, security, middleware
│   │   ├── models/               # SQLAlchemy ORM (35 modèles)
│   │   ├── schemas/              # Pydantic schemas
│   │   ├── crud/                 # Helpers de requêtes
│   │   ├── middlewares/           # Tenant, metrics, quota
│   │   └── services/             # WebSocket, realtime
│   ├── alembic/                  # Migrations de base de données
│   ├── scripts/                  # Scripts utilitaires (seed_demo_tenants, expire_subscriptions)
│   └── tests/                    # Tests unitaires
├── src/                          # Frontend React
│   ├── api/                      # Client HTTP (Axios)
│   ├── contexts/                 # React Context (Auth, Tenant, Theme)
│   ├── stores/                   # Zustand stores
│   ├── pages/                    # Pages (~95 fichiers)
│   ├── components/               # Composants (~300+ fichiers)
│   ├── hooks/                    # Hooks personnalisés (~45)
│   ├── routes/                   # Configuration des routes
│   ├── lib/                      # Utilitaires, types, i18n
│   └── queries/                  # TanStack Query hooks
├── docker/                       # Configs Docker (nginx, entrypoint)
├── scripts/                      # Scripts système (backup, verify)
├── infra/                        # Fichiers d'infrastructure (backups)
├── docs/                         # Documentation projet
├── tests/                        # Tests E2E
├── docker-compose.yml            # Services Docker locaux
├── Dockerfile                    # Build frontend Docker
├── Dockerfile.render             # Build frontend Render
├── render.yaml                   # Config Render.com
├── .github/workflows/ci.yml      # CI GitHub Actions
├── Makefile                      # Commandes de développement
└── package.json                  # Dépendances frontend
```

---

## Scripts utilitaires

| Commande | Description |
|----------|-------------|
| `make verify` | Vérifications du projet (fichiers, node_modules, etc.) |
| `make frontend` | Lint, type-check, tests et build frontend |
| `make backend` | Installation et tests backend |
| `cd backend && python -m scripts.seed_demo_presentation --reset` | Données fictives de démonstration, base dédiée uniquement ([mode d'emploi](docs/readiness/final99/DEMO_SCENARIOS.md)) |

---

## CI/CD

Le pipeline CI (`GitHub Actions`) s'exécute sur chaque push et PR :

1. **Preflight** : Détection de marqueurs de fusion
2. **Frontend** : Lint ESLint, type-check, tests unitaires, build
3. **Backend** : Tests pytest avec PostgreSQL conteneurisé
4. **Docker** : Validation docker-compose et build des images

---

## Licence

Projet propriétaire — Academy Guinéenne © 2024-2026
