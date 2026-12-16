# Inventaire fonctionnel vérifié — 4 décembre 2026 (complément LMD/universitaire : 15 décembre 2026)

Référence : `main` `fe11acde4d57a7e9c13ee306bb10a4b51d16ff90` ; complément LMD sur
`main` `8fe22a2c1a105370a809d50be516f69addedde13`.
Un fichier, une route ou une page prouve la présence de code. Seuls les tests
exécutés prouvent un comportement.

## Fonctionnalités démontrées par la CI

| Domaine | État | Preuves |
|---|---|---|
| Multi-tenant et rôles | Implémenté et testé | parcours E2E isolation, tests PostgreSQL RLS |
| Utilisateurs et MFA | Implémenté et testé | `auth.py`, `mfa.py`, tests MFA et sessions |
| Années, niveaux, classes et matières | Implémenté et testé | endpoints académiques, parcours règles académiques |
| Élèves et inscriptions | Implémenté et testé | parcours inscription, concurrence, réinscription et transfert |
| Admissions | Implémenté et testé | parcours candidature vers élève et inscription |
| Notes et évaluations | Implémenté et testé | parcours enseignant, tests de règles et de périmètre |
| Bulletins et PDF | Implémenté et testé | parcours notes-bulletin, tests de calcul serveur |
| Absences | Implémenté et testé | parcours enseignant et synchronisation hors ligne |
| Factures et encaissements | Implémenté et testé | paiement simulé, annulation et export |
| Portail parent | Implémenté et testé partiellement | notes, bulletins, factures, rendez-vous |
| Portail enseignant | Implémenté et testé | classes, notes, absences, devoirs |
| Portail étudiant | Implémenté et testé partiellement | emploi du temps, notes, e-learning, devoirs |
| Portails direction et administration | Implémenté et testé partiellement | tableaux de bord et navigation multi-rôles |
| E-learning | Implémenté et testé | leçons et inscriptions E2E |
| Communication interne | Implémenté et testé partiellement | messages, forums et rendez-vous |
| Site public et formulaires | Implémenté et testé | admissions, contact, pages publiques |
| Import et export | Implémenté et testé | imports, exports comptables et scolaires |
| Audit et RGPD | Implémenté partiellement | routes, pages et tests ciblés |
| Offline/PWA | Implémenté et testé partiellement | confidentialité locale et reprise des présences |

## Complément F15 — couverture scolaire ET universitaire (LMD), 15 décembre 2026

Audit exécuté dans un environnement réel jetable (PostgreSQL 16 local,
migrations `alembic upgrade head` jusqu'à `20261214_0004` — une seule tête,
API démarrée avec le rôle applicatif restreint `schoolflow_app`
non-superutilisateur/`NOBYPASSRLS`, confirmé par le log de démarrage), avec
l'établissement « Université La Source » réellement chargé via
`scripts/ci/seed_e2e.py` puis `scripts/seed_universite_la_source.py` (appels
HTTP réels contre l'API, mêmes contrôles RBAC/tenant/RLS que l'interface :
5 facultés, 8 départements, 9 programmes, 23 niveaux, 9 classes, 17 matières
du semestre 1 créées). Tous les parcours ci-dessous sont des appels HTTP
réels (`httpx`), pas une lecture de code, exécutés avec les comptes de
recette générés par le seed (admin TENANT_ADMIN de l'établissement).

| Parcours | Résultat | Preuve |
|---|---|---|
| Scolaire — inscription administrative d'un élève (`POST /enrollments/`) | PASS | `201`, enrollment créé et relu |
| Scolaire — inscription pédagogique à des matières (`POST /student-subjects/`) | PASS | `201`, matières inscrites relues (`GET /student-subjects/`) |
| Scolaire — saisie de note (`POST /assessments/`, `POST /grades/`) | PASS | `200`/`201`, note 13,5/20 enregistrée |
| Scolaire — présence (`POST /attendance/`) | PASS | `201` |
| Scolaire — bulletin réel (`POST /school-life/generate-report-card/v2/`) | PASS | `200`, HTML généré avec moyenne/rang calculés serveur, après inscription administrative réelle (l'étudiant doit avoir un `enrollment` classe/année/période cohérent — `POST /student-subjects/` seul ne suffit pas, comportement attendu, voir `_validate_report_card_academic_context`) |
| LMD — création d'une unité d'enseignement (UE) (`POST /teaching-units/`) | PASS | `201` |
| LMD — rattachement de 2 matières existantes comme ECUE (`PUT /subjects/{id}/` avec `teaching_unit_id`) | PASS | `200`, `GET /teaching-units/` recalcule `subject_count=2`, `assigned_ects=9.0`, `ects_consistent=true` |
| LMD — création d'une session de rattrapage (`POST /exam-sessions/`, `session_type=RETAKE`) | PASS | `201`, statut initial `DRAFT` |
| LMD — rattachement d'une évaluation à la session de rattrapage (`POST /assessments/` avec `exam_session_id`) | PASS | `200` |
| LMD — cycle de vie de la session : `DRAFT → OPEN → CLOSED` (`PATCH /exam-sessions/{id}/`) | PASS | `200` à chaque étape |
| LMD — immutabilité d'une session clôturée (nouvelle modification) | PASS (rejet attendu) | `409` |
| LMD — gel de la note après clôture de la session (`PUT /grades/{id}/`) | PASS (rejet attendu) | `409` |
| LMD — isolation multi-tenant de l'UE créée (établissement témoin) | PASS | `200`, l'UE de l'Université La Source est absente de la liste du tenant témoin |
| Balayage de toutes les routes `GET` par les 9 rôles de recette (`scripts/ci/crawl_get_routes.py`) | PASS | 314 routes × 9 rôles = 2290 appels, codes `{200: 1325, 403: 721, 404: 146, 422: 98}`, **aucune réponse 5xx** |
| Suite backend ciblée LMD/notes/évaluations/présences/inscriptions (`pytest -k "lmd or teaching_unit or exam_session or report_card or student_subject or attendance or enrollment"`) | PASS | 295 réussis, 152 ignorés, 0 échec |

**Aucun défaut fonctionnel bloquant trouvé** sur ces parcours ; aucune
correction de code n'a donc été nécessaire pour ce lot. Le seul point notable
n'est pas un bug mais une exigence déjà documentée dans le code
(`_validate_report_card_academic_context`) : un bulletin exige une
inscription administrative réelle (`enrollments`), l'inscription pédagogique
seule (`student_subjects`) ne suffit pas — comportement correct, maintenant
couvert par un parcours réel plutôt que seulement par le code.

**Hors périmètre de cette passe** (cf. `docs/audit/LMD_UE_ECUE_VERIFICATION_20261115.md`
et `docs/audit/LMD_EXAM_RETAKE_SESSIONS_VERIFICATION_20261115.md`, qui le
documentaient déjà comme hors lot) : compensation intra/inter-UE, règles de
capitalisation configurables au-delà du diagnostic `ects_consistent`,
jurys/délibérations, stages, mémoires, diplômes, parcours Playwright réel en
CI PostgreSQL (le parcours `20-lmd-teaching-units.spec.ts` existe mais son
exécution CI n'a pas été rejouée dans cette passe, qui a testé l'API
directement). Le rôle PostgreSQL restreint `schoolflow_app` reste non activé
en production (voir `docs/POSTGRES_APP_ROLE.md`) ; cet audit confirme qu'il
fonctionne pour l'ensemble de ces parcours HTTP réels (API démarrée avec,
RLS effectif), ce qui réduit encore le risque documenté sans le fermer tout à
fait côté jobs ARQ/fixtures de test.

## Capacités présentes mais non qualifiées de bout en bout

| Capacité | Statut | Preuve manquante |
|---|---|---|
| WhatsApp réel | P0 ouvert | idempotence de relance et résultat fournisseur incertain |
| Paiement Mobile Money réel | Partiel | recette sandbox actuelle CinetPay et PayTech |
| Administration centrale | Partiel | agrégation autorisée, données nominatives et vue synthétique à qualifier |
| RH et paie | Partiel | décision RBAC, audit et conservation métier |
| Indicateurs de risque élèves | Partiel | alimentation de `student_risk_scores` non démontrée |
| Appareils mobiles réels | Non vérifié | mode avion, installation PWA et reprises sur appareils |
| Domaines personnalisés | Non vérifié | vérification, unicité et TLS |
| Notifications externes | Partiel | aucun vrai envoi pendant la qualification |
| Accessibilité | Partiel | tests ciblés présents, audit complet WCAG absent |
| Charge nationale | Non vérifié | campagne représentative et dimensionnement absents |

## Capacités nécessaires à la présentation

| Scénario du 26 décembre | État actuel |
|---|---|
| Présentation DSIG et architecture | contenu à consolider |
| Établissement fictif préchargé | scripts disponibles, environnement à construire |
| Direction et statistiques | code présent, données de démonstration à qualifier |
| Inscription d'un élève | E2E PASS |
| Affectation classe et enseignant | E2E PASS partiel |
| Note et absence | E2E PASS |
| Bulletin | E2E PASS |
| Portail parent | code et parcours partiels |
| Facture et paiement simulé | E2E PASS |
| Notifications sans envoi réel | mécanisme de simulation à formaliser |
| Isolation multi-tenant | PostgreSQL CI PASS |
| Sauvegarde et continuité | preuve SQL historique, démonstration complète à préparer |
| Réinitialisation de la démo | à produire |
| Vidéo de secours | absente |

## Règle de présentation

Les fonctions marquées partielles peuvent être montrées uniquement dans un
scénario préchargé et répété. Les capacités non vérifiées ne doivent pas être
présentées comme disponibles en production.

