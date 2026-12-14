# Vague REC du 14 décembre 2026 — contexte RLS lu une fois par requête

Candidat : `42cd75e9` (version de la REC et de la production) et migration `20261213_0002` (PR #759, brouillon).
Données fictives. **Relecteur : _à renseigner_.**

## Résultat

- **Dans PostgreSQL, le gain est démontré** : les calculs sur une table entière sont 2,4 à 4 fois plus rapides.
- **Pour l'utilisateur, il ne l'est pas** : la charge HTTP est non concluante.
- **L'objectif de p95 ≤ 1 000 ms reste non atteint**, dès 25 utilisateurs pour les exports et à 50 pour les autres parcours mesurés. NO-GO performance maintenu.

## 1. Mesure SQL

PostgreSQL 16 jetable, deux établissements, rôle `NOBYPASSRLS`, 20 séries alternées de 10 exécutions. Seule la
politique change, par la vraie migration. Temps de planification et d'exécution, médiane en ms :

| Requête | Avant | Après | Même résultat |
|---|---:|---:|---|
| Statistiques de présence (60 360 lignes) | 77,0 | 21,1 | oui |
| Comptage des notes (20 120) | 23,2 | 5,8 | oui |
| Totaux des factures (5 030) | 6,4 | 2,0 | oui |
| Total des paiements (5 030) | 5,9 | 1,8 | oui |
| Comptage des élèves (1 006) | 1,3 | 0,55 | oui |
| Un élève par identifiant | 0,30 | 0,31 | oui |
| 50 notes récentes | 0,29 | 0,32 | non comparé |
| 50 présences avec l'élève | 8,2 | 7,0 | non comparé |

## 2. Charge HTTP sur la REC

Quatre passages : avant 1, après 1, après 2, avant 2. Même image et même index partout, API en priorité processeur
basse. 53 263 requêtes, 0 erreur ; après chaque passage, 0 écart comptable et 0 paiement rattaché à un autre
établissement. p95 en ms :

| Parcours | Utilisateurs | Avant 1 | Avant 2 | Après 1 | Après 2 |
|---|---:|---:|---:|---:|---:|
| Dossiers élèves | 25 | 831 † | 619 | 675 | 862 |
| Notes et présences | 25 | 922 † | 569 † | 562 † | 1074 † |
| Portail parent | 25 | 982 † | 726 | 1491 † | 1270 † |
| Facturation | 25 | 752 † | 754 | 759 † | 976 † |
| Exports et tableaux de bord | 25 | 1452 | 1620 | 1504 | 2394 † |
| Dossiers élèves | 50 | 1508 | 1628 | 1250 | 2133 † |
| Notes et présences | 50 | 1222 † | 1557 † | 1632 † | 1787 † |
| Portail parent | 50 | 1472 | 1732 | 2260 † | 1752 † |
| Facturation | 50 | 1212 | 1876 | 1164 | 1999 |
| Exports et tableaux de bord | 50 | 3416 | 4476 | 2658 | 3812 † |

† Mesure invalide selon l'outil : 20 sur 40. Deux causes :

1. **Hôte occupé** par d'autres services, au-delà du seuil de l'outil. Le VPS est partagé.
2. **Listes vides** sur les huit mesures « Notes et présences ». Depuis #744, un enseignant ne voit que ses
   classes, et le compte enseignant de la REC n'en a aucune. Le parcours le plus concerné n'a donc pas été mesuré.

Les mesures valides ne permettent pas de conclure : pour la facturation à 50 utilisateurs, les deux passages « avant »
donnent 1 212 et 1 876 ms.

Ces chiffres ne se comparent pas à ceux du 13 décembre : version, priorité processeur et occupation de l'hôte diffèrent.

Une première campagne, le 13 décembre, a été interrompue pendant le premier passage et n'est pas retenue.

## 3. Contrôles exigés par le plan

| Contrôle | Résultat |
|---|---|
| Matrice d'isolation, ancienne et nouvelle forme | 29 tests réussis |
| Suite complète PostgreSQL (avant mise à jour avec `main`) | 4 809 réussis, 1 ignoré |
| Isolation, rôles, finance, migrations sur `42cd75e9` | 1 433 réussis |
| Aller-retour de la migration sur la REC | politiques d'origine restaurées à l'identique |
| Équivalence après `pg_dump` et `pg_restore` | 136 politiques identiques, RLS forcée sur les cinq tables |
| Charge avant et après | **non concluante** |

## 4. Reste à faire

1. Affecter des classes au compte enseignant fictif de la REC, dans la graine de charge.
2. Refaire la campagne sur un hôte calme ou dédié.
3. Relecture humaine de la migration RLS avant toute fusion de #759.

La REC a été remise en `42cd75e9`, schéma `20261213_0001`. Cette vague n'a rien déployé en production.
