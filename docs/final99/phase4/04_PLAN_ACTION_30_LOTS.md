# 04 — Plan d'action des 30 lots (P401 à P430)

- **Date** : 2026-12-17. **SHA** : `main` `9f09d9b0`.
- Priorités de la mission : P0 avant le 26-12, P1 importants, P2 différenciation.
- « Accord » = opération qui exige l'autorisation explicite du propriétaire (VPS, recette, production, envoi réel,
  transaction, dépense, décision métier). Ces lots sont préparés mais **non exécutés** sans cet accord.

| Lot | Objet | Prio | Dépend de | Parallélisable | Exécution | Accord requis |
|---|---|---|---|---|---|---|
| P401 | Corriger #819 (audit V30) | P0 | #820 | oui | relance CI faite ; actualisation des preuves | — |
| P402 | Corriger #817 (RC) | P0 | #820, choix du SHA | après #820 | agent principal | fusion |
| P403 | Corriger #816 (doc, Privacy) | P0 | #820 | oui | sous-agent | fusion ; mentions légales (humain) |
| P404 | Finaliser #799 (RGPD) | P0 | #820 | oui | sous-agent | RLS / migration / finance |
| P405 | Finaliser #792 (0 erreur TS) | P0 | #820 | oui | sous-agent | fusion |
| P406 | Autres PR rouges (Vite) | P0 | — | — | #820 | fusion |
| P407 | Inventaire VPS | P0 | — | oui | fait en lecture seule (`05_AUDIT_VPS_OVH.md`) | nettoyage disque |
| P408 | Qualification REC | P0 | P402 | non | — | **oui** (modifie la recette) |
| P409 | RC reproductible, SBOM, scan, versions figées | P0 | P402 | partiel | SBOM et scan hors VPS possibles | dépendances (figer) |
| P410 | Optimisation PostgreSQL | P1 | P408 | non | analyse sur REC | charge sur REC |
| P411 | Tests de charge 10→500 | P1 | P408, P410 | non | — | **oui** (VPS mutualisé, swap pleine) |
| P412 | Exports asynchrones | P1 | — | oui | à planifier | nouvel endpoint (plan + OK) |
| P413 | Mobile Money | P2 | contrats | — | bac à sable seulement | **oui** (transaction réelle) |
| P414 | WhatsApp / SMS | P1 | — | — | simulé | **oui** (envoi réel) |
| P415 | Finance scolaire, SYSCOHADA | P2 | — | — | audit | validation métier |
| P416 | Enseignement supérieur | P2 | — | — | audit existant (#791) | règles académiques |
| P417 | RH / paie | P2 | — | — | audit | validation métier |
| P418 | Services complémentaires | P2 | — | — | audit | besoins commerciaux |
| P419 | Hors ligne Enterprise | P1 | — | oui | scénarios Playwright | — |
| P420 | Qualification mobile | P1 | — | oui | émulation ; appareils réels à fournir | appareils |
| P421 | Data engineering | P2 | P404 | — | — | — |
| P422 | Passerelle IA DSIG | P2 | DPIA | — | — | DPIA |
| P423 | Tableaux de bord BI | P2 | — | — | — | — |
| P424 | Sécurité multi-tenant | P0 | — | oui | prolonger #790 (XSS, CSRF, secrets non couverts) | — |
| P425 | Protection des données | P0 | P404 | — | — | validation juridique (Guinée) |
| P426 | Sauvegardes et PRA | P0 | — | — | — | **oui** (restauration B2 isolée) |
| P427 | Supervision | P1 | — | — | — | canal d'alerte autorisé |
| P428 | UI/UX premium | P1 | — | oui | balayage des menus (07) | — |
| P429 | Benchmark concurrentiel | P1 | — | oui | sous-agent (recherche web) | — |
| P430 | Préparation commerciale | P1 | P403, P429 | après | — | offres et prix (décision) |

## Vague lancée le 2026-12-17

En parallèle, dans des worktrees séparés et sans fichiers communs : P405 (#792), P404 (#799), P403 (#816), badges
(photo et classe), P429 (benchmark). L'agent principal traite P406 (#820), P401, P407 et le balayage E2E de la démo.
Le seul responsable des migrations Alembic est l'agent principal ; aucun sous-agent n'est autorisé à en créer.
