# Exploitation et restauration · BLOCKED

Docker refuse la connexion à son socket. Le manifeste utilise des tags variables pour l’API et le frontend. SHA, digests, réseaux, healthchecks, journaux et révision installée inconnus. Le graphe statique des 104 révisions Alembic locales présente une tête 20261214_0004 et aucune référence parente manquante.

Deux archives locales au format PostgreSQL custom 1.15 ont livré 145 et 147 entrées TABLE DATA via pg_restore --list. Lecture par pg_restore --file=/dev/null réussie pour les deux, sans connexion à une base. La provenance, la fraîcheur et la restauration restent à prouver.

Avant toute livraison, identifier et sauvegarder le déploiement DEMO courant, restaurer dans une base jetable isolée, vérifier versions, volumes et agrégats, qualifier les images par digest et exercer le retour à la version et aux données sauvegardées dans cet environnement. Présenter le plan et obtenir la validation explicite. Aucun déploiement réalisé.
