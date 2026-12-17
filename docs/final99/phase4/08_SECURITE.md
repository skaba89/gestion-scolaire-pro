# 08 — Sécurité multi-tenant (P424)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).
- **Environnement** : code de `main`, CI, recette.

| Contrôle | Résultat | Type | Preuve |
|---|---|---|---|
| RLS `FORCE` | 138 tables en recette, droits `rec_app` complets | réel | `journal.txt` des mises à jour REC du 17-12 |
| Anti-IDOR finance (factures, paiements, reçus, exports, annulation) | 10 parcours PASS (24 à 33) | réel | parcours REC RC2/RC3 |
| Isolation inscription / élève inter-tenant | parcours 02, 06, 16, 17 PASS | réel | idem |
| RBAC (export refusé à l'enseignant, parent sans auto-paiement) | PASS (14, 27 ; contrôles métier) | réel | idem |
| Limite de connexion | 5/min/IP effective (constatée lors du 1er essai RC3) | réel | journaux API REC 15:11–15:12 UTC |
| Onglet WhatsApp masqué aux rôles refusés | corrigé (#823) + tests | réel (Vitest) | #823 |
| Dépendances | Vite critique corrigée (#820) ; **2 alertes modérées** `semver` (ReDoS) dans des outils de build (Babel 6.3.1, racine 7.7.4), non servies au navigateur | lecture | Dependabot #1, #2 |

## Limites
Pas de test d'intrusion externe ; pas de relecture humaine signée ; XSS/CSRF non couverts par une campagne dédiée.

## Actions restantes
Mise à jour de `semver` (changement de dépendances : plan + accord) ; test d'intrusion par un tiers ; relecture humaine.
