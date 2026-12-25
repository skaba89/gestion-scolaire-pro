# FINAL99 V3 — rapport QA (campagne 7, 25-12-2026)

Cible : DEMO `rc7-943b5d79`, en lecture seule (hors connexions). Un seul navigateur tourne à la fois, avec une pause de 65 s avant chaque contrôle navigateur (limite de 5 connexions par minute). Les preuves sont privées et restent hors dépôt.

| Contrôle | Campagne 6 (22 et 23-12) | Campagne 7 (25-12) |
|---|---|---|
| Isolation entre établissements | 13 PASS | 13 PASS |
| V2-002 Super Admin (4 rôles) | 55 × 200 | 55 × 200 |
| V2-003 KPI admissions | 146 / 24 / 170 | 146 / 24 / 170 |
| V2-006/007 périodes | 422 ×4, null ×3 | 422 ×4, null ×3 |
| V2-008 jour de fin inclus | PASS | PASS |
| V2-017/018 pagination (9 listes) | 0 échec | 0 échec |
| V2-004 attestations PDF | 3/3 | 3/3 |
| IA (2 questions) | PASS | FAIL, puis PASS après relance (V2-022) |
| Balayage groupe scolaire | 411 contrôles, 8 rôles, 0 défaut | 411 contrôles, 8 rôles, 0 défaut |
| Balayage université | 402 contrôles, 7 rôles, 0 défaut | 402 contrôles, 7 rôles, 0 défaut |

- Les volumes sont identiques d'une campagne à l'autre : aucun contrôle n'est additionné deux fois.
- V2-019 (165 pages mobiles) n'a pas été rejouée dans la campagne 7. Le dernier passage date du 22-12 : PASS.
- **Nouvelle anomalie : V2-022 (P1).** Le moteur IA de la DEMO était arrêté. Il a été relancé avec l'accord du propriétaire, et le contrôle a été rejoué avec succès. Voir le registre.
- **Répétition du jour J.** Les 8 rôles se connectent. Une page enseignant a dépassé 30 s pendant une saturation de l'hôte par un autre projet (voir R-01).
