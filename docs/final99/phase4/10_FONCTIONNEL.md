# 10 — Fonctionnel : paiements, messagerie, finance, supérieur, RH (P412–P418)

- **Date** : 2026-12-17. **SHA** : `main` `29dd5f1f` (code applicatif = RC3 `b4981d78` ; #824 ne touche qu'un test).

| Domaine | État | Type de preuve | Limite |
|---|---|---|---|
| Scolarité (inscription, notes, bulletins PDF, présences, devoirs, e-learning) | VERT | 70 parcours réels en REC | — |
| Enseignement supérieur LMD (UE, ECUE, compensation, rattrapage) | VERT | parcours 20 réel | règles à valider par un établissement |
| Finance scolaire (frais, factures, encaissements, annulation, reçus, exports, idempotence) | VERT | parcours 04, 15, 24–33 réels | conformité SYSCOHADA **non** validée par un expert |
| Mobile Money (Orange, Wave, CinetPay, PayTech) | ORANGE | **sandbox** uniquement | aucune transaction réelle (contrats opérateurs) |
| WhatsApp / SMS | ORANGE | **simulé** | aucun envoi réel autorisé |
| Badges (photo, classe, libellé Élève/Étudiant) | VERT | #822, #823, parcours 22 | photos des élèves de démo absentes |
| RH / paie | GRIS | non qualifié en phase 4 | validation métier requise |
| Anonymisation d'un élève sans compte (RGPD) | ORANGE | test `xfail` strict documenté (#799) | 3 décisions du propriétaire |

## Actions restantes
Contrats opérateurs et transaction réelle autorisée ; envoi de test autorisé ; décisions RGPD ; avis métier finance et RH.
