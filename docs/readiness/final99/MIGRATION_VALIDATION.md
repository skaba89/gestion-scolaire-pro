# Validation des migrations — FINAL99 phase 3 (V06)

Date : 2026-12-15. Exécution réelle, sur une **copie jetable** de la base de recette
(données fictives). Ni la recette ni la production n'ont été modifiées.

## Migrations qualifiées

Écart entre la production / la recette (révision `20261213_0001`) et `main` (`d9d24f96`) :

| Révision | Objet | Réversible |
|---|---|---|
| `20261213_0002` | RLS : contexte d'établissement lu une fois par requête (5 tables) | oui |
| `20261214_0002` | valeur `CHECK` dans l'énumération `paymentmethod` | oui* |
| `20261214_0003` | relances automatiques : 2 tables (`payment_reminder_settings`, `payment_reminder_log`) | oui** |
| `20261214_0004` | montants `double precision` → `NUMERIC(14,2)` | oui |

\* le retour arrière échouerait si un paiement par chèque existe déjà : à vérifier avant tout retour.
\** le retour arrière supprime les deux tables, donc l'historique des relances.

Fichiers de migration identiques entre `main` et l'image utilisée (empreintes MD5 comparées).

## Résultats mesurés

Copie de la recette : 76 Mo, 7 219 factures, 7 195 paiements, 20 120 notes.

| Contrôle | Résultat |
|---|---|
| Montée `upgrade head` | **4,0 s** (3,3 à 4,0 s sur 3 essais) |
| Retour arrière `downgrade 20261213_0001` | **3,5 s** (3,5 à 3,6 s) |
| Totaux de 36 colonnes numériques (nombre + somme au centime) | **identiques** avant, après montée, après retour, après 2ᵉ montée |
| Montants financiers après montée | `NUMERIC(14,2)` sur `invoices`, `payments`, `fees` |
| RLS ENABLE + FORCE | 136 tables avant, **138 après** (les 2 nouvelles tables comprises), aucune perdue |
| Rôle applicatif NOBYPASSRLS | oui |
| **Droits du rôle applicatif sur les 2 nouvelles tables** | **ÉCHEC en recette** : aucun droit |

## Écart recette / production découvert

- La **production** a des droits par défaut (`ALTER DEFAULT PRIVILEGES` du propriétaire
  vers le rôle applicatif) : les nouvelles tables y seront accessibles automatiquement
  (vérifié en lecture seule).
- La **recette** n'en a pas : après migration, l'API et le worker de recette
  recevraient « permission denied » sur les relances automatiques.
- Corrigé le 2026-12-15 avec l'accord du propriétaire : mêmes droits par défaut posés en
  recette ; contrôle rejoué → PASS.

## Répétition réelle en recette (accord du propriétaire, 2026-12-15, 19 h 20 UTC)

Ordre exécuté : droits par défaut posés en recette, copie rejouée (PASS),
puis mise à jour de la recette de `3f5a0c98` vers `d9d24f96`.

| Étape | Mesure |
|---|---|
| Droits par défaut du propriétaire vers le rôle applicatif (comme en production) | posés ; contrôle sur copie : **PASS** (code 0) |
| Sauvegarde `pg_dump` avant mise à jour | 7,7 Mo en 2,0 s ; relisible (`pg_restore --list` : 145 tables de données) |
| Migrations `20261213_0001` → `20261214_0004` | **5,6 s** |
| Démarrage API + worker + interface jusqu'à la santé 200 | 14,9 s |
| **Coupure totale** (arrêt API/worker → santé 200) | **25,5 s** |
| Totaux de 36 colonnes numériques | identiques |
| Tables sans droit pour le rôle applicatif | aucune |
| RLS FORCE | 138 tables |
| Contrôles métier par l'API (8 rôles, reçu, isolation parent, refus 403 attendus) | **19/19** |

Limites :
- les images étaient construites à l'avance ; un déploiement qui les construit
  pendant l'arrêt serait plus long ;
- le retour arrière n'a pas été rejoué sur la recette elle-même (il l'a été 3 fois sur la copie).
  Le retour prévu est l'ancienne image plus `alembic downgrade 20261213_0001`, ou la restauration de la sauvegarde.

## Outil

`ovh-pending/lib/rehearse_migrations.sh` (appelé par `07_migration_dry_run.sh`) :
lit la base source par `pg_dump`, restaure dans un PostgreSQL éphémère borné
(1 CPU, 768 Mo), contrôle tout ce qui précède, supprime la copie. Code de sortie
0 = PASS, 1 = FAIL. Le résultat ci-dessus est `FAIL` à cause des droits de la recette,
ce qui est le comportement voulu.

## Non fait (et pourquoi)

- Copie de la **production** : contient des données réelles ; pas d'essai sans accord.
- Compatibilité de l'ancienne API avec le schéma `NUMERIC` : non testée ; la
  migration est documentée comme non rétrocompatible → API et worker arrêtés pendant
  la migration, puis démarrés en nouvelle version.
- Durée de coupure : mesurée en recette (25,5 s, ci-dessus).
  La base de production est nettement plus petite que la copie de recette (mesuré en
  lecture seule) : la migration devrait y être plus courte.
