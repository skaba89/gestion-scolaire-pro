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

## Charge HTTP en recette (accord du propriétaire, 2026-12-15, 19 h 25 à 20 h 05 UTC)

Recette en `d9d24f96` (4 processus API comme en production, pool de 5 + 10 connexions par
processus, soit 60 connexions ; données fictives). Outil `load_journeys.py` : chaque utilisateur virtuel a son propre
jeton et sa propre adresse ; pause de 0,2 à 0,6 s entre deux requêtes
(6,5 à 7,5 s pour les inscriptions et la facturation). C'est bien plus intense qu'un utilisateur réel.
Seuils d'arrêt automatique : erreurs > 1 %, p95 > 5 s, mémoire disponible < 1 Gio,
production lente 3 fois de suite.

| Palier | Erreurs | p95 (plage des 6 parcours) | Détail |
|---|---|---|---|
| 10 | 0 % | 162 à 415 ms | ≤ 1 s partout |
| 25 | 0 % | 419 à 633 ms ; exports/tableaux de bord 1 207 ms | ≤ 1 s sauf exports |
| 50 | 0 % | 963 à 1 254 ms ; exports 2 143 ms | objectif de 1 s **non tenu** (dépassé de peu) |
| 100 | 0 à 10,2 % | 1,8 s à 30 s | **arrêt automatique** : 4 parcours sur 6 au-delà des seuils |

- Cause à 100 : `QueuePool limit of size 5 overflow 10 reached` (1 873 fois dans les
  journaux de l'API). Les requêtes attendent une connexion à la base pendant 30 s, puis échouent.
  C'est la même cause que celle relevée dans #794.
- Comparaison avec la vague du 13/12 (même outil, recette en `11b5a1d4`) :
  le p95 dépassait 1 s dès 25 utilisateurs ; il le tient maintenant à 25, sauf pour les exports.
- Production surveillée pendant toute la campagne : 393 contrôles, tous 200, maximum 0,13 s.
  Mémoire disponible de l'hôte toujours ≥ 2,9 Gio.
- La recette a la **même configuration** que la production (4 processus, 60 connexions) :
  la production saturerait donc de la même façon sous une charge comparable. Cela reste une
  déduction, pas une mesure : aucun test de charge ne doit viser la production.

Pistes, à mesurer avant toute décision :
1. dimensionner le nombre de processus × la taille du pool, en restant sous `max_connections` ;
2. réduire la durée pendant laquelle une requête garde sa connexion (exports, tableaux de bord) ;
3. rejouer les paliers 50 et 100 après chaque changement.

### Essai de dimensionnement (accord du propriétaire, 2026-12-15, 20 h 22 UTC)

Réglage B : 4 processus × (10 + 10) = 80 connexions (A = configuration de production, 60).
Mêmes parcours, paliers 50 et 100 ; la recette a ensuite été remise en configuration A.

| Palier | A (60 connexions) | B (80 connexions) |
|---|---|---|
| 50 : erreurs | 0 % | 0 % |
| 50 : p95 hors exports | 0,96 à 1,25 s | 0,94 à 1,28 s |
| 50 : p95 exports | 2,14 s | 2,32 s |
| 100 : parcours au-delà des seuils | 4 sur 6 (jusqu'à 10,2 % d'erreurs) | **1 sur 6** (accès parents, 4,6 % d'erreurs) |
| 100 : p95 des autres parcours | 1,8 s à 30 s | 2,1 à 4,7 s |
| Saturations du pool dans les journaux | 1 873 | 325 |

Charge processeur relevée toutes les 5 s pendant B : API en moyenne 152 %, **maximum 307 %
pour un plafond de 3 CPU** ; PostgreSQL en moyenne 66 %, maximum 210 %. Production : 193
contrôles, tous 200, au plus 0,16 s. Mémoire disponible de l'hôte toujours ≥ 3,3 Gio.

Lecture :
- plus de connexions supprime la plupart des délais dépassés à 100, mais pas la lenteur ;
- à 100 utilisateurs, c'est le **processeur de l'API** qui plafonne ; un pool plus grand ne peut pas aller plus loin ;
- à 50 utilisateurs, B n'apporte rien : il n'est pas utile de changer la production pour ce palier ;
- la vraie marge est dans le coût de chaque requête, côté Python, en priorité sur
  les exports/tableaux de bord et les accès parents. Il faut le mesurer par profilage avant d'optimiser.

### Où part le temps de calcul (profilage, 2026-12-15, 21 h UTC)

- **Sans concurrence** (1 client, recette) : 22 ms pour `/auth/me/`, 35 à 90 ms pour les pages
  courantes, 162 ms pour l'export CSV des paiements. La lenteur à 50 utilisateurs vient donc de
  la file d'attente sur le processeur de l'API, pas d'une requête SQL lente.
- **py-spy** (échantillonnage externe, recette non modifiée, 10 utilisateurs, 12 041 échantillons) :
  - chargement de l'utilisateur à chaque requête (`_load_user_from_db` : ligne utilisateur
    puis rôles, sur une connexion séparée) : **18,5 %** ;
  - recherche de la route par FastAPI (parcours linéaire de 91 routeurs inclus) : **environ 16 %**
    en temps propre ;
  - pose du contexte RLS (`_set_rls_context`) : 8,6 %.
- **Banc de la recherche de route seule** (sans base, 300 appels par adresse) : 0,5 ms
  (`/auth/me/`) à 3,3 ms (`/parents/dashboard/`), 5,2 ms pour une adresse inconnue (404).
  Sous concurrence, ce coût s'ajoute à chaque requête.

### Coût en calcul par requête (mesuré, 2026-12-15, 21 h 30 UTC)

Compteur processeur du conteneur API (cgroup), 60 requêtes séquentielles par adresse,
recette au repos (bruit de fond déduit, environ 2 ms par requête) :

| Adresse | Temps de calcul API par requête |
|---|---|
| `/auth/me/` (presque rien à faire) | **20 ms** |
| pages courantes (listes, tableaux de bord, parents) | 33 à 64 ms |
| `/payments/export/` (CSV de 529 Ko) | 122 ms |

Les 20 ms de `/auth/me/` sont un **surcoût fixe** payé par chaque requête. Décomposition
mesurée sur banc (1 CPU, même image) :

| Poste | Coût par requête | Remède possible |
|---|---|---|
| 7 couches intermédiaires de type `BaseHTTPMiddleware` | 3,2 à 4,7 ms | réécriture en ASGI pur (même comportement) |
| recherche de route FastAPI 0.139 | 0,6 à 3,9 ms | gel du calcul de version : gain mesuré de **0,3 à 1 ms** seulement |
| authentification en base (utilisateur, rôles, établissement, contexte RLS) | 2,8 ms | regrouper utilisateur et rôles : environ 0,7 ms ; **écarté** (gain trop faible pour toucher à l'authentification) |

- Le surcoût est réparti, sans point chaud unique.
- Le profilage par échantillonnage surestimait la recherche de route : 9 % de temps propre pour
  `_get_routes_version` dans le profil, mais seulement 0,3 à 1 ms sur banc.
- La même fonction existe dans la dernière version de FastAPI (0.168.1, vérifié dans le paquet) :
  une mise à jour de FastAPI ne la corrigerait pas.
