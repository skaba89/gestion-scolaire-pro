# FINAL99 phase 3 — audit de reprise

Date : 2026-12-15, vers 19 h UTC. Constats exécutés, pas déclaratifs.
Les estimations de score sont marquées comme telles.

## GitHub

- `main` = `d9d24f96` (#802). Historique linéaire, règle `protect-main` active.
- Fusionnées le 15/12 : #782, #783 (style), #784 (pack OVH), #789 (export CSV des factures), #800 (tableau des chantiers), #802 (correctif du menu).
- 15 PR de la phase 2 ouvertes (#785 à #799, et #801). **Toutes sont en retard sur `main`.**
  - Vertes (6/6) : #785, #787, #790, #794, #795, #796, #797, #798, #799.
  - Rouges : #786, #788, #791, #792, #793. Le **seul** échec est le même test E2E,
    `08-early-warnings` : un clic sur le menu se fait pendant que la configuration
    se charge. La cause est corrigée dans `main` par #802 ; il faut mettre ces PR
    à jour avec `main`, puis relancer la CI.
  - #801 augmente le délai d'attente du test (60 s → 120 s). Elle est **devenue
    inutile** avec #802 (la cause est traitée) et contraire à la règle « ne pas
    augmenter les délais pour masquer un défaut ». Fermeture recommandée ; décision
    du propriétaire.
- CI de `main` : `7c93bbd5` rouge (même test) ; `d9d24f96` en cours au moment de l'audit.

## Local (hôte de travail = le VPS)

- 6 processeurs, 11 Gio de mémoire, **swap de 4 Gio pleine**. Disque à 75 % (25 Go libres),
  19 % des inodes utilisés. Docker 29.1, Node 22, Python 3.14 (Python 3.11 dans les images).
- Plusieurs worktrees de sessions passées existent ; aucune n'a été modifiée.

## OVH (lecture seule)

- Proxy commun Caddy ; plusieurs produits DSIG sur le même hôte.
- Gestion Scolaire Pro :
  - **production** : 7 conteneurs sains (API, worker, PostgreSQL, Redis, MinIO,
    interface, sauvegarde) ; révision Alembic `20261213_0001` ;
    `https://academy-guineenne.org/` répond 200 en 0,09 s et l'API 200 en 0,12 s ;
  - **recette** : conteneurs séparés (base, volumes et réseau distincts),
    révision `20261213_0001`, données fictives ;
  - **démonstration** : copie séparée, données fictives, accès privé.
- Mémoire observée : environ 2,9 Gio pour les trois environnements de Gestion Scolaire Pro.
  Avec la swap pleine, **toute campagne de charge doit être séquencée**
  et bornée (1 CPU, mémoire limitée) pour ne pas gêner les autres produits.
- Aucune modification n'a été faite sur la production ni sur la recette.
  Seul un conteneur de comparaison de la session précédente a été supprimé, sur la copie de démonstration.

## Risques critiques

1. **Mémoire de l'hôte** : swap pleine ; une charge supplémentaire peut ralentir tous les produits.
2. **Droits du rôle applicatif en recette** sur les tables créées par migration (voir
   `MIGRATION_VALIDATION.md`) : à corriger avant la répétition en recette.
3. **Pack OVH** (#784) : garde-fous insuffisants, corrigés dans la PR V03 :
   - « non exécuté » sortait avec le code 0 ;
   - 07 créait une copie dans le PostgreSQL de production ;
   - 06 restaurait sans confirmation ;
   - 15 comptait comme « fait » n'importe quel fichier, même la trace d'un échec.
4. **CI rouge** sur 5 PR de la phase 2 (cause unique, déjà corrigée dans `main`).
