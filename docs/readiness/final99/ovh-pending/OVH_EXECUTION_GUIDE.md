# Pack de préparation OVH (F19) — guide d'exécution

**Statut à la date de ce document (2026-12-15) : aucun des 15 scripts n'a été exécuté avec un accès VPS OVH réel.** Cette session (conteneur cloud éphémère, sans SSH/VPS) ne peut qu'écrire et tester la logique de ces scripts à vide ; elle ne peut pas les exécuter contre la production. Chaque opération qui nécessiterait un accès réel absent s'arrête d'elle-même en affichant `PENDING_OVH_ACCESS` et un code de sortie `3` (« non exécuté », jamais `0`), sans tenter la moindre connexion réseau.

Ce dossier **ne réimplémente aucune logique de déploiement** : chaque script n'est qu'un déclencheur, documenté et garde-fou, autour de l'outillage réel déjà présent dans `deploy/vps/` (`deploy.sh`, `scripts/images-rollback.sh`, `scripts/exercice-restauration.sh`, etc.) et de `deploy/vps/README.md`, qui reste la référence technique. Si ce README change, mettre ces scripts à jour en conséquence plutôt que de les laisser diverger.

## Pourquoi ce dossier existe

Le rapport `docs/readiness/final99/BACKUP_RESTORE_REPORT.md` (exercice du 14 décembre 2026) a identifié des opérations jamais exécutées pour de vrai, faute d'accès VPS depuis une session automatisée :
- restauration depuis la **vraie** sauvegarde distante Backblaze B2 (l'exercice du 14 décembre portait sur de la recette, pas sur B2),
- remise en route complète sur un serveur neuf, **jamais chronométrée**,
- performance mesurée sur le **vrai matériel** OVH (les chiffres existants viennent de la recette).

Ces trois lacunes, plus l'ensemble du cycle préflight → sauvegarde → migration → déploiement → contrôle → durcissement → retour arrière, sont couvertes ici, prêtes à être exécutées par un opérateur humain disposant de l'accès réel — jamais par un agent automatisé.

## Règles non négociables

- **Aucun secret dans ce dépôt.** Tout ce dont un script a besoin (hôte, utilisateur, clé SSH, SHA de rollback, identifiants de compte de test…) vient de variables d'environnement fournies par l'opérateur au moment de l'exécution, jamais écrites ici.
- **Rien ne s'exécute automatiquement.** Chaque script exige explicitement les variables d'accès ; sans elles, il s'arrête en `PENDING_OVH_ACCESS`, code de sortie `3` (un `0` signifie « exécuté et réussi », rien d'autre). Aucun de ces scripts n'est appelé depuis la CI ni depuis un déclencheur planifié.
- **Les opérations qui modifient un état réel** (migrations, déploiement, retour arrière, remise en route) exigent en plus `OVH_CONFIRM_DESTRUCTIVE=1` **et** l'argument `--yes-i-understand` sur la ligne de commande — les deux, décidés par l'opérateur humain pour cette exécution précise, jamais mémorisés.
- **14 (remise en route sur serveur neuf)** utilise des variables `OVH_DISPOSABLE_SSH_*` **distinctes** de `OVH_SSH_*` (production), justement pour qu'une erreur de copier-coller ne puisse pas viser la production par accident.
- **Aucun de ces scripts ne doit jamais tourner sur REC/recette en se faisant passer pour une exécution OVH réelle.** La différence entre « qualifié en recette » et « qualifié en production réelle » doit rester visible dans les rapports finaux (F20) — ne jamais fusionner les deux colonnes.
- Les preuves produites (`evidence/`) ne sont **jamais commises** (`.gitignore` du dossier) : elles peuvent contenir des informations opérationnelles réelles (domaine, versions, horodatages précis de la production).

## Prérequis communs

```bash
export OVH_SSH_HOST=<domaine ou IP du VPS de production>
export OVH_SSH_USER=<utilisateur SSH avec sudo>
export OVH_SSH_KEY_PATH=<chemin local vers la clé privée SSH>
```

Sans ces trois variables, **tout** script de ce dossier (sauf 14, qui a les siennes) s'arrête en `PENDING_OVH_ACCESS` sans rien tenter.

## Ordre d'exécution recommandé

| # | Script | Nature | Modifie un état réel ? |
|---:|---|---|:---:|
| 1 | `01_preflight_readonly.sh` | lecture seule | non |
| 2 | `02_dns_tls_verification.sh` | lecture seule | non |
| 3 | `03_inventory_capture.sh` | lecture seule | non |
| 4 | `04_predeploy_backup.sh` | écrit un dump (pas de modification de la prod elle-même) | non* |
| 5 | `05_backup_integrity_check.sh` | lecture seule | non |
| 6 | `06_remote_restore_drill.sh` | restaure dans un environnement jetable, jamais la prod | non* |
| 7 | `07_migration_dry_run.sh` | SQL simulé sur une copie jetable | non |
| 8 | `08_migration_apply_guarded.sh` | **oui** — applique les migrations en attente | **oui** |
| 9 | `09_release_candidate_deploy.sh` | **oui** — déploie une Release Candidate précise | **oui** |
| 10 | `10_post_deploy_smoke_test.sh` | lecture seule (hors balayage GET, créé aucune donnée) | non |
| 11 | `11_performance_baseline_vps.sh` | lecture seule, charge volontairement légère | non |
| 12 | `12_security_hardening_check.sh` | lecture seule | non |
| 13 | `13_rollback_drill.sh` | **oui** — retour arrière réel | **oui** |
| 14 | `14_fresh_server_bringup_timed.sh` | **oui**, mais sur un VPS jetable dédié uniquement | **oui** (jamais sur la prod) |
| 15 | `15_final_qualification.sh` | lecture seule — agrège les preuves des précédents | non |

\* Non destructif mais nécessite quand même l'accès réel pour produire une preuve authentique.

Enchaînement typique pour qualifier une Release Candidate avant un déploiement réel :
```
01 → 02 → 03 → 04 → 07 → (revue humaine du SQL simulé) → 09 → 10 → 11 → 12 → 15
```
Si un problème apparaît après le 9 : `13` (retour arrière), puis revérifier avec `10`.

`06` et `14` sont indépendants de ce déroulé de déploiement : ce sont des exercices de qualification (restauration réelle, remise en route chronométrée) à planifier séparément, hors fenêtre de déploiement, avec l'accord de l'opérateur.

## Autorisations à obtenir avant toute exécution réelle

- Accès SSH avec sudo au VPS de production (`OVH_SSH_HOST/USER/KEY_PATH`).
- Pour `06` : les clés B2 déjà détenues par l'opérateur (ne sont jamais redemandées ni régénérées par ce pack — voir `deploy/vps/README.md` § Restaurer depuis Backblaze B2).
- Pour `09`/`13` : accord explicite sur la fenêtre de déploiement/retour arrière (impact utilisateur réel).
- Pour `14` : un VPS OVH jetable séparé, dédié à l'essai, détruit après mesure.
- Pour `10` : un compte de test dédié (jamais un compte réel d'établissement) pour le balayage GET.

## Après exécution

Reporter les résultats (fait / PENDING_OVH_ACCESS / échec et pourquoi) dans `FINAL_MATURITY_SCORE.md` et `FINAL_GO_NO_GO.md`, avec relecture humaine avant toute mention de score ou de verdict — ces scripts ne calculent ni n'affirment aucun score ou verdict eux-mêmes.
