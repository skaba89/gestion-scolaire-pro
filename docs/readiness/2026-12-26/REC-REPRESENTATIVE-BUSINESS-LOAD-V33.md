# V33 — Campagne de charge métier sur REC isolée (10, 25, 50 utilisateurs)

**État : PLAN, campagne NON EXÉCUTÉE.** Aucun résultat de performance n'est revendiqué par cette PR. Préparer uniquement sur une REC distincte, approuvée, peuplée de données fictives A+B et sans sortie vers fournisseurs réels.

## Barrières avant exécution

- V32 : confirmer l'hôte REC, sa séparation du VPS de production, la santé API/worker/Redis/PostgreSQL et l'absence de données personnelles ; conserver un snapshot jetable avant campagne.
- Verrouiller le SHA complet candidat, les digests d'images, la révision Alembic et l'identité de la base REC ; créer un jeu déterministe de deux écoles avec rôles enseignant, direction, parent et comptable.
- Firewall egress effectif (SMTP/SMS/WhatsApp/CinetPay/PayTech) avec **preuve sentinelle**, non un simple manifeste déclaratif ; n'utiliser que des transactions fictives manuelles.
- Une charge REST métier est différente des tests CLI `measure_loopback_http_load.py` sur `/health`. Ne pas réutiliser ces mesures comme résultats métiers.
- Tests avec données isolées et sans concurrence avec `pg_restore` ou rollback, ni aucun accès à la production.

## Matrice de charge

| Parcours | Rôle fictif | 10 | 25 | 50 | Contrôles fonctionnels après charge |
| --- | --- | --- | --- | --- | --- |
| Liste et fiche étudiants, école A/B | Administration | X | X | X | 0 accès étranger, compteurs cohérents |
| Inscriptions et transferts | Administration | X | X | X | Une inscription active par clé métier, aucun doublon |
| Notes et absences | Enseignant | X | X | X | Règles d'affectation, corrections et RLS |
| Consultation parent | Parent | X | X | X | Aucun élève étranger visible |
| Facturation manuelle fictive | Comptable | X | X | X | Unicité référence, idempotence, soldes corrects |
| Exports financiers | Comptable | X | X | X | CSV complet et aucune ligne inter-tenant |

Chaque cellule est **à réaliser**, pas PASS. Prévoir des clés d'idempotence uniques et un jeu de données remis à zéro entre paliers. Ne jamais tester de vraie initiation Mobile Money.

## Prérequis des scénarios

1. **Warm-up** hors métriques, puis 10 utilisateurs, 25 utilisateurs, 50 utilisateurs, au minimum 100 demandes par parcours et palier ; consigner durée effective et rythme.
2. Capturer p50, p95, p99, succès/4xx/5xx/429 et throughput **par parcours**, pas uniquement un total. Un 429 métier est un défaut de capacité pour la recette ; ne pas le dissimuler.
3. Enregistrer CPU, RAM, PostgreSQL locks, pool, pgbouncer éventuel, Redis et worker ARQ. Exclure les données élèves, secrets et tokens des journaux partagés.
4. Capturer l'intégrité avant/après sur chaque tenant (élèves, inscriptions, factures et montant encaissé), les anomalies de doublon et tous les refus inter-tenant.
5. Conserver les rapports bruts, la version de l'outil, le SHA candidat, l'identité REC, le timestamp UTC, les erreurs, le plan de retour arrière et la revue QA/DBA.

## Seuils de préqualification (à mesurer, NON ATTEINTS par défaut)

| Mesure | Cible de préqualification |
| --- | --- |
| Latence p95 | <= 1000 ms |
| Latence p99 | <= 2500 ms |
| Erreurs globales | <= 1 % |
| Cohérence des soldes et références | 0 anomalie |
| Fuite tenant A/B | 0 |
| Requête vers fournisseur réel | 0 |

Évaluer la charge **à chaque palier**. Une moyenne favorable ne compense jamais la dégradation d'un parcours financier. Les seuils de la CLI `evaluate_rec_performance.py` sont déclaratifs : son code ne charge pas l'application et ne vérifie pas la provenance. Joindre des traces authentiques et les contrôles de cohérence `check_rec_campaign_consistency.py` afin de comparer le même SHA entre reprise et charge.

## Décisions

**NO-GO** si REC indisponible, restaurée sur un SHA différent, sortie réseau non maîtrisée, RLS en échec, cas 429 excessif, p95/p99 non conformes ou divergence financière. La campagne et son acceptation par QA/DBA restent à exécuter. Ne pas déduire GO_DEMO, GO_PILOT ou GO_PRODUCTION d'un rapport de charge seul.
