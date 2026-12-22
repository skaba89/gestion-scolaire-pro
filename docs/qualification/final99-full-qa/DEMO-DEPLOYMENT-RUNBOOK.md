# Promotion d'un candidat qualifié vers la DEMO

Procédure par cycle, applicable seulement **après accord explicite du propriétaire** (accord A5).
Elle ne touche jamais à la production et n'utilise pas `deploy/vps/deploy.sh`.

## Rappels
- DEMO : projet Compose dédié, réseau interne sans Internet, entrée unique en boucle locale
  (tunnel SSH), MFA désactivé et données fictives uniquement.
- Interdits : `seed_demo_presentation --reset`, suppression de volumes, nouveau port public,
  envoi réel (SMS, WhatsApp, e-mail, paiement).
- Le candidat est qualifié sur une copie de la base DEMO (voir QA-RETEST-REPORT.md).

## A. Pré-vol (lecture seule)
1. Projet `gsp-demo` : conteneurs, images et digests en cours (`docker inspect … .Image`), santé.
2. Hôte : charge < 4, mémoire disponible, swap, disque > 10 Go.
3. Production : conteneurs sains, à ne pas toucher (autre projet Compose).
4. Révision Alembic de la DEMO = tête du candidat (sinon : migration séparée, plan dédié).
5. Passerelle IA de la DEMO compatible avec l'API candidate : depuis #850, l'API en `dsig_only`
   appelle `POST /v1/chat/stream`. Vérifier que la route existe dans l'image `ia-gateway` utilisée
   (`python -c "from gateway.routers import chat; print([r.path for r in chat.router.routes])"`).
   Oubli constaté au cycle 5 (V2-020) : IA « indisponible » en 0,2 s après la promotion.

## B. Sauvegardes (avant toute modification)
1. `pg_dump -Fc` de la base DEMO dans le dossier `sauvegardes/` de la démo (droits 600).
2. Copie des objets MinIO du seau `schoolflow`, avec empreintes sha256.
3. Contrôle : restauration de la sauvegarde dans une base jetable et comparaison des agrégats
   (révision, politiques RLS, élèves, factures, montants, paiements, notes, présences, comptes).
   Mesuré le 2026-12-21 : sauvegarde 1,0 s, restauration 7,2 s, 9 agrégats identiques.

## C. Images
- Uniquement les images GHCR `gestion-scolaire-pro-{api,frontend}:<SHA complet>` publiées par
  la CI verte du commit. Noter les digests ; ré-étiqueter en `gsp-demo-*:<tag>`.
- L'étiquette précédente (ex. `rc6-da6f78b4`) est conservée pour le retour arrière.

## D. Bascule
1. `./dc.sh up -d --no-deps api worker frontend` avec la nouvelle étiquette (coupure ~20 s).
2. Vérifier que les conteneurs démarrés portent **les digests qualifiés**.
3. Santé : `/api/v1/health/`, `verif.sh` (tous les rôles), parcours en lecture seule.
4. IA : une question générale par l'API (flux SSE) doit renvoyer du texte, pas « indisponible ».

## E. Recette sur la DEMO réelle
Rejouer QA-RETEST-REPORT.md : Super Admin sur un établissement, indicateurs, attestations,
isolation, filtre de période. Tout échec : arrêt, retour arrière (DEMO-ROLLBACK-RUNBOOK.md),
anomalie rouverte (REOPENED).
