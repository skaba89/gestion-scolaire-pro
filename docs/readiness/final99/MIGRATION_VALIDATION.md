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
- Action avant la répétition en recette (niveau 3, accord requis) : poser les mêmes
  droits par défaut en recette, ou un `GRANT` explicite sur les 2 tables, puis rejouer
  le contrôle.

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
- Durée de coupure réelle en recette : à mesurer lors de la répétition autorisée.
  La base de production est nettement plus petite que la copie de recette (mesuré en
  lecture seule) : la migration devrait y être plus courte.
