# Recette institutionnelle — confidentialité des inscriptions multi-tenant

## Objectif

Ajouter un contrôle Playwright autonome sur **vraie API FastAPI + PostgreSQL 16 avec RLS**, pour tester la frontière inter-établissements sur un étudiant et son inscription.

Ce scénario complète les parcours existants :
- `02-isolation-and-roles.spec.ts` : lecture/modification d'étudiants préexistants, séparation des rôles.
- `13-reenrollment-transfer-year.spec.ts` : réinscription, transfert de classe, changement d'année.
- `16-institutional-finance-tenant-isolation.spec.ts` : confidentialité des factures.
- `17-institutional-enrollment-tenant-boundary.spec.ts` : étudiant créé et inscrit, témoin exclu.

## Déroulement du test

1. Vérifier la présence d'une année active et d'une classe de cette année dans l'établissement fictif Université La Source.
2. Créer un nouvel étudiant fictif avec matricule unique.
3. Inscrire cet étudiant et récupérer le véritable ID de son inscription.
4. Confirmer que l'administrateur propriétaire voit l'étudiant **et** son inscription (contrôles positifs).
5. Confirmer que l'administrateur de l'établissement témoin ne peut lire la fiche étudiant ni retrouver cet étudiant par le moteur de recherche.
6. Refuser toute exposition de son inscription dans une liste filtrée par la classe d'ULS.
7. Tenter la lecture et la modification en forçant `X-Tenant-ID` vers ULS depuis le témoin : refus 404.
8. Vérifier que le prénom original est conservé après ces tentatives.

## Conditions d'acceptation

- Test Playwright `17-` vert sur la stack CI réelle, sans mock.
- Six jobs CI verts, y compris Backend PostgreSQL et E2E Journeys.
- Aucun changement des API, de RBAC/RLS, du schéma, des migrations ni des dépendances.
- Aucun envoi de notification externe, paiement ou donnée véritable.
- L'absence de fuite ne doit jamais être considérée PASS si l'étudiant n'a pas d'abord été créé et visible pour son propriétaire.

## Exécution

Après le seed des comptes sur environnement jetable selon `docs/E2E_JOURNEYS.md` :

```bash
npx playwright test -c playwright.journeys.config.ts 17-institutional-enrollment-tenant-boundary.spec.ts
```

La PR peut être fusionnée seulement après validation de la CI et revue des résultats. Ces tests prouvent une isolation ciblée ; ils ne constituent pas une homologation complète du SaaS ni un déploiement.
