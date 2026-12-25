# FINAL99 V3 — audit initial (P00), 25-12-2026 vers 06:20 UTC

Constats vérifiés le 25-12. Les informations historiques ont été revérifiées, ou sont signalées comme non revérifiées.

## État constaté

- **main** = `f93d1130` (#882). CI `51457356532` : les 6 contrôles sont verts (Backend, Backend Tests (PostgreSQL), Frontend, Browser Smoke, E2E Journeys, Security Scan). Suite PostgreSQL : 5 266 réussis, 1 ignoré (SQLite non applicable), 1 xfail documenté (lacune RGPD connue).
- **PR ouvertes** : aucune. #876 à #883 sont fusionnées.
- **Protection de branche** : main n'est **pas** protégée sur GitHub (API 404). La règle « 6/6 avant fusion » est appliquée par la procédure (train de fusion), pas par GitHub. Voir R-07.
- **Dépendances au 25-12** : aucune alerte HIGH ou CRITICAL.
  - npm : alerte MODERATE axios GHSA-26pv-57r2-4g6r.
  - pip-audit : alerte MODERATE Pillow CVE-2026-137940, sans version corrigée publiée.
  - Ni l'une ni l'autre ne bloque la CI.
- **DEMO** : `rc7-943b5d79`, gelée jusqu'au 26-12.
  - Les 8 services applicatifs sont sains.
  - **L'IA locale est arrêtée depuis le 22-12 à 14:10 UTC** (voir V2-022).
- **Production** : `93ada99b` (18-12), inchangée, hors périmètre.
- **VPS OVH, partagé avec d'autres applications** : 62 conteneurs, environ 4,2 Go de mémoire disponible, **swap plein** (4 Go sur 4), disque occupé à 84 % (16 Go libres).
- **Travaux concurrents** : des sessions DSIG, MineFleet et Kora tournent sur le même hôte. Aucune PR concurrente n'est ouverte sur ce dépôt.

## Chantiers

| Id | Priorité | État | Preuves | Risques | Dépendances | Branche / PR | Critère d'acceptation |
|---|---|---|---|---|---|---|---|
| P01 CI | P0 | Aucune PR en erreur ; main 6/6 | CI 51457356532 | nouvelles alertes publiées chaque jour | — | — | 0 contrôle rouge avant fusion |
| P02 MFA (V2-013) | P1 | Corrigé, prouvé en CI et sur le candidat ; MFA désactivée en DEMO | 133 tests d'authentification, de MFA et de sessions réussis sur main (voir le rapport sécurité) | clôture en DEMO impossible sans changer sa configuration | décision du propriétaire | — | critère du registre : QA_VERIFIED après la DEMO |
| P03 IA | P0 pour le jour J | **DEMO : modèle arrêté** ; Contabo refuse la clé de la DEMO (401) et n'a pas `/v1/chat/stream` (404) | sondes du 25-12 (rapport IA) | réponses rédigées indisponibles le jour J | décision du propriétaire | — | une réponse du modèle en moins de 30 s depuis la DEMO |
| P04 campagne 7 | P0 | En cours | `campagne-demo.sh c7-demo-rc7` | IA arrêtée | — | — | toutes les étapes PASS, 0 nouvelle anomalie |
| P05 répétition | P0 | Parcours écrit | `JOUR_J_PRESENTATION.md`, `JOUR_J_PLAN_SECOURS.md` | limite de 5 connexions par minute | P03, P04 | docs/final99-v3-jour-j | `verif-jour-j.sh` affiche PRÊT |
| P06 à P14 | P2 | Non exécutés dans cette vague (priorité à la DEMO) | — | — | après le 26-12 | — | voir `FINAL99_V3_GO_NO_GO.md` |
