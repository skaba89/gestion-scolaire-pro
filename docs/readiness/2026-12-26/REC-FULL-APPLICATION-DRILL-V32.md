# V32 — Exercice de restauration applicative complète sur REC dédiée

**État : RUNBOOK DE QUALIFICATION, aucun exercice exécuté par cette modification.**
Date du plan : 6 décembre 2026. Candidat à figer : SHA complet de `main` après validation CI, **jamais** une branche flottante.

## Conditions d'entrée bloquantes

1. REC sur hôte/VM distinct du VPS de production, identifiant approuvé par le responsable d'exploitation et reçu de séparation des réseaux/volumes. L'absence de REC dédiée signifie **NO-GO**.
2. Environnements exclusivement synthétiques avec deux écoles A et B. Aucune copie de données nominatives de production.
3. SMTP, SMS, WhatsApp, PayTech, CinetPay désactivés et **interdits par firewall**, contrôlés par test sentinelle indépendant : une configuration `mock` dans un JSON n'est pas une preuve suffisante.
4. Capturer avant tout lancement l'espace disque, la RAM, les digests d'images, la révision Alembic et le SHA du candidat ; verrouiller l'URL de REC et interdire tout DNS production.
5. Consentement de l'exploitant REC pour création **de conteneurs/volumes éphémères uniquement**. Ne jamais utiliser un `docker compose down -v`, `DROP DATABASE` ou un `pg_restore --clean` sur une base existante. Pas de secrets, dumps, fichiers `.env` ni données élèves dans GitHub.

## Matrice de travaux parallèles avec responsabilités exclusives

| Lot | Responsable | Entrée | Preuve livrable |
| --- | --- | --- | --- |
| V32-A ISOLEMENT | Exploitation | REC dédiée confirmée | Inventaire expurgé hôte/réseaux/volumes et blocage egress réel |
| V32-B DONNÉES | DBA | PostgreSQL source **neuf** | Jeu fictif A+B, comptes et factures, agrégats initiaux indépendants |
| V32-C DUMP/RESTORE | DBA | PostgreSQL source A+B | `pg_dump -Fc` réussi, SHA256, `pg_restore` dans **seconde** instance PostgreSQL 16 neuve, preuve d'absence de destruction |
| V32-D RLS/FINANCE | QA sécurité | Base restaurée et rôle NOBYPASSRLS | 0 accès étranger, factures et paiements identiques source/cible, révision Alembic et FK |
| V32-E APPLICATION | QA métier | Base restaurée | API, Redis, worker ARQ, frontend et objets MinIO fictifs récupérés ; E2E écoles A+B |
| V32-F CHRONOMÉTRIE | Exploitation | Horodatages source et journaux distincts | RTO **application** depuis incident jusqu'au vrai parcours prêt ; RPO depuis dernier dump récupéré |
| V32-G ROLLBACK | Exploitation/QA | Copie REC jetable | Essai de retour arrière sur clone isolé, contrôle santé et intégrité des données |
| V32-H SIGNATURE | DBA/sécurité/produit | Toutes preuves | Dossier daté même SHA, GO/NO-GO humain, réserves attribuées |

## Séquence strictement ordonnée (barrières)

**G0** : V32-A + V32-B terminés et signés avant tout dump.  
**G1** : V32-C réussie avant V32-D, V32-E.  
**G2** : V32-D et V32-E exécutables en parallèle sur une **copie stable** ; ne pas modifier la même base pendant vérification.  
**G3** : V32-F collecte les vrais horodatages à chaque étape ; V32-G après instantané de la copie.  
**G4** : V32-H interdit la qualification si une preuve est absente, périmée ou basée sur un autre SHA.

## Contrats de mesure déjà présents

```bash
python3 scripts/readiness/check_c01a_restore_artifacts.py --manifest /chemin/prive/empreintes.json --directory /chemin/prive/artefacts
python3 scripts/readiness/verify_business_restore.py --evidence /chemin/prive/aggregats-anonymises.json
python3 scripts/readiness/measure_rec_recovery.py --timeline /chemin/prive/timeline.json
python3 scripts/readiness/check_rec_campaign_consistency.py --recovery-timeline /chemin/prive/timeline.json --performance-report /chemin/prive/performance.json
```

**Important :** ces commandes ne réalisent **aucun** `pg_dump` / `pg_restore` et leurs PASS sont déclaratifs. Ils doivent être accompagnés des journaux authentiques de PostgreSQL, d'une comparaison de ressources indépendantes et de captures sanitaires de la stack restaurée. Un simple benchmark HTTP `/health` ne représente pas une charge métier.

## Mesure métier V33 (séparée de la restauration)

Parcours à mesurer sur REC synthétique : inscriptions, consultation des élèves A/B, notes, absences, factures et exports, à 10, 25 puis 50 utilisateurs simultanés.
Capturer p50/p95/p99 et taux d'erreur **par parcours**, CPU/RAM, transactions Postgres, RLS et aucune double comptabilisation. Pour la préqualification existante : p95 <= 1000ms, p99 <= 2500ms, erreurs <= 1%. Aucune valeur n'est réputée atteinte avant campagne.

## Décision actuelle

- Restauration applicative complète sur REC : **BLOCKED** (preuves d'exécution indisponibles).
- Charge métier V33 : **BLOCKED**.
- GO_DEMO : **NO_GO** tant que les neuf preuves du registre institutionnel ne sont pas réunies et relues.
- GO_PRODUCTION : **distinct, non autorisé par ce dossier**.
