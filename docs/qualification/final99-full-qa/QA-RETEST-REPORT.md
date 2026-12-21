# Rejeux — cycle 2 (2026-12-21)

| Anomalie | Rejeu | Où | Résultat |
|---|---|---|---|
| V2-001 deadlock CI | test de régression, 10 + 5 × module | PG 16 jetable, puis CI de main | vert ; fusionné (#854) |
| V2-004 / V2-005 attestations | tests unitaires (19) | PG jetable + CI | vert ; fusionné (#857) ; PDF à rejouer après promotion |
| V2-002 Super Admin | tests Vitest 30/30 ; navigateur 400→200 | local + candidat | en CI (#855) |
| V2-003 KPI élèves | 45 tests ; SQL 146 / 24 | PG jetable | en CI (#856) |
| V2-006…008 période | 54 tests backend + 208 Vitest | PG jetable | en CI (#858) |
| Gels comptable / direction | rejeu à froid | candidat | NON REPRODUIT (~2 s) |
| Connexion parent demo-primaire | rejeu | candidat | OK |
| 502 demo-college parent / élève | à rejouer | candidat | causés par l'exercice de bascule à 08:33–08:34 |

Statut QA_VERIFIED : aucun pour l'instant. Il exige le rejeu sur la DEMO après promotion d'un
candidat contenant les correctifs, promotion soumise à l'accord du propriétaire.
