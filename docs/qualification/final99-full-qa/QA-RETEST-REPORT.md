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

# Rejeux — cycle 4 (2026-12-21, candidat c7ae45e6)

Candidat basculé sur main c7ae45e6 (#860 à #872). La migration `20261221_0001` a été appliquée par une étape séparée, avec le rôle propriétaire. Le candidat est revenu sain en 18 s.

| Anomalie | Rejeu | Résultat |
|---|---|---|
| V2-013 rejeu TOTP | compte fictif du candidat : code faux, bon code, même code (même jeton), même code (nouveau jeton MFA), puis MFA désactivé | refusé dans les deux cas de rejeu (accepté avant) |
| V2-017 pagination finances | `finance.py` complet | 19/19 ; 680 factures uniques (avant : 580) |
| V2-018 pagination transverse | 9 listes par pages de 7 | 0 doublon ; 4 listes vides dans la démo non mesurables (couvertes en CI) |
| V2-019 responsive | règle CSS injectée, 4 rôles d'administration | 16 → 4 pages rognées ; les 4 corrigées dans #871 (parcours E2E 34) |

Lot responsive (390×844, lecture seule) : 189 pages et 7 rôles. Les portails enseignant, parent et élève sont sans défaut (24/24). Seul l'espace administration est concerné (V2-019).

Statut QA_VERIFIED : toujours aucun. Il exige le rejeu sur la DEMO après promotion, et la promotion reste soumise à l'accord du propriétaire.
