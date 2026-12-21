# Travail restant — état au 2026-12-21 (cycle 2)

## Décisions du propriétaire (bloquantes)
| Id | Sujet | Options | Recommandation QA |
|---|---|---|---|
| V2-015 | IA de la DEMO hors service (amont de la passerelle) | remise en service par l’exploitant IA | avant le 26-12 |
| A5 | Promotion d'un candidat corrigé vers la DEMO | voir DEMO-DEPLOYMENT-RUNBOOK.md | après CI verte des 4 PR et requalification |
| V2-013 | Correctif MFA (rejeu TOTP), changement auth soumis à plan validé | dernier pas TOTP accepté mémorisé en base (nouvelle migration), mise à jour conditionnelle atomique | à valider |
| D-KPI-01 | Taux de réussite : par note (81,13 %) ou par élève (85,88 %) | — | par élève, cohérent avec admis / en difficulté |
| D-KPI-02 | « Encaissé » sur une période | cohorte des factures émises ou encaissements datés de la période | encaissements de la période, libellé explicite |
| D-KPI-03 | Abandon : DROPPED seul ou aussi WITHDRAWN | — | à définir par le métier |
| V2-009 | Semestres LMD absents des données de démonstration | ajout ciblé non destructif ou présentation sans ce module | ajout ciblé sur le candidat, puis accord |

## Lots non exécutés ou partiels
- Rôles institutionnels et plateforme hors Super Admin : aucun compte fictif.
- IA : trajet réel DEMO en échec (V2-015, service amont injoignable) ; règles locales vérifiées (7/7).
- Hors ligne / PWA, notifications et Mobile Money simulés, responsive mobile, performance
  (référence : FAIL dès 25 utilisateurs, campagne précédente).
- Balayage de demo-lycee, demo-universite et demo-formation ; rejeu des 3 pages de demo-college.
- Accessibilité : V2-010 (`<main>` imbriqués).
