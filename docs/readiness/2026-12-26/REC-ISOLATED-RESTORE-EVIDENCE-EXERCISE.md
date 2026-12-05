# Exercice opérationnel REC — restauration et preuve de continuité

**Document de préparation uniquement — aucune restauration exécutée par cette PR.**

## Prérequis impératifs

- REC doit être un environnement distinct de la production et n'utiliser que
  des données synthétiques ; l'absence de REC dédiée est un blocage.
- PostgreSQL source et restauré sur des conteneurs **jetables distincts**,
  restauration isolée du réseau, rôles séparés (migrateur vs `schoolflow_app`).
- Aucun accès en écriture au VPS de production, aucun `down -v`, `DROP`,
  migration ou purge sur les services existants.
- Ne pas archiver les dumps SQL, identifiants, fichiers .env ou données d'élèves dans GitHub.

## Matrice de preuves à collecter (BLOCKED par défaut)

| ID | Validation | Élément de preuve réel | Statut |
|---|---|---|---|
| REC-01 | SHA et images correspondent à la REC | SHA Git et digests d'images | BLOCKED |
| REC-02 | Séparation effective REC/production | Inventaire réseaux/volumes expurgé | BLOCKED |
| REC-03 | Source synthétique peuplée (écoles A et B) | Compteurs avant dump | BLOCKED |
| REC-04 | Dump PostgreSQL réel réussit | Code retour, UTC et SHA-256 journal | BLOCKED |
| REC-05 | Restore dans instance distincte et jetable | Code retour, UTC et SHA-256 journal | BLOCKED |
| REC-06 | Alembic et contraintes cohérentes | Révision + contrôles FK | BLOCKED |
| REC-07 | RLS avec `schoolflow_app` NOBYPASSRLS | Journaux requêtes accès autorisé/refusé | BLOCKED |
| REC-08 | Identité des agrégats source/restauré | Rapport `verify_business_restore.py` | BLOCKED |
| REC-09 | Facturation/encaissements conformes | Écarts 0 après restauration | BLOCKED |
| REC-10 | RTO technique et applicatif mesurés | Horodatages source + métriques | BLOCKED |
| REC-11 | RPO de la sauvegarde mesuré | UTC backup et point de restauration | BLOCKED |
| REC-12 | Retour arrière de REC démontré | Captures expurgées et contrôle santé | BLOCKED |

## Exécution contrôlée, sans commandes destructives prématurées

**G1 — identification.** Confirmer manuellement l'identifiant du serveur REC,
l'espace disque/mémoire, le commit et les versions PostgreSQL / Alembic.
Ne pas présumer que `academy-guineenne.org` est une REC : il est décrit comme
domaine de production par `deploy/vps/README.md`.

**G2 — preuve source.** Initialiser un jeu synthétique dans un nouveau
PostgreSQL de test (commande exacte à valider selon l'image et le schéma).
Exporter indépendamment les agrégats de A et B sous `schoolflow_app`,
en conservant les résultats RLS de refus inter-établissements.

**G3 — sauvegarde/restauration.** Chronométrer un `pg_dump` réel suivi
d'un `pg_restore` dans une *autre* base jetable vide et sans réseau.
Capturer les codes retour, les horodatages et journaux sans secrets.
Ne jamais utiliser la commande de restauration de production pour ce test.

**G4 — vérification.** Rejouer les agrégats sous rôle restreint,
calculer les SHA-256 des quatre artefacts et exécuter :

```bash
python3 scripts/readiness/check_c01a_restore_artifacts.py --manifest /chemin/prive/empreintes.json --directory /chemin/prive/artefacts
python3 scripts/readiness/verify_business_restore.py --evidence /chemin/prive/aggregats-anonymises.json
```

Les résultats `MATCH_DECLARATIVE` et `PASS` établissent seulement la
cohérence des fichiers fournis, **pas** la réalité de l'exécution :
les logs indépendants, l'identité de la base et la revue DBA restent requis.

**G5 — qualification.** Calculer RTO depuis le début de la reprise
jusqu'au service fonctionnel (distinct de RTO SQL), mesurer le RPO
sur les horodatages réels, puis faire signer le dossier par DBA,
sécurité et responsable produit. Toute valeur manquante vaut BLOCKED.

## Sortie de l'exercice

Ne basculer le gate `business_restore` de `BLOCKED` à `PASS`
qu'après traces authentiques, comparaison des deux écoles,
refus RLS prouvé et acceptation humaine. Ne pas inférer un GO_PRODUCTION
du résultat de cet exercice.
