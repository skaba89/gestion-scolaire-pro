# GSP — Préqualification REC en lecture seule avant décision GO/NO-GO

## Périmètre et interdictions

Ce dossier s'applique à un environnement **REC distinct du VPS de production**.
L'absence de REC dédiée est un **NO_GO** pour toute opération de qualification.
Aucun déploiement, migration, nettoyage Docker, reconfiguration, envoi réel,
`pg_dump` ou restauration sur une base de production.

La démonstration du 26 décembre utilise des **données synthétiques**.
Ne jamais copier les données personnelles de production dans REC, un rapport
GitHub ou un dossier de présentation. Ne jamais coller les variables `.env`,
des logs contenant des tokens ou des URL de connexion.

## Chaîne de vérification

### G0 — Source et code candidat

- Capturer le SHA complet candidat : `git rev-parse HEAD`.
- Capturer l'état local : `git status --short` (sans publier les chemins secrets).
- Contrôler que six jobs CI ont réussi **sur ce même SHA**, pas seulement sur une
  PR ou une ancienne exécution ; archiver les URL des jobs et leur conclusion.
- Vérifier l'absence de PR P0 ouverte touchant les fonctionnalités présentées.

### G1 — Ressources de REC, sans modification

Dans une session dédiée REC uniquement, après contrôle de l'hôte :

```bash
uname -a
df -h /
free -h
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
docker system df
```

Pas de `docker system prune`, `compose down` ou `up --build`.
Réunir les dates, ressources disponibles, état et digests d'images sans
publier les configurations contenant des secrets.

### G2 — Santé et périmètre REC

- Contrôler `/api/health` et `/api/health/ready` uniquement sur le
  domaine **REC explicitement validé**, jamais en supposant qu'un domaine
  de production appartient à REC.
- Comparer `release_sha`, révision Alembic attendue et images au SHA candidat.
- Vérifier que les services nécessaires répondent : API, web, PostgreSQL,
  Redis, worker et stockage objet, sans inclure les secrets.
- Vérifier les attestations d'isolation des réseaux et la configuration
  **mock** de SMTP, SMS, WhatsApp et Mobile Money ; une simple déclaration
  JSON ne constitue pas un test de pare-feu.

### G3 — Qualification métier et sécurité

- Deux établissements fictifs présents et distincts, avec comptes à rôles
  limités. Aucun vrai élève, parent ou enseignant.
- Exécuter E2E inscription, classe, enseignant, parent, notes, absences et
  finance simulée.
- Rejouer l'interdiction cross-tenant avec PostgreSQL 16 et
  `schoolflow_app` NOBYPASSRLS : réponse 403/404 et zéro fuite inter-tenant.
- Contrôler les erreurs frontend/backend et les sorties réseau réelles
  via observabilité REC.

### G4 — Restauration et plan de retour arrière

- Réaliser **sur des conteneurs PostgreSQL jetables sans réseau** le cycle
  source synthétique → dump → restore → exports source/restauré indépendants,
  avec preuves de rôle restreint et rapprochement financier.
- Mesurer réellement RTO/RPO ; distinguer RTO SQL et RTO applicatif complet.
- Vérifier les empreintes des journaux **en complément** des preuves métier.
- Tester le rollback de REC sans toucher la production.

### G5 — Validation institutionnelle

- Exécuter le scénario du 26 décembre sur le SHA candidat, avec horodatages
  UTC, captures expurgées et durée 20 minutes + 10 minutes de questions.
- Enregistrer les neuf preuves du `EVIDENCE-MATRIX.md`, fraîches de moins
  de 72h, puis exécuter `scripts/readiness/evaluate_demo_gate.py`.
- Une décision `GO_DEMO` porte **uniquement** sur la démo isolée.
  `GO_PILOT` et `GO_PRODUCTION` requièrent une autorisation distincte.

## Registre de qualification à renseigner (aucun PASS prérempli)

| Contrôle | Statut initial | SHA / preuve vérifiable | Responsable |
|---|---|---|---|
| G0 CI six jobs sur SHA | BLOCKED | À collecter | QA |
| G1 ressources REC | BLOCKED | À collecter | Exploitation |
| G2 santé, versions, mocks | BLOCKED | À collecter | Exploitation |
| G3 métier, RLS et E2E | BLOCKED | À collecter | QA / Sécurité |
| G4 restauration et rollback | BLOCKED | À collecter | DBA |
| G5 répétition et GO_DEMO | BLOCKED | À collecter | Produit |

**Décision par défaut : NO_GO.** Documenter toute réserve, son responsable,
sa date et le lien de preuve. Ne jamais transformer l'absence de preuve en PASS.

## Date de pilotage

- 23 décembre : répétition générale et vérifications.
- 24 décembre : gel du candidat après revue et preuves.
- 25 décembre : répétition finale sur le même SHA, sans changement non qualifié.
- 26 décembre : présentation institutionnelle si GO_DEMO explicite.
