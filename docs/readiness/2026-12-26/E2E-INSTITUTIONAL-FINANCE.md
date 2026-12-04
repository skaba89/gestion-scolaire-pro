# Lot D — Scénario E2E institutionnel : confidentialité financière inter-établissements

## Objectif vérifiable

Démontrer dans la suite Playwright, avec **vraie API FastAPI et PostgreSQL en RLS NOBYPASSRLS**, qu'une facture de l'établissement fictif Université La Source (ULS) est **visible dans ULS et invisible depuis l'établissement témoin**, y compris lorsque son compte administratif force un `X-Tenant-ID` vers ULS.

Ce scénario complète les tests existants :
- `02-isolation-and-roles.spec.ts` : élèves et rôles.
- `04-fees-invoice-mobile-money.spec.ts` : factures et encaissements fictifs.
- `14-parent-cannot-self-pay.spec.ts` : interdiction des règlements inventés par un parent.
- `16-institutional-finance-tenant-isolation.spec.ts` : confidentialité des factures entre deux établissements.

## Conception

1. Charger un élève synthétique déjà créé par `scripts/ci/seed_e2e.py` (matricule `E2E-ROLE-ETU`).
2. Créer une facture fictive depuis le compte administrateur ULS ; **aucun paiement ou appel fournisseur**.
3. Vérifier qu'ULS voit effectivement la facture (contrôle positif, anti-faux PASS).
4. Vérifier qu'un administrateur du tenant témoin ne retrouve pas cette facture en filtrant par l'identifiant de l'élève.
5. Forcer `X-Tenant-ID: ULS` sur la requête du témoin : aucune facture ne doit apparaître.
6. Refuser toute consultation directe de la facture depuis le témoin.

## Critères d'acceptation

- Test Playwright `16-` vert sur la stack CI réelle, sans mock du backend.
- CI complète : six jobs verts, notamment E2E et PostgreSQL.
- Pas de vrai transfert, SMS, e-mail ou WhatsApp.
- Les exceptions 403/404 ou réponse 200 vide sont acceptables pour les listes selon le contrat existant ; une facture étrangère visible est toujours un échec.
- La récupération directe de l'ID étranger ne peut jamais renvoyer 200.
- Aucun changement des contrôles RLS, RBAC, du schéma ni des permissions.
- Pas d'identifiants, cookies, tokens ou données personnelles dans les artefacts publiés.

## Commande de recette isolée

Après montage de la stack jetable selon `docs/E2E_JOURNEYS.md`, exécuter :

```bash
npx playwright test -c playwright.journeys.config.ts 16-institutional-finance-tenant-isolation.spec.ts
```

L'exécution publique n'est pas considérée réussie jusqu'à ce que le rapport CI prouve le PASS. La PR doit rester en brouillon en cas d'échec, et le comportement de la route doit être inspecté avant de modifier la moindre règle financière ou de tenant.

## Préparation de la présentation du 26 décembre

Le rapport de ce test fournit **une preuve reproductible** de confidentialité financière entre écoles. Il ne prouve pas une conformité juridique ou un droit de déploiement national. Pour la démo, présenter uniquement les données synthétiques et jamais des jetons de connexion.
