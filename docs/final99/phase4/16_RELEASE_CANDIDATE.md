# 16 — Release candidate

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| RC | SHA | Contenu ajouté | Qualification REC |
|---|---|---|---|
| RC2 | `6c5c5386` | #820, #792, #816, #822, #799 | 17-12 : coupure 34 s, 20/20, **70/70** (06) |
| **RC3 (retenue)** | `b4981d78` | + #823 (WhatsApp masqué aux rôles refusés, abonnements push sans établissement, libellé Élève/Étudiant) | 17-12 : coupure 20,6 s, aucune migration, totaux identiques, RLS 138, **20/20**, **69/70 + 1 rejoué PASS** |
| (main) | `29dd5f1f` | + #824 (test seulement) | code identique à RC3 |

- Schéma : `20261214_0004` (une seule tête). Production : `42cd75e9` / `20261213_0001` → la mise en production appliquera les migrations jusqu'à `20261214_0004` (NUMERIC, `backward_compatible=False` : courte interruption).
- Étiquette `rc-2026-12-17-3` **non créée** (accord requis).
- Retour arrière REC : `REC_SHA=6c5c5386` ou `pg_restore` de `~/gsp-rec/sauvegardes/predeploy-20261217T151106Z.dump`.

## Actions restantes
Accord explicite pour la production (fenêtre, sauvegarde, images de retour arrière `images-rollback.sh preserver`).
