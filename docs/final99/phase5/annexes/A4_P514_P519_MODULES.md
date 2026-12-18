# P514–P519 — Qualification fonctionnelle des modules (GSP, FINAL99 phase 5)

- **Date** : 2026-12-17. **SHA** : `d270e3ec` (worktree `/home/ubuntu/gsp-p500`, origin/main). CI `CI` sur ce SHA : **success** (`gh run list --commit d270e3ec`).
- **Méthode** : lecture de code seule (grep/sed), `gh` en lecture. **Aucun test exécuté, aucun build, aucun accès REC/prod/démo.** Les « tests » cités sont des fichiers présents dans le dépôt et passant en CI (job PostgreSQL `backend-tests`, journeys Playwright) ; leur contenu n'a pas été rejoué ici.
- **Légende** : TERMINÉ = code + tests (backend et/ou E2E) ; PARTIEL = sous-ensemble ou code sans test ; ABSENT = rien dans `backend/app` ni `src/pages` ; HORS PÉRIMÈTRE = choix produit apparent (aucune trace ni promesse). « Code seul » = aucun test trouvé.
- **Rappel E2E** : les 37 specs `tests/e2e/journeys/` tournent toutes sur le tenant `uls` (université) + un tenant témoin (`helpers.ts:13-30`) ; **aucun parcours E2E maternelle/primaire/collège/lycée**.

## P514 — Mobile Money (pas de Stripe)

Environnement : **sandbox / simulé uniquement** (`MOBILE_MONEY_STATUS.md` §2-3 ; `docs/final99/phase4/10_FONCTIONNEL.md` : ORANGE). Aucune transaction réelle ; appels opérateurs simulés par `monkeypatch` de `httpx.post`.

| Fonction | Statut | Preuve (code) | Tests |
|---|---|---|---|
| Passerelles | PARTIEL | `services/payment_gateways.py:112` CinetPay, `:309` PayTech, `:486` Wave, `:642` Orange Money | `test_wave_orange_money_gateways.py`, `d08_gateway_http.py` |
| MTN MoMo | PARTIEL (indirect) | **pas de connecteur MTN direct** ; MTN seulement via agrégateurs (`payment_gateways.py:6,311`) | aucun test MTN spécifique |
| Initiation (personnel / parent) | TERMINÉ (sandbox) | `finance/payments.py:1517` `/payments/intent/` ; `operational/parents.py:843` `/parents/payments/create/` ; réservation durable `services/mobile_money_initiation.py`, index unique partiel (migration `20261207_0001`) | `test_mobile_money_initiation.py` (24 tests, dont 20 initiations simultanées, NOBYPASSRLS, inter-tenant) |
| Webhooks + signature | TERMINÉ (sandbox) | `parents.py:1268` CinetPay (jeton + relecture API), `:1335` PayTech (HMAC), `:1388` Wave (`wave-signature` sur corps brut), Orange `_process_orange_money` (**pas de signature** : vérification par appel `check_transaction`, `parents.py:1505`) | `test_cinetpay_webhook.py` (24), `test_paytech_ipn_signature.py` (6), `test_payment_webhook_idempotence_postgres.py` (14), `test_wave_orange_money_flow.py` (15) |
| Idempotence / concurrence | TERMINÉ (sandbox) | verrous + index unique ; clé `Idempotency-Key` | webhooks simultanés crédités une fois (`..._idempotence_postgres.py:89,152`) |
| Échecs / timeouts | TERMINÉ (sandbox) | état `UNCERTAIN`, 503 si opérateur injoignable | `test_mobile_money_provider_failure_contract.py` (6), `test_mobile_money_initiation.py:319-423` |
| Remboursement | **ABSENT** | seul `PaymentStatus.REFUNDED` existe (`models/payment.py:14`) ; aucun appel de remboursement opérateur. `reverse/` (`payments.py:620`) = annulation d'encaissement interne | E2E 15 (annulation), pas de remboursement |
| Réconciliation | PARTIEL | `services/payment_reconciliation.py:1-5` : **CinetPay seul, désactivée par défaut** ; « PayTech n'est pas couvert » ; Wave/Orange : pas de relecture planifiée | `test_payment_reconciliation.py` (18) |
| Reçus | TERMINÉ | `payments.py:404` reçu HTML numéroté ; `family_account.py:308` reçu PDF famille | `test_payment_receipt.py` (9), `test_family_receipt_pdf.py`, E2E 15, 33 |
| Journal financier | PARTIEL | `log_audit` (`payments.py` INITIATE_PAYMENT, reverse) + table `payment_webhook_events` (`parents.py:82`) ; pas de grand livre | `test_payment_webhook_events.py` (12) |
| Parcours E2E « Mobile Money » | **Saisie manuelle** | E2E 04 enregistre une référence `OM-…` à la main ; en-tête du spec : la passerelle en ligne « n'est pas jouée ici » (`04-…spec.ts:8-11`) | — |

## P515 — WhatsApp / SMS

Environnement : **simulé** (aucun envoi réel autorisé ; `WHATSAPP_VALIDATION.md` §3 ; V14 « testé localement »). Relances automatiques **éteintes par défaut** (`test_automatic_reminders.py:93`).

| Fonction | Statut | Preuve | Tests |
|---|---|---|---|
| Fournisseur WhatsApp (Meta Cloud) par tenant | TERMINÉ (simulé) | `services/notifications.py:62` `WhatsAppSender` ; `services/whatsapp_service.py` | `test_whatsapp_service.py` (26), `test_notification_channel_settings.py` (17) |
| SMS (Android SMS Gateway, Africa's Talking) | PARTIEL | `notifications.py:338` `SMSSender` | **seulement** en repli dans `test_automatic_reminders.py:186,205` ; aucun test de `SMSSender` lui-même |
| Relances impayés (manuelles / auto) | TERMINÉ (simulé) | `payments.py:1230` ; `services/debt_reminders.py` ; `services/automatic_reminders.py` ; UI `PaymentReminderAutomation.tsx` | `test_debt_reminders.py` (15), `test_automatic_reminders.py` (22) |
| Absences / notes / bulletins | TERMINÉ (simulé) | jobs `workers/tasks.py:555,589,622` | `test_whatsapp_absence_grade_bulletin_jobs.py` (10), `test_communication_whatsapp_tracking.py` (5) |
| Consentements | **PARTIEL** | préférences par catégorie, **opt-out, activées par défaut** (`models/notification_preference.py:22-27`, `COALESCE(np.payments, TRUE)` `automatic_reminders.py:56`) ; **aucun opt-in WhatsApp explicite, aucun traitement « STOP » entrant** (messages entrants « comptés, non persistés », `test_whatsapp_service.py:298`) ; `user_consents` (RGPD) non consulté avant envoi | `test_notification_preferences.py` |
| Modèles | PARTIEL | clés fixes en code (`payment_reminder`, `absence_alert`, …, `whatsapp_service.py:320-345`), langue `fr` ; non modifiables par l'établissement ; approbation Meta **non vérifiée** | `test_whatsapp_service.py:150` |
| Retry / déduplication | TERMINÉ | `tasks.py:909` `retry_failed_notifications`, plafond de tentatives ; job id réutilisé | `test_whatsapp_jobs.py:126-171`, `..._bulletin_jobs.py:152` |
| Statuts fournisseur (webhook) | TERMINÉ | `core/whatsapp_webhook.py:80` HMAC `X-Hub-Signature-256` ; **vérification sautée hors `ENVIRONMENT` ∈ {production, prod, staging}** (`:39-44`) ; pas de régression de statut | `test_whatsapp_webhook.py` (19), `tasks.py:1042` sync |

**Scénarios P0 demandés**

| Scénario | Test ? | Preuve |
|---|---|---|
| Échec fournisseur | OUI | `test_whatsapp_service.py:74,89`, `test_whatsapp_jobs.py:72,104`, `test_notification_channel_settings.py:193` |
| Double relance | OUI | `test_debt_reminders.py:172` (même jour), `test_automatic_reminders.py:110,161` |
| Concurrence | OUI | `test_debt_reminders.py:189` (verrou consultatif → 409), `test_automatic_reminders.py:205,219` |
| Inter-tenant | OUI | `test_whatsapp_webhook.py:116,156`, `test_debt_reminders.py:261`, `test_automatic_reminders.py:228` |
| Rollback (échec base après mise en file, ou l'inverse) | **NON trouvé** | seuls des replis « file indisponible » (`test_payment_reminder_whatsapp_enqueue.py:124`, `test_debt_reminders.py:238`) |
| Fermeture de session (worker / session DB) | **NON trouvé** | aucun test sur la libération des sessions dans `workers/tasks.py` |

## P516 — Finance / SYSCOHADA

| Fonction | Statut | Preuve | Tests |
|---|---|---|---|
| Frais, facturation | TERMINÉ | `payments.py:1322-1441` (frais), `:875-1019` (factures) | `test_payments.py`, `test_invoice_*`, E2E 04, 24, 26, 28 |
| Échéanciers | TERMINÉ | `finance/payment_schedules.py` ; UI `PaymentScheduleManager.tsx`, `parent/Invoices.tsx` | `test_payment_schedules.py` (21), `..._cross_tenant.py` |
| Bourses | **ABSENT** | aucun modèle ni endpoint ; **valeur codée en dur** « 14.2k € / 12 bénéficiaires actifs » `admin/DecisionDashboard.tsx:330,335` ; guide `university-guide/sections/FinancesSection.tsx:60` | — |
| Remises | PARTIEL | champ `discount_amount` seul (`models/payment.py:70`, `schemas/payment.py:72`) ; pas de règle (fratrie, %), pas d'UI dédiée trouvée | code seul |
| Paiements partiels | TERMINÉ | statut `PARTIAL` (`payments.py:688`) | E2E 04 (MM + espèces), `test_payment_business_rules.py` |
| Compte famille (multi-enfants) | TERMINÉ | `finance/family_account.py` | `test_family_account.py` (12) |
| Impayés (liste, export, relances) | TERMINÉ | `payments.py:782` export, relances ci-dessus | `test_invoices_export.py`, E2E 25, 27 |
| Rapprochements | PARTIEL | voir P514 (CinetPay seul) ; pas d'import de relevé bancaire/opérateur | — |
| Annulation / idempotence / numérotation | TERMINÉ | `payments.py:609,620` ; `/sequence/` | E2E 15, 29, 30, 31 ; `test_payment_sequential_reference.py` |
| Journaux comptables | PARTIEL | export **client** FEC/Sage/Ciel `src/features/finance/utils/accountingExport.ts:143-193` (page `/admin/accounting-exports`) ; comptes **411000 / 706000 / 512000** ; **tout encaissement (espèces, MM) passé en 512 Banque** (`:159`) | Vitest `accountingExport.test.ts` (17) ; pas de test backend |
| Clôtures d'exercice / de période | **ABSENT** | aucune occurrence (grep `clôture|period_lock|fiscal_year`) | — |
| États financiers (bilan, compte de résultat, balance) | **ABSENT** | aucune occurrence | — |
| Export SYSCOHADA | **ABSENT** | 0 occurrence de « SYSCOHADA/OHADA » dans `backend/app` et `src` ; 512 est un compte PCG français (en SYSCOHADA les banques sont en 52x, la caisse en 57x — **à faire confirmer par un expert-comptable**, non vérifié ici) | — |

## P517 — RH / paie (GRIS en phase 4, non qualifié métier)

| Fonction | Statut | Preuve | Tests |
|---|---|---|---|
| Enseignants | TERMINÉ | `academic/teachers.py` ; `/admin/teachers` | tests teacher scope, E2E 05, 21 |
| Personnel (fiches) | TERMINÉ | `operational/hr.py:100-166` ; banque/sécu masquées sans `hr_payroll:read` (`:43-90`) | `test_hr_authorization.py` (10), `test_hr_permissions_matrix.py` (18) |
| Contrats | PARTIEL | CRUD `hr.py:191-231` | via tests de permissions ; pas de règle métier testée |
| Congés | TERMINÉ | `hr.py:250-296` | `test_hr_leave_requests_business_rules.py` (9) |
| Présences du personnel | **ABSENT** | pointage badge = élèves seulement (`models/student_check_in.py:18` `student_id` non nul) | — |
| Heures (enseignants) | TERMINÉ | `hr.py:426,463` ; `/admin/teacher-hours` | `test_teacher_work_hours.py` (5) |
| Rémunérations / calcul de paie | **ABSENT** | aucun calcul (brut→net, CNSS, RTS/ITS) ; `PayslipBase` = saisie manuelle de `gross_salary`/`net_salary`/`pdf_url` (`schemas/hr.py:158-166`) | — |
| Bulletins de paie | PARTIEL | enregistrement manuel `hr.py:315-359` ; **aucune génération PDF** | permissions seulement |
| Historisation | TERMINÉ | suppression refusée si historique (`hr.py:183`) | `test_employee_delete_history.py` (7), `test_hr_retention.py`, E2E 06-employee-history |
| Permissions | TERMINÉ | `hr_directory/hr_contracts/hr_leave/hr_payroll` (`hr.py:37-43`), onglets conditionnés `HumanResources.tsx:27-30` | matrice ci-dessus |

## P518 — Scolarité / supérieur

| Fonction | Statut | Preuve | Tests |
|---|---|---|---|
| Profils maternelle → lycée, formation pro, université | PARTIEL | 9 profils `core/education_catalog.py:64-73` ; formation pro = profil (`vocational`, période `CUSTOM`) **sans fonction propre** (stages, alternance) ; maternelle sans module notes (`:52`) et **évaluation par compétences non disponible** (`:42`, `available=False`) | `test_tenant_type_level_presets.py`, E2E 18, 19 (tenant ULS) |
| Cycles, niveaux, classes, matières, coefficients | TERMINÉ | `core/education.py:249-452`, `levels.py`, `subjects.py`, `services/grading.py` | E2E 19, 23 ; `test_cycle_*`, E2E 07-subject-history |
| Admissions | TERMINÉ | `operational/admissions.py` ; publics `AdmissionForm.tsx`, `ApplicationStatus.tsx` | `test_admission_*` (7 fichiers), E2E 12 |
| Inscriptions / réinscriptions / transferts | TERMINÉ | alias `/enrollments` ; `test_enrollment_transfer.py` | E2E 01, 06-cross-tenant, 07-concurrency, 13 |
| Notes, bulletins PDF | TERMINÉ (supérieur) | `grades.py`, `school_life.py` (WeasyPrint) | `test_report_card_*` (≥12), E2E 03 — **sur tenant université uniquement** |
| Décision de passage / conseil de classe | PARTIEL | texte libre imprimé sur le bulletin (`school_life.py:2208,2633`) ; aucune promotion automatique ni PV | code seul |
| LMD : UE/ECUE, crédits, compensation, rattrapage | TERMINÉ | `teaching_units.py`, `services/lmd_validation.py:20-24`, `exam_sessions.py`, `services/progression.py` | `test_lmd_validation.py` + `test_exam_sessions.py` (19), `test_transcript_ects_*`, E2E 20 |
| Délibérations / jury / PV | **ABSENT** | aucune occurrence (`deliber|jury`) | — |
| Relevés de notes | TERMINÉ | `academic/transcripts.py:284` | `test_transcripts.py`, `test_transcript_*` |
| Diplômes | **ABSENT** | seules attestations de scolarité / fréquentation / niveau (`school_life.py:2225,3402`, `/generate-certificate/pdf/` `:3619`) | `test_certificate_*` (4 fichiers) |

## P519 — Services

| Fonction | Statut | Preuve | Tests |
|---|---|---|---|
| Cantine | ABSENT / hors périmètre | aucun module (`education_catalog.py:22-43`) ; seul texte libre « Cantine bio » d'une page vitrine d'école (test `PrimarySchoolTemplate.test.tsx:86`) | — |
| Transport scolaire | ABSENT / hors périmètre | aucune occurrence | — |
| Internat | ABSENT / hors périmètre | aucune occurrence (les correspondances « internat » sont « onboarding ») | — |
| Bibliothèque | TERMINÉ | `operational/library.py:55-345` (prêt/retour) ; `/admin/library` | `test_library_endpoints.py` (15), `test_crud_library.py` (21) |
| Stocks / commandes | TERMINÉ | `operational/inventory.py:52-362` ; `/admin/inventory`, `/admin/orders` | `test_inventory_business_rules.py` (6) |
| Équipements (réservation) | PARTIEL | `school_life.py:1221-1329` bookings (salle/équipement/rdv) ; pas d'inventaire d'immobilisations | `test_bookings.py` (8) |
| Emplois du temps | TERMINÉ | `operational/schedule.py` ; conflits enseignant/salle/classe | `test_schedule_business_rules.py` (7), `test_schedule_atomic_replace.py` (11) |
| E-learning | TERMINÉ | `academic/elearning.py` | `test_elearning_lessons.py` (11), `..._modules_idor.py`, E2E 17 |
| Communication interne | TERMINÉ | `operational/communication.py`, annonces, forums | `test_communication_messages_idempotency.py`, `test_announcements_*`, `test_forum_write_authorization.py`, E2E 16-appointments |

## Promesses publiques non démontrées (risque de promesse trompeuse)

| Affirmation | Où | Constat |
|---|---|---|
| « Bourses & Réductions 14.2k € », « 12 bénéficiaires actifs », « +12.5% vs an dernier » | `admin/DecisionDashboard.tsx:299,330,335` (écran admin `/admin/decision-support`) | **valeurs inventées codées en dur** (DECISION-FAKE-01 n'a nettoyé qu'une partie, `:210-213`) ; devise € en démo GNF |
| « Paiements par Carte Bancaire — via Stripe », badge « Actif » | `components/settings/FinanceSettings.tsx:620-640` | interrupteur **sans effet backend** (`enableOnlinePayments` lu seulement par `PaymentDialog.tsx:62`) ; contraire à la règle n° 8 de `CLAUDE.md` |
| « Paiement par Mobile Money ou Carte », « Bourses : réductions ou exemptions » | `university-guide/sections/FinancesSection.tsx:53,60` | carte interdite ; bourses absentes |
| « chiffrées en transit et **au repos**, hébergées en Europe » | `fr.json:3042` (`pricing.faq.securityA`, page publique Tarifs) | contredit `Privacy.tsx:54` (« pas de chiffrement supplémentaire au niveau de l'application ») ; chiffrement disque du VPS **non vérifié** |
| « Données hébergées **en France** » / « Hébergé en France » | `SchoolFlowHomePage.tsx:55,476,705,765` | incohérent avec « en Europe » (FAQ) ; localisation du VPS OVH **non vérifiée** par ce lot |
| « droit à l'oubli » | `SchoolFlowHomePage.tsx:55` | lacune RGPD « élève sans compte » connue (`test_rgpd_student_without_account_gap.py`, xfail) |
| « accès hors-ligne », PWA Android/iOS | `SchoolFlowHomePage.tsx:62,83` | émulé Chromium seulement (V30 V15/V18) |
| « Prêt en 24h — formation incluse, support réactif » | `fr.json` `pricing.trust.readyDesc` | engagement de service non démontré (pas de procédure/SLA trouvée — non vérifié) |
| Abonnement par « Orange Money, MTN MoMo » | `fr.json:3040` | vrai mais **manuel** : numéros marchands + confirmation super-admin (`core/billing.py:67,92-93,470`) ; acceptable si dit tel quel |
| « Paiement mobile money (Wave, Orange, MTN, CinetPay) ✅ En production », « SMS ✅ En production » | `docs/STATUT_ACTUEL.md:30-31` (doc interne de référence) | **faux à ce jour** : sandbox/simulé, MTN non connecté en direct |

Non promis publiquement (pas de risque marketing, mais à ne pas improviser en démo) : paie calculée, SYSCOHADA, clôtures, états financiers, délibérations, diplômes, cantine, transport, internat. `pricing.ts` ne promet que 5 lignes génériques (`plans.features.*`, toutes démontrées) ; « toutes les fonctionnalités dans chaque offre » reste vrai (le module « compétences » est marqué indisponible).

## Écarts classés

**P0 (avant le 26-12, petits correctifs ou consigne de démo — ne retardent pas la release)**
1. Valeurs inventées du tableau « Aide à la décision » (`DecisionDashboard.tsx:299,330,335`).
2. Interrupteur Stripe/carte affiché « Actif » dans Paramètres > Finances (`FinanceSettings.tsx:620-640`).
3. FAQ Tarifs « chiffrées au repos » contradictoire avec la politique de confidentialité ; « France » vs « Europe ».
4. Scénario de démo : ne pas présenter Mobile Money en ligne, WhatsApp/SMS réels, paie, SYSCOHADA, bourses, délibérations, diplômes ni services cantine/transport/internat comme existants.

**P1 (après la démo, avant tout pilote)**
5. `STATUT_ACTUEL.md:30-31` : requalifier MM et SMS en « sandbox / simulé ».
6. Guide université (`FinancesSection.tsx:53,60`) : retirer « Carte » et « Bourses ».
7. WhatsApp : opt-in explicite + traitement « STOP » ; garde-fou d'environnement (déjà recommandé, `WHATSAPP_VALIDATION.md` §4) ; signature webhook exigée aussi hors prod si un secret est configuré.
8. Tests manquants : rollback (échec de commit après mise en file) et fermeture de session des jobs worker ; test unitaire `SMSSender`.
9. Réconciliation PayTech/Wave/Orange (relecture planifiée) et alerte sur `UNCERTAIN` prolongé.
10. Export comptable : comptes de trésorerie par moyen de paiement (caisse / banque / Mobile Money) et plan SYSCOHADA — **après avis d'un expert-comptable**.
11. Remboursement Mobile Money : processus (manuel tracé ou API opérateur) à définir.

**P2 (feuille de route)**
12. Paie calculée (brut→net, cotisations, PDF), présences du personnel.
13. Bourses/remises paramétrables ; clôture de période ; états financiers.
14. Délibérations/jury LMD avec PV ; diplômes ; décisions de passage persistées (K-12).
15. Parcours E2E sur un tenant primaire/lycée (aujourd'hui université seulement).
16. Évaluation par compétences (maternelle/primaire), fonctions propres à la formation pro.
17. Caisse POS « Carte Bancaire » (`OrderCheckout.tsx:28`, simple libellé d'encaissement) : à conserver ou retirer selon la règle n° 8.

## Corrections proposées

| # | Fichiers | Risque | Tests | Type (CLAUDE.md) |
|---|---|---|---|---|
| 1 | `DecisionDashboard.tsx` (+ test Vitest) | faible, UI seule | test : aucune valeur codée en dur ; carte masquée sans donnée | petit changement, circuit court |
| 2 | `FinanceSettings.tsx` (supprimer le bloc Stripe), `PaymentDialog.tsx:62` (retirer `enableOnlinePayments`) | faible ; domaine **finance/paiements** | Vitest du formulaire ; E2E 04 inchangé | **important → plan à valider** |
| 3 | `fr/en/es/ar/zh.json` (`pricing.faq.securityA`), `SchoolFlowHomePage.tsx` | nul techniquement ; **texte engageant** | `npm run check:i18n` | 6 fichiers → **plan à valider** + validation humaine du texte |
| 4 | aucun code : consigne dans le script de démo | — | — | décision propriétaire |
| 5–6 | `docs/STATUT_ACTUEL.md`, `FinancesSection.tsx` | nul | — | documentation / petit changement |
| 7–11 | backend notifications/paiements | moyen à élevé | régression cross-tenant + PostgreSQL | **importants → plan à valider** |

## Décisions humaines requises
- Texte public sur l'hébergement (France ou Europe) et le chiffrement au repos : à confirmer avec la localisation réelle du VPS et la configuration des disques.
- Comptabilité : module SYSCOHADA interne ou intégration d'un logiciel comptable (déjà ouvert en phase 4, `13_BENCHMARK_CONCURRENTIEL.md:147`) ; avis d'expert-comptable sur les comptes.
- Paie : périmètre (enregistrement seul ou calcul conforme au droit guinéen) — décision sociale/fiscale hors compétence de cet audit.
- Consentement WhatsApp (opt-in) : décision juridique/RGPD.
- Cantine/transport/internat : hors périmètre déclaré ou à la feuille de route.
- Contrats opérateurs Mobile Money et autorisation d'un essai réel ; autorisation d'un envoi WhatsApp de test.

## Limites
- Aucun test exécuté ; les nombres de tests = nombre de `def test_` (paramétrages non dépliés). Le succès CI couvre le SHA, pas chaque fichier individuellement vérifié ici.
- « 70 parcours réels en REC » (phase 4) non recompté ; REC/démo non consultées. Captures V27 hors dépôt.
- Recherche d'absence par grep (mots-clés FR/EN) : un module nommé autrement aurait pu échapper.
- Conformité SYSCOHADA, droit du travail guinéen, règles LMD d'un établissement : **non évaluées** (avis métier requis).
