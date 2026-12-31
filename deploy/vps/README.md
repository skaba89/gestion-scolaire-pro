# Production sur VPS unique (VPS OVH, depuis octobre 2026)

La production tourne sur **un seul VPS** (Ubuntu) avec Docker Compose :
`docker-compose.yml` (services) + `deploy/vps/docker-compose.vps.yml` (images
de prod, aucun port exposé, limites mémoire). Le TLS (Let's Encrypt) est assuré
par le **proxy commun du serveur**, `~/vps-proxy` (projet Caddy indépendant, partagé
avec les autres applications du VPS) : il joint le frontend nginx par le réseau
Docker externe `edge` (alias `gsp-frontend`), et nginx relaie `/api/` à l'API.
Le site est décrit dans `~/vps-proxy/sites/gestion-scolaire.caddy`.

```
Internet ──443──▶ vps-proxy ──edge──▶ frontend (nginx) ──/api/──▶ api ──▶ postgres (RLS, rôle restreint)
                                                         │──▶ redis ◀── worker (ARQ)
                                                         └──▶ minio
db-backup : dump quotidien → infra/backups/ ; cron 3 h → copie chiffrée Backblaze B2
```

Azure (App Service / Container Apps, `infra/azure/`, workflows `deploy-*.yml`)
n'est plus utilisé : l'abonnement a pris fin. `build-images.yml` ne tourne
plus qu'à la main.

## Fichiers

| Fichier | Rôle |
|---|---|
| `docker-compose.vps.yml` | Overlay de production |
| `deploy.sh` | Mise à jour : attente d'une charge < 8 → pull → images de retour arrière → **images de la CI** (`ghcr.io/skaba89/gestion-scolaire-pro-{api,frontend}:<SHA du commit>`, workflow « Publish images ») → migrations → redémarrage → contrôle de santé. Image absente : arrêt sans effet (code 4). Secours : `DEPLOY_BUILD_LOCAL=1 ./deploy/vps/deploy.sh` (construction sur l'hôte, charge 36–45 constatée) |
| `scripts/attendre-calme.sh` | Attend une charge < `SEUIL_CHARGE` (8) avant toute opération lourde ; abandon sans effet (code 3) après `ATTENTE_MAX_S` (900 s) |
| `scripts/images-rollback.sh` | Images de retour arrière : `preserver`, `lister`, `restaurer <sha>` |
| `scripts/configurer-smtp.sh` | Saisie des identifiants Gmail SMTP (interactif) |
| `scripts/configurer-sauvegarde-b2.sh` | Saisie des clés Backblaze B2 + création des clés de chiffrement (interactif) |
| `scripts/sauvegarde-distante.sh` | Copie chiffrée des dumps vers B2 (cron) |
| `schoolflow-offsite.cron` | Entrée cron à copier dans `/etc/cron.d/` |
| `scripts/mfa-compte.sh` | Secours MFA d'un compte directement en base (téléphone perdu) |
| `scripts/surveillance.py` | Contrôles toutes les 5 min (API, dump local, copie B2, disque) ; email à la panne et au rétablissement |
| `schoolflow-surveillance.cron` | Entrée cron de la surveillance |

## Variables propres au VPS (`.env.docker`)

En plus de `.env.docker.example` :

```
VPS_DOMAIN=academy-guineenne.org         # contrôle de santé de deploy.sh (le site lui-même est dans ~/vps-proxy)
BACKEND_CORS_ORIGINS=https://academy-guineenne.org
FRONTEND_URL=https://academy-guineenne.org
ENFORCE_MFA=true
DEBUG=False
DATABASE_URL=...schoolflow_app...        # rôle restreint (NOBYPASSRLS)
DATABASE_URL_MIGRATIONS=...schoolflow... # rôle propriétaire, migrations uniquement
```

Sans nom de domaine, `<ip-avec-tirets>.sslip.io` (ex. `203-0-113-10.sslip.io`)
fonctionne avec Let's Encrypt. **Garder une copie de `.env.docker` hors du VPS**
(gestionnaire de mots de passe) : il n'existe nulle part ailleurs.

## Mise à jour courante

```bash
cd ~/gestion-scolaire-pro
sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml \
  exec -T postgres pg_dump -U schoolflow -d schoolflow -Fc > /tmp/predeploy.dump   # puis le ranger dans infra/backups/
./deploy/vps/deploy.sh
```

`deploy.sh` supprime aussi le cache de build Docker de plus de 7 jours
(il grossissait d'environ 14 Go par jour de déploiements). Il s'arrête en erreur si `/api/health/ready` (via le proxy commun, sur le vrai
domaine) ne répond pas `healthy`.

### Retour arrière

Avant chaque build, `deploy.sh` étiquette les images en service
`…:rollback-<sha>` (les 3 dernières versions sont gardées, `ROLLBACK_KEEP`
pour en changer). Le retour se fait sans reconstruire :

```bash
./deploy/vps/scripts/images-rollback.sh lister
./deploy/vps/scripts/images-rollback.sh restaurer <sha>
```

Au premier déploiement qui apporte ce mécanisme, c'est encore l'ancien
`deploy.sh` qui s'exécute : lancer d'abord `git pull --ff-only` puis
`images-rollback.sh preserver` à la main.

Le script contrôle que les trois images existent avant de toucher aux
services, puis que l'API répond `healthy` avec le bon `release_sha`. Il ne
défait aucune migration : si l'ancienne version n'est pas compatible avec le
schéma, l'API refuse de démarrer (`alembic downgrade` explicite, ou
restauration du dump pris avant le déploiement). Ne jamais lancer
`docker image prune -a` sur ce serveur : il efface aussi ces images. Si elles
manquent : `git checkout <sha>` puis les étapes build / up du script.

## Remise en route sur un nouveau VPS

1. Ubuntu à jour, Docker + plugin compose, `rclone`, `qrencode` ; pare-feu :
   `ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw enable`.
2. `git clone` du dépôt dans `~/gestion-scolaire-pro`, puis recréer
   `.env.docker` (copie de sauvegarde, ou à partir de `.env.docker.example` +
   la section ci-dessus) ; `chmod 600 .env.docker`.
3. Faire pointer le DNS du domaine (A/AAAA) vers le VPS.
4. Démarrer les données : `sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml up -d --wait postgres redis minio`.
5. Rôle restreint `schoolflow_app`, **avant** la base (le dump lui donne des droits : sans lui,
   la restauration s'arrête). Mot de passe : celui de `DATABASE_URL` dans `.env.docker`. Le
   mettre dans la variable `APP_PW` avec `read -rs APP_PW` (rien dans l'historique), puis :
   ```bash
   sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml \
     exec -T postgres psql -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow -v admin_role_name=schoolflow \
     -v app_role_password="$APP_PW" < infra/azure/sql/create_app_role.sql
   ```
6. **Restaurer la base** — voir ci-dessous —, puis **relancer la commande de l'étape 5** : elle retire
   les droits d'écriture que la restauration rend sur les tables protégées (journal d'audit de la plateforme).
7. `./deploy/vps/deploy.sh` (applique les migrations manquantes), puis **restaurer les fichiers
   déposés** — voir ci-dessous : la commande passe par l'API, qui doit être lancée. À faire avant de
   rouvrir le site : elle refuse un stockage qui contient déjà un fichier.
8. Sauvegardes distantes : `sudo ./deploy/vps/scripts/configurer-sauvegarde-b2.sh`
   (en réutilisant les **mêmes** clés de chiffrement si l'on veut relire
   les anciennes sauvegardes, voir ci-dessous), puis
   `sudo install -m 644 deploy/vps/schoolflow-offsite.cron /etc/cron.d/schoolflow-offsite`.
9. Emails : `sudo ./deploy/vps/scripts/configurer-smtp.sh` puis `./deploy/vps/deploy.sh`.
10. Surveillance : `sudo ./deploy/vps/scripts/surveillance.py --test-email`
    (vérifier la réception), puis
    `sudo install -m 644 deploy/vps/schoolflow-surveillance.cron /etc/cron.d/schoolflow-surveillance`.
    Destinataire : `ALERT_EMAIL` dans `.env.docker` (sinon `SMTP_USER`).
    Ne couvre pas l'arrêt complet du VPS : pour cela, un moniteur externe
    (ex. UptimeRobot) sur `https://$VPS_DOMAIN/api/health/ready`.

### Restaurer depuis Backblaze B2

Il faut : la clé d'application B2, le nom du bucket et les deux clés de
chiffrement (`password`, `password2`) conservées hors du VPS.

```bash
# remotes rclone avec les clés EXISTANTES (pas de nouvelles clés aléatoires)
sudo rclone config create distant b2 account=<keyID> key=<applicationKey> hard_delete=true --non-interactive
sudo rclone config create distant-crypt crypt remote="distant:<bucket>/schoolflow" \
  password=<password> password2=<password2> --obscure --non-interactive
sudo rclone ls distant-crypt:daily            # choisir le dump le plus récent
sudo rclone copy distant-crypt:daily/schoolflow-AAAAMMJJ.sql.gz /tmp/restore/
zcat /tmp/restore/schoolflow-AAAAMMJJ.sql.gz | sudo docker compose --env-file .env.docker \
  -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml exec -T postgres psql -v ON_ERROR_STOP=1 -U schoolflow -d schoolflow
```

Puis, une fois l'API lancée (étape 7), les fichiers déposés, sauvegardés à part (`distant-crypt:documents`, une archive par jour, 35 jours). Prendre celle
du même jour que la base. La commande contrôle toute l'archive avant d'écrire et refuse un stockage qui contient déjà des fichiers :

```bash
sudo rclone copy distant-crypt:documents/documents-AAAAMMJJ.tar /tmp/restore/
sudo docker compose --env-file .env.docker -f docker-compose.yml -f deploy/vps/docker-compose.vps.yml \
  exec -T api python -m scripts.documents_archive restore < /tmp/restore/documents-AAAAMMJJ.tar
```

Taper ces valeurs dans un terminal SSH (`rclone config` interactif évite
de les laisser dans l'historique du shell). Restaurer **avant** de créer de
nouvelles données ; vérifier ensuite `/api/health/ready` (`schema: up_to_date`).

> ⚠️ Cette commande restaure **dans la base de production**. Le dump recrée
> le schéma `public` : sur une base qui contient déjà des tables, `psql` sans
> `-v ON_ERROR_STOP=1` affiche des erreurs (« already exists ») et continue —
> le résultat est un mélange. En sinistre réel, repartir d'un volume
> PostgreSQL **vide** (ou `DROP SCHEMA public CASCADE` après accord), recréer
> d'abord le rôle `schoolflow_app` (`docs/POSTGRES_APP_ROLE.md`), puis
> restaurer avec `-v ON_ERROR_STOP=1`. Jamais pour un simple test : utiliser
> l'exercice ci-dessous.

Le jour de la reprise, la sauvegarde distante peut finir en « ÉCHEC » avec `immutable file modified` :
une copie du même jour existe déjà et n'est jamais écrasée. C'est voulu ; la sauvegarde du lendemain
porte un autre nom. L'alerte cesse quand le fichier local de ce jour est supprimé par la rotation (7 jours),
ou si on le retire à la main **après** avoir vérifié la copie distante.

### Exercice de restauration (sans toucher la production)

À faire **au moins une fois par trimestre**, et après tout changement de la
chaîne de sauvegarde :

```bash
sudo deploy/vps/scripts/exercice-restauration.sh                  # dernier dump sur B2
sudo deploy/vps/scripts/exercice-restauration.sh --comparer-prod  # + écarts avec la prod (lecture seule)
sudo deploy/vps/scripts/exercice-restauration.sh --date 20261102  # un dump précis
```

Le script récupère le dump **depuis B2** (déchiffrement rclone), le restaure
dans un PostgreSQL **jetable sans réseau**, recrée `schoolflow_app`
(NOBYPASSRLS) et contrôle : révision Alembic, tables et politiques RLS
(`ENABLE+FORCE` sur toute table à `tenant_id`), volumes, relations
orphelines, cohérence `paid_amount` / paiements, et la RLS **sous le rôle
restreint** (0 ligne sans contexte ; avec un établissement, ses lignes et
aucune d'un autre). Il mesure le RPO (âge du dump) et le RTO technique.
Rapport sans donnée personnelle : `/var/log/schoolflow-restore-drill/`.
Code retour 0 = restauration démontrée. Conserver les rapports : ils sont
la preuve demandée par `docs/audit/` (OPS-01).

## Contrôles utiles

```bash
curl -s https://$VPS_DOMAIN/api/health/ready     # status healthy, rls active, release_sha
sudo tail /var/log/schoolflow-offsite.log        # dernière copie B2
sudo tail /var/log/schoolflow-surveillance.log   # derniers contrôles (api, dump, distant, disque)
sudo rclone ls distant-crypt: | tail             # contenu distant (déchiffré)
```

## Images construites par la CI (depuis le 2026-12-18)

Le VPS ne construit plus ses images : `.github/workflows/publish-images.yml` les construit sur GitHub à chaque commit de `main`
(mêmes Dockerfiles et arguments) et les publie sur `ghcr.io`, étiquetées avec le SHA complet du commit. `deploy.sh` télécharge
celles du commit obtenu par `git pull`, puis les étiquette `gestion-scolaire-pro-{api,worker,frontend}:latest`.

- Attendre la fin de « Publish images » (≈ 5–10 min après la fusion) avant de déployer.
- Les deux paquets doivent être **publics** (réglage GitHub du paquet, une fois) : le VPS n'a aucun identifiant de registre.
- Retour arrière inchangé : `images-rollback.sh` conserve les images en service avant de les remplacer.
