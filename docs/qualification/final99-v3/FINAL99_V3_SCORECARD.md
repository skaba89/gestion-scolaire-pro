# FINAL99 V3 — grille de score (25-12-2026)

**Règle de notation.** Chaque point attribué repose sur une preuve citée. Un périmètre non testé dans cette vague ne reçoit pas tous ses points.

| Domaine | Max | Initial (P00, 06:20) | Final | Preuves | Ce qui retient des points |
|---|---|---|---|---|---|
| Fonctionnalités scolaires et universitaires | 20 | 16 | 16 | balayages des campagnes 6 et 7 : groupe scolaire 411 contrôles (8 rôles), université 402 contrôles (7 rôles), 0 défaut ; semestres LMD (V2-009) ; E2E Journeys vert sur main | créations et modifications non rejouées sur la DEMO gelée ; P09 (délibérations, relevés) non qualifié dans cette vague |
| Qualité logicielle et non-régression | 15 | 12 | 12 | CI 6/6 sur `f93d1130` ; 5 266 tests PostgreSQL réussis ; V2-001 à V2-021 rejouées | campagne 7 pas strictement propre (V2-022) ; 1 xfail documenté (RGPD) |
| Sécurité et isolation | 15 | 11 | 11 | isolation 13/13 (campagnes 6 et 7) ; 133 tests d'authentification, MFA et sessions réussis ; 0 alerte HIGH ou CRITICAL (npm, pip-audit) | MFA non vérifiée sur la DEMO (V2-013) ; main non protégée sur GitHub ; CSRF, XSS et téléversements non testés à nouveau (P12) |
| Finance et comptabilité | 10 | 6 | 6 | V2-003 (KPI) et V2-008 (jour de fin inclus) PASS ; simulation 1 500 000 − 950 000 = 550 000 GNF exacte (Decimal, sans le modèle) | audit P08 (remises, remboursements, concurrence, journaux) non exécuté |
| UX/UI et accessibilité | 10 | 6 | 6 | 165 pages mobiles sans débordement (V2-019) ; balayages sans erreur JS ni HTTP | V2-010 (`<main>` imbriqués) ouverte ; audit clavier et contrastes (P07) non exécuté |
| Performance et stabilité | 10 | 3 | 3 | mesures IA ; services sains depuis 3 à 10 jours | dégradation dès 25 utilisateurs (campagne antérieure) ; pages au-delà de 30 s quand l'hôte partagé est saturé (25-12, charge 20) |
| Intelligence artificielle | 8 | 2 | 5 | après relance : réponse du modèle en 10,7 s, réponses à règles en 0,1 s, en français, calcul exact | V2-022 (moteur arrêté) ; IA locale temporaire ; DSIG AI Gateway de Contabo inutilisable par la DEMO (401, pas de route de streaming) |
| Sauvegarde et reprise | 5 | 3 | 3 | sauvegardes DEMO du 21-12 et du 22-12, restauration vérifiée (147 tables), empreintes SHA-256 | RPO et RTO non mesurés ; sauvegardes B2 de production non revérifiées (P13) |
| DevOps et CI/CD | 5 | 3 | 3 | 6 contrôles obligatoires ; train de fusion ; alertes de dépendances corrigées le jour même (#878, #883) | aucune protection de branche côté GitHub |
| Documentation | 2 | 2 | 2 | registre, historique des cycles, runbooks, jour J | — |
| **Total** | **100** | **64** | **67** | | |

**Lecture.** Le score de 67/100 ne permet pas de qualifier la production. Il est suffisant pour une présentation sur données fictives, avec les réserves de `JOUR_J_PRESENTATION.md`. Atteindre 99/100 suppose d'exécuter les chantiers P06 à P14 et de lever les réserves ci-dessus.
