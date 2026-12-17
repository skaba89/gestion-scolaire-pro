# 03 — Plan des 25 chantiers

- **Date** : 2026-12-17, vers 20 h 30 UTC. **SHA** : `main` `d270e3ec` (code = RC3 `b4981d78`). **Environnement** : VPS OVH mutualisé ; analyses statiques et tests ciblés en conteneur bridé (`--network none --cpus 1 --memory 1500m`, image `gsp-rec-api:b4981d78`).
- Exécution : 5 analyses parallèles par sous-agents en lecture seule (P504, P505, P506/507, P503/509/510, P514–519), corrections par le coordinateur dans des worktrees séparés (un chantier = une branche = une PR), un seul responsable des migrations (aucune migration ouverte à ce jour).

| Lot | Sujet | Fait le 17-12 | Preuve | Reste | Dépend de |
|---|---|---|---|---|---|
| P501 | Audit différentiel | oui | 01 | — | — |
| P502 | Qualité, tests ignorés, xfail | 2 skips analysés, 1 corrigé | #825 | xfail = P504 | P504 |
| P503 | Supply chain | analyse | A3 | rafraîchir le lockfile `semver` (plan), SBOM, figer les dépendances Python et les images | accord dépendances |
| P504 | Données des mineurs | options + plan | A1 | implémentation option B | D1–D11 |
| P505 | Sécurité | revue statique, 1 correctif | #829 ; rapport privé | F2–F4 (plans), essai F1 en recette, pentest externe | accord |
| P506 | PostgreSQL | analyse, 1 correctif | A2, #827 | index, cache, pool, bcrypt hors boucle | P508, plans |
| P507 | Exports asynchrones | inventaire | A2 | CSV/PDF au worker, expiration, purge `jobs` | plan |
| P508 | Campagne de charge | non exécutée | — | protocole A2 | **accord** (VPS mutualisé, swap pleine) |
| P509 | Qualité des données | analyse | A3 | CHECK, audit notes/présences/élèves, rapprochement `paid_amount` | décisions |
| P510 | BI | analyse | A3 | définitions des KPI, script de rapprochement en recette | décisions |
| P511 | Diagnostic IA | constat transmis | A5, 08 | aucune action GSP ; démo corrigée par la session IA | — |
| P512 | Passerelle IA | journaux sans e-mail | #826 | mode `dsig_only` fail-closed, DPIA | décision |
| P513 | Assistants métiers | constat | 08 | calculs financiers déterministes (outil SQL), pas de LLM pour les montants | P512 |
| P514 | Mobile Money | inventaire | A4 | remboursement, réconciliation multi-opérateurs, essai réel | contrats |
| P515 | WhatsApp/SMS | inventaire | A4 | opt-in, tests rollback et fermeture de session | décision |
| P516 | Finance/SYSCOHADA | inventaire | A4 | bourses, clôtures, états, SYSCOHADA absents | expert-comptable |
| P517 | RH/paie | inventaire | A4 | paie sans calcul ni PDF | règles sociales |
| P518 | Scolarité | inventaire | A4 | délibérations, diplômes absents ; E2E primaire/lycée | — |
| P519 | Services | inventaire | A4 | cantine, transport, internat absents | périmètre |
| P520 | Hors ligne | — | phase 4, 11 | tests réseau lent / changement d'utilisateur | P521 |
| P521 | Appareils réels | protocole (10) | — | Android le 18-12, iPhone | propriétaire |
| P522 | UI/UX | 1 correctif | #828 | 3 signalements non reproduits ; balayage par rôle | recette |
| P523 | PRA, supervision | alerte reçue | phase 4, 14 | MinIO depuis B2, alerte sur panne, CPU/RAM/certificats | accord |
| P524 | RC et production | état comparé | 01, 14 | RC4 = RC3 + PR fusionnées, 70 parcours, fenêtre | accord |
| P525 | Commercial | constat | 15, 16 | mentions légales, FAQ exacte, kit du 26-12 | informations DSIG |
