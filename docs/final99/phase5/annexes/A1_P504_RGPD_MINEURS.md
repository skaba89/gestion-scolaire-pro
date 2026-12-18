# P504 — Protection des données des mineurs : élève sans compte (RGPD)

- Date : 2026-12-17 · SHA : `d270e3ec` (worktree `/home/ubuntu/gsp-p500`, origin/main) · PR #799 fusionnée le 2026-12-17 09:40 UTC (`6c5c5386`, `gh pr view 799`).
- Environnement : lecture de code uniquement. **Aucun test exécuté** (le test de lacune est PostgreSQL-only, ignoré sur SQLite ; pas de base PostgreSQL jetable lancée — interdit par REGLES.md). Aucune base, aucun conteneur, aucun appel HTTP.
- Base documentaire : `DATA_QUALITY_REPORT.md:55-170` (F16, plan initial), `docs/final99/phase4/12_DONNEES_IA.md:8`, `02_POINTS_ROUGES.md:18` (R10), `docs/SECURITY_MODEL.md:230-234`.

## 1. Constat

| # | Point | Statut | Preuve |
|---|---|---|---|
| C1 | Anonymisation élève **avec** compte : identité + contacts parents effacés, factures/paiements intacts | OK (testé par #799, PostgreSQL, non rejoué ici) | `rgpd.py:94-168`, test `test_rgpd_student_without_account_gap.py::TestExistingAnonymization…` |
| C2 | Anonymisation élève **sans** compte | **ABSENT** (xfail strict) | aucune `def anonymize_student` dans `backend/app` (grep vide) |
| C3 | `_anonymize_user` ne vide pas `photo_url`, `card_uid`, `date_of_birth`, ni l'objet photo stocké | Écart | `rgpd.py:146-155` (seules 9 colonnes) |
| C4 | Export `/rgpd/export/` = **données de l'appelant uniquement** ; aucun export administrateur pour un élève (donc impossible pour un élève sans compte / son représentant légal) | Écart | `rgpd.py:512-541` (`current_user["id"]`) ; front `src/lib/gdpr-service.ts:25-27` ignore `userId` |
| C5 | Export incomplet même pour un compte : `students` sans `date_of_birth`, `registration_number`, `parent_*`, `photo_url`, `card_uid` ; rien sur incidents, inscriptions, badges, messages, admissions | Écart | `rgpd.py:553-589` |
| C6 | Suppression physique refusée si historique (protège notes/finance) | OK | `crud/student.py:123-164` |
| C7 | Durées « 10 years Code du Commerce », « Unlimited », « 5 years » codées en dur, sans validation juridique (droit guinéen ?) | À valider | `rgpd.py:399-404`, `rgpd.py:331` (5 ans) |
| C8 | `log_audit` avale l'échec d'écriture d'audit (savepoint + log ERROR) : une anonymisation peut réussir sans trace | Risque | `utils/audit.py:70-86` |
| C9 | Permissions `rgpd:*` absentes de `src/lib/permissions.ts` et de `docs/PERMISSIONS_MATRIX.md` (règle d'or n° 3) ; `rgpd:delete` déclarée mais jamais attribuée ni vérifiée | Écart RBAC doc | `grep -in rgpd src/lib/permissions.ts` vide ; `security.py:279,747` seules occurrences de `rgpd:delete` |
| C10 | Le plan de #799 cite le rôle `SCHOOL_ADMIN` pour le test 403 : ce rôle **n'existe pas** | Erreur de plan | `grep '"SCHOOL_ADMIN"' security.py` vide ; utiliser `TENANT_ADMIN` (rgpd:read seul, `security.py:746-747`) ou `ACCOUNTANT` |

## 2. Inventaire des données personnelles d'un élève

Légende conservation : F = finance (obligation comptable à confirmer), P = pédagogique, V = vie scolaire, T = technique.

| Table / objet | Colonnes personnelles | Lien | Nature | Traité par `_anonymize_user` ? |
|---|---|---|---|---|
| `students` | `first_name`, `last_name`, `date_of_birth` (NOT NULL), `gender` (NOT NULL), `email`, `phone`, `address`, `city`, `photo_url`, `card_uid` (UNIQUE global), `registration_number` (UNIQUE/tenant), `level`, `class_name`, `parent_name`, `parent_phone`, `parent_email` | `models/student.py:32-73` | identité | partiel : 9 colonnes (`rgpd.py:147-155`) ; pas `photo_url`, `card_uid`, `date_of_birth`, `gender`, `registration_number` |
| Objet photo (MinIO/Blob) | fichier image | clé `"{id_uploader}/{uuid}.ext"` (`core/storage.py` endpoint `:84`), référencée seulement par `students.photo_url` — **pas de préfixe tenant ni élève** | identité (image de mineur) | non |
| `admission_applications` | `student_first_name/last_name/date_of_birth/gender/address/previous_school`, `parent_first_name/last_name/email/phone/address/occupation`, `notes`, `documents` (JSON de clés `admissions/{tenant}/{uuid}`) | `converted_student_id` (`models/admission.py:26-47`) ; upload `admissions.py:918` | identité + pièces justificatives | non |
| Objets admissions (MinIO) | actes de naissance, bulletins… (PDF/images) | clés dans `admission_applications.documents` | pièces | non |
| `parent_students` | lien parent↔élève | `models/parent_student.py:9` (CASCADE) | relation | lu, non modifié |
| `grades`, `grade_history` | note, `comments` ; historique `old/new_comment`, `change_reason` | `models/grade.py:15,24` ; `operational_tables.py:814-825` | P | non (conservé) |
| `attendance`, `student_check_ins`, `check_in_assignments` | statut, date, `reason` (texte libre : motif d'absence, parfois médical) | `models/attendance.py:10-12` ; `student_check_in.py:18` ; `operational_tables.py:670` | V | non |
| `enrollments`, `student_subjects`, `club_memberships` | parcours | `models/enrollment.py:10`, `associations.py:64`, `club.py:31` | P/V | non |
| `invoices` | `student_id`, montants, `description`, `notes`, `items` (JSON), `pdf_url` | `models/payment.py:62-82` | F | non (conservé, voulu) |
| `payments` | `reference`, `transaction_id` (n° Mobile Money), `notes`, `receipt_url` | `models/payment.py:29-42` | F | non (conservé) |
| Reçus | **générés à la volée** avec `s.first_name/last_name/registration_number` | `finance/payments.py:405-450` | F | après anonymisation, un reçu réimprimé portera le pseudonyme |
| `orders` (+ `order_items`) | `notes` | `operational_tables.py:75-85` (SET NULL) | F | non |
| `incidents`, `incident_parties` | `description` (discipline) | `operational_tables.py:520-528` ; migration `20261122_0001` | V (sensible) | non |
| `student_badges`, `student_achievements`, `point_transactions`, `gamification_event_logs` | badges, `description` ; 3 dernières liées à `users(id)` (élève avec compte seulement) | `operational_tables.py:206-217, 715, 874, 909` | V | non |
| `student_risk_scores`, `early_warnings` | score de décrochage (profilage d'un mineur) | `operational_tables.py:544` ; migrations | V (sensible) | non |
| `appointments`, `homework_submissions`, `elearning_*`, `mentorship_requests`, `job_applications`, `career_event_registrations` | contenus déposés, rendez-vous | `operational_tables.py:236-951` | P/V | non |
| `message_threads`, `messages` | `subject` ; `content` (texte libre, pas de `student_id` sur `messages`) | `models/message_thread.py:25-26` ; `operational_tables.py:150-157` | communication | non |
| `notification_events` | `payload_json`, `error_reason` (peut contenir nom/téléphone parent) | `models/notification_event.py:29-48` (SET NULL) | T | non |
| `audit_logs` | `resource_id` = id élève, `details` JSON, `ip_address`, `user_agent` ; ex. noms en clair `parents.py:236` | `models/audit_log.py:9-30` ; aucune purge (`DATA_QUALITY_REPORT.md` §gouvernance) | traçabilité | non |
| Sauvegardes chiffrées B2 | copie intégrale | `deploy/vps/README.md` (non relu ici) | T | hors périmètre applicatif |

Non vérifié : tables de bibliothèque, transport, cantine, santé — aucune `CREATE TABLE` avec `student_id` trouvée par grep (`operational_tables.py`, `alembic/versions`), à confirmer sur le schéma réel de recette.

## 3. Analyse de la lacune « élève sans compte »

- Le test `test_accountless_student_can_be_anonymized_keeping_financial_records` est `xfail(strict=True, raises=AttributeError)` (`tests/test_rgpd_student_without_account_gap.py:200`). L'échec attendu vient de `getattr(crud_student, "anonymize_student")` (`:214`) → `AttributeError: module 'app.crud.student' has no attribute 'anonymize_student'`. Tout autre échec (assertion) serait un vrai échec ; un succès devient XPASS → échec (strict).
- Pourquoi aucune route n'atteint l'élève : toute la chaîne part d'un `User` — `direct_delete_user` (`rgpd.py:463-510`), `process_deletion_request` (`:235-284`), `_anonymize_user` qui cible `Student.user_id == user.id` ou `email` égal (`:139-145`). Un élève créé par le secrétariat a `user_id NULL` et souvent pas d'email : aucune correspondance.
- Ce qui manque : (a) un service `crud.student.anonymize_student(db, student_id, tenant_id)` ; (b) une route administrateur ; (c) un export administrateur (droit d'accès exercé par le représentant légal) ; (d) l'effacement des objets stockés (photo, pièces d'admission) ; (e) une règle pour les textes libres ; (f) l'entrée UI dans `src/pages/admin/RGPDPanel.tsx`.

## 4. Options de conservation / anonymisation (à valider par le propriétaire — aucune n'est une décision juridique)

| Option | Contenu | Avantages | Risques / limites |
|---|---|---|---|
| **A. Pseudonymisation minimale** (plan #799) | `students` : nom → « Élève »/« Anonymisé », contacts élève et parents → NULL ; tout le reste conservé | Petit diff, sans migration ; finance et notes intactes ; satisfait le test xfail | Laisse `date_of_birth`, `photo_url` + objet, `card_uid`, admissions, textes libres → ré-identification facile (matricule + date de naissance + classe) ; ce n'est pas une anonymisation au sens strict |
| **B. Pseudonymisation étendue + purge du non nécessaire** (recommandée techniquement) | A + `photo_url`/`card_uid` → NULL et suppression de l'objet photo ; `date_of_birth` → 1er janvier de l'année (NOT NULL) ; `admission_applications` liées : identité/parents vidés, pièces supprimées ; textes libres non financiers (`attendance.reason`, `incidents.description`, `student_risk_scores`/`early_warnings`, `notification_events.payload_json`) vidés ou purgés selon décision ; finance (`invoices`, `payments`, `orders`) et notes conservées, rattachées par `student_id` | Réduit fortement la ré-identification ; garde la preuve comptable et pédagogique ; toujours sans migration | Plus de fichiers touchés (changement important) ; suppression d'objets **irréversible** ; textes libres financiers (`invoices.notes/items`, `payments.notes`) peuvent contenir un nom — les modifier altère une pièce comptable (décision juriste) |
| **C. Conservation intégrale + verrouillage** (archivage) | Rien n'est effacé avant la fin d'une durée fixée par le juriste ; l'élève passe en archive (accès restreint, masqué des listes), purge/pseudonymisation programmée à échéance | Aucune perte de preuve ; réversible | Ne répond pas à une demande d'effacement ; nécessite un champ d'archivage (**migration**) et un job planifié ; durées inconnues aujourd'hui |
| **D. Suppression physique après durée légale** | Au-delà de la durée fixée, suppression en cascade (y compris finance) | Minimisation maximale | Irréversible ; `ON DELETE CASCADE` sur notes/factures/paiements (`crud/student.py:130-134`) ; incompatible avec les durées actuellement affichées (10 ans, illimité) |

Les durées (factures/paiements, notes/diplômes, présences, discipline, journaux d'audit, sauvegardes B2) sont à **définir par le propriétaire/juriste** ; les valeurs de `rgpd.py:399-404` ne doivent pas être considérées comme validées.

## 5. Plan d'implémentation — option B (CHANGEMENT IMPORTANT : nouvel endpoint, données de mineurs, finance, suppression de données, > 3 fichiers → arrêt obligatoire, accord explicite requis)

**Fichiers (production)**
1. `backend/app/crud/student.py` — `class StudentHasAccount(Exception)`, `class StudentStillActive(Exception)` ; `anonymize_student(db, student_id, tenant_id) -> AnonymizationResult` :
   - `SELECT … FOR UPDATE` filtré `id` **et** `tenant_id` (même schéma que `delete_student:144-147`) ; introuvable → `None` (404, pas de fuite d'existence) ;
   - `user_id` non NULL → `StudentHasAccount` (409 : passer par `/rgpd/direct-delete/{user_id}/`) ;
   - statut `ACTIVE`/`SUSPENDED` → `StudentStillActive` (409) si le propriétaire le décide (D3) ;
   - idempotence : déjà anonymisé (sentinelle `first_name == "Élève"` et `last_name` commençant par « Anonymisé ») → résultat « déjà fait », pas de nouvel effacement ;
   - liste de colonnes **partagée** avec `_anonymize_user` (constante `STUDENT_IDENTITY_FIELDS` dans `crud/student.py`, importée par `rgpd.py:146-155`) pour ne pas dupliquer ;
   - mises à jour liées, toutes filtrées `tenant_id` + `student_id`, requêtes paramétrées : `admission_applications` (via `converted_student_id`), textes libres retenus en D4 ;
   - **ne fait pas** `db.commit()` (l'appelant commite, comme le test) ; renvoie les clés d'objets à supprimer.
2. `backend/app/api/v1/endpoints/core/rgpd.py` :
   - `POST /rgpd/students/{student_id}/anonymize/` — `@limiter.limit("5/minute")`, `require_permission("rgpd:write")` (existante, dans `SENSITIVE_PERMISSIONS` → révocation vérifiée ; rôles : DIRECTOR `security.py:807`, SUPER_ADMIN), `tenant_id = resolve_current_tenant_id(...)` obligatoire (SUPER_ADMIN sans tenant → 403, pas de portée globale), corps `{reason: str 3..2000, legal_request_reference?: str}` ;
   - transaction unique : service → `log_audit(action="RGPD_STUDENT_ANONYMIZE", resource_type="STUDENT", resource_id=student_id, details={reason, compteurs par table, nb objets})` **sans PII** → `commit` ; si l'audit échoue (C8), choisir : vérifier l'insertion (`db.flush` + relecture) et lever 500 avec rollback — à acter en D6 ;
   - suppression des objets stockés **après** commit (`storage_client.delete_file`, `core/storage.py:147/463`), échec journalisé (ERROR, sans PII) et compté dans un 2e audit `RGPD_STUDENT_OBJECTS_PURGE` — jamais d'`except: pass` ; ne supprimer une clé photo que si aucune autre ligne `students` du tenant ne la référence (la clé n'a pas de préfixe tenant) ;
   - `GET /rgpd/students/{student_id}/export/` — `require_permission("rgpd:read")` + tenant, export JSON complet (inventaire §2, hors données d'autres personnes), audit `RGPD_EXPORT` `resource_type="STUDENT"` ; limite 5/minute.
3. `backend/app/core/cycle_routes.py` — **aucune modification** : préfixe `rgpd` déjà dans `DENY_PREFIXES` (`:296-310`), `is_classified` le couvre (`:319-322`) ; vérifier par `tests/test_cycle_route_classification.py`.
4. `src/pages/admin/RGPDPanel.tsx`, `src/lib/gdpr-service.ts` — recherche d'élève par matricule, confirmation forte (saisie du matricule), affichage « irréversible » ; i18n 5 locales.
5. RBAC 3 sources (C9) : ajouter `rgpd:read/write` dans `src/lib/permissions.ts` et `docs/PERMISSIONS_MATRIX.md` ; aucune nouvelle permission backend (sauf si D2 retient une permission dédiée `rgpd:anonymize_student` → `ROLE_PERMISSIONS` + `SENSITIVE_PERMISSIONS`).
6. Docs : `docs/SECURITY_MODEL.md` §7, `DATA_QUALITY_REPORT.md` (lacune close), `docs/STATUT_ACTUEL.md`.

**Migration** : aucune pour l'option B. Si le propriétaire veut un marqueur fiable (`students.anonymized_at`, `anonymized_by`) ou l'archivage (option C) : **une** nouvelle révision réversible et idempotente (`_column_exists`), une seule head, rédigée par **un seul responsable migrations** de la phase, jamais `alembic upgrade` hors CI/recette autorisée.

**Isolation tenant** : filtre `tenant_id` explicite sur chaque requête (RLS = 2e rempart) ; jamais `current_user["tenant_id"]` direct ; `card_uid` étant global, ne jamais rechercher l'élève par `card_uid`.

**Tests** (nouveau `backend/tests/test_rgpd_student_anonymize.py` + retrait du marqueur xfail dans `test_rgpd_student_without_account_gap.py:200`) :
- nominal 200 : identité/parents/photo/card_uid vidés, `date_of_birth` tronquée, factures + paiements **identiques** (instantané avant/après, montants `Decimal`) ;
- 401 sans jeton ; 403 `TENANT_ADMIN` (rgpd:read seul), `ACCOUNTANT`, `SECRETARY`, `TEACHER`, `PARENT` ;
- cross-tenant : DIRECTOR du tenant A sur élève du tenant B → 404 et ligne B inchangée ; SUPER_ADMIN sans tenant → 403 ;
- élève avec compte → 409, aucune modification ; élève actif → 409 (si D3) ; 2e appel → idempotent ;
- rollback : faute injectée après mise à jour de `students` (monkeypatch du service d'audit ou d'une requête liée) → 500, **aucune** colonne modifiée (relecture hors session) ; échec de `delete_file` après commit → 200 + audit d'échec, base cohérente ;
- audit : une ligne `RGPD_STUDENT_ANONYMIZE`, `details` sans nom/téléphone/email (assertion de non-présence) ;
- export : 200 complet pour le bon tenant, 403 rôle non autorisé, 404 cross-tenant, audit `RGPD_EXPORT` ;
- PostgreSQL obligatoire (RLS réel, `FOR UPDATE`) : CI uniquement, pas de suite lourde sur le VPS.

**Risques** : irréversible (restauration uniquement depuis B2) ; anonymisation d'un mauvais élève (homonymes) → confirmation par matricule ; reçus/rapports financiers affichant « Élève Anonymisé » ; suppression d'un objet partagé ; audit perdu (C8). **Rollback code** : revert du commit (aucune migration) ; données anonymisées non récupérables.

## 6. Écarts classés

- **P0** : C2 (aucune voie d'effacement pour un mineur sans compte) ; C4 (aucun droit d'accès/export pour ce même élève).
- **P1** : C3 (photo, carte, date de naissance non traitées même avec compte) ; C5 (export incomplet) ; C8 (audit RGPD non garanti) ; admissions et objets stockés hors périmètre RGPD.
- **P2** : C7 (durées codées en dur non validées) ; C9 (RBAC 3 sources) ; C10 (rôle inexistant dans le plan #799) ; pas de purge `audit_logs`.

## 7. Décisions humaines requises (propriétaire / juriste)

1. D1 — Option retenue (A, B, C, D ou combinaison) et périmètre exact des colonnes/tables.
2. D2 — Qui déclenche : DIRECTOR seul (`rgpd:write`) ou permission dédiée ; double validation ? TENANT_ADMIN exclu (décision du 2026-12-13, `security.py:745-747`) à confirmer.
3. D3 — Refuser l'élève encore `ACTIVE`/`SUSPENDED` ? Exiger `DROPPED_OUT`/`GRADUATED` ?
4. D4 — Textes libres : vider, purger ou conserver (`attendance.reason`, `incidents.description`, scores de risque, messages, notifications) ; **ne pas toucher** aux textes des pièces comptables sans avis juriste.
5. D5 — Durées de conservation : factures/paiements, notes/diplômes, présences, discipline, admissions, `audit_logs`, sauvegardes B2 (et suppression dans les sauvegardes : rotation ou non).
6. D6 — L'anonymisation doit-elle échouer si l'audit ne peut pas être écrit ?
7. D7 — Preuve de la demande : référence obligatoire d'une demande écrite du représentant légal (mineur) ? Conservation de cette preuve ?
8. D8 — `registration_number` et `date_of_birth` : conserver (bulletins, diplômes, réédition) ou pseudonymiser ?
9. D9 — Lien `parent_students` : conservé (le parent garde l'accès à l'historique financier) ou supprimé ?
10. D10 — Migration éventuelle (`anonymized_at`, archivage) et désignation du responsable migrations.
11. D11 — Feu vert explicite pour démarrer l'implémentation (workflow CLAUDE.md : PLAN → HUMAN VALIDATION).

## 8. Limites

- Aucun test exécuté (PostgreSQL non disponible sans lancer de conteneur, interdit) ; les résultats « 2 passed, 1 xfailed » cités viennent de `DATA_QUALITY_REPORT.md:89,141-143`, non rejoués.
- Inventaire établi par grep sur modèles ORM, `operational_tables.py` et `alembic/versions` ; le schéma réel de production/recette n'a pas été consulté (tables créées hors dépôt possibles).
- Format exact de `students.photo_url` (clé ou URL présignée) non vérifié : la dérivation de la clé d'objet est à confirmer avant toute suppression.
- Aucune analyse juridique : les durées et bases légales citées sont celles du code, pas des avis.
