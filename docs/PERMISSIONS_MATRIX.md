# Matrice des permissions — Onboarding, Settings, Levels, Subjects

Ce document existe parce que le backend et le frontend utilisent deux
vocabulaires de permissions différents, gérés dans deux fichiers séparés,
sans validation croisée automatique :

- Backend : `backend/app/core/security.py` → `ROLE_PERMISSIONS`, granularité
  `read` / `write` / `delete` par ressource (ex. `levels:write`).
- Frontend : `src/lib/permissions.ts` → `ROLE_PERMISSIONS`, granularité
  `read` / `manage` par ressource (ex. `levels:manage`), utilisé pour
  afficher/masquer les boutons et sections de l'UI.

Les deux ne partagent aucun code — un ajout de rôle ou de permission d'un
côté peut silencieusement désynchroniser l'autre. Ce document capture l'état
actuel constaté par lecture directe des deux fichiers (pas une spec — un
audit), pour les 4 zones prioritaires demandées : onboarding, settings,
levels, subjects.

## Rôles

Les 11 rôles définis côté backend (`ROLE_PERMISSIONS` dans
`backend/app/core/security.py`), tous repris à l'identique côté frontend
(`src/lib/permissions.ts`) :

`SUPER_ADMIN`, `TENANT_ADMIN`, `DIRECTOR`, `DEPARTMENT_HEAD`, `TEACHER`,
`STUDENT`, `PARENT`, `ALUMNI`, `STAFF`, `ACCOUNTANT`, `SECRETARY`.

`SUPER_ADMIN` a `"*"` côté backend (toutes permissions, `tenant_id` NULL,
niveau plateforme). Tous les autres rôles sont scopés à un tenant.

## Pages & endpoints concernés (zones auditées)

| Zone | Pages frontend | Endpoints backend |
|---|---|---|
| Onboarding | `src/components/onboarding/OnboardingWizard.tsx`, `SchoolWizard.tsx` | `POST /tenants/onboarding/levels/`, `POST /tenants/onboarding/subjects/`, `PATCH /tenants/onboarding/complete/` |
| Settings | `src/pages/admin/Settings.tsx`, `src/components/settings/SecuritySettings.tsx` | `GET/PATCH /tenants/settings/`, `GET/PATCH /tenants/security-settings/`, `GET/PATCH /tenants/men-guinea/`, `GET /tenants/men-guinea/rapport/` |
| Levels | `src/pages/admin/Levels.tsx` | `GET/POST/PATCH/DELETE /levels/` |
| Subjects | `src/pages/admin/Subjects.tsx` | `GET/POST/PATCH/DELETE /subjects/` |

## Convention de mapping

| Frontend (`manage`) | Backend équivalent le plus proche |
|---|---|
| `X:read` | `X:read` |
| `X:manage` | `X:write` **et** implicitement `X:delete` là où le backend a un `DELETE` (le frontend n'a pas de notion `delete` séparée pour ces 4 ressources) |
| *(absent)* | `X:import`, `X:export` — n'existent sur aucune des 4 ressources auditées ici |

`manage` n'est donc pas un simple alias de `write` : côté frontend il
recouvre write+delete pour une même ressource, alors que le backend garde
ces deux permissions distinctes. Aucune des 4 ressources auditées n'a de
permission `delete` dédiée côté backend (`levels`, `subjects`, `settings`,
onboarding) — `manage` == `write` en pratique ici.

## Onboarding (`POST /tenants/onboarding/levels/`, `/subjects/`, `PATCH /onboarding/complete/`)

| Rôle | Backend | Frontend | Cohérent ? |
|---|---|---|---|
| SUPER_ADMIN | `*` (tout) | toutes | ✅ |
| TENANT_ADMIN | `levels:write`, `subjects:write`, `settings:write` | `levels:manage`, `subjects:manage`, `settings:manage` | ✅ |
| Autres rôles | aucun accès onboarding | pas de route onboarding exposée | ✅ (onboarding n'est routé que pour TENANT_ADMIN/SUPER_ADMIN côté frontend) |

Pas d'incohérence constatée sur l'onboarding lui-même — les 3 endpoints
utilisent `require_permission("levels:write" | "subjects:write" |
"settings:write")`, exclusivement accordés à TENANT_ADMIN et SUPER_ADMIN.

## Settings (`GET/PATCH /tenants/settings/`, `/security-settings/`, `/men-guinea/`)

| Rôle | Backend | Frontend | Cohérent ? |
|---|---|---|---|
| SUPER_ADMIN | `*` | `settings:manage`, `tenant:manage` | ✅ |
| TENANT_ADMIN | `settings:read`, `settings:write` | `settings:manage`, `tenant:manage` | ✅ |
| DIRECTOR | `settings:read`, `settings:write` | `settings:read` seulement (pas `settings:manage`) | ⚠️ Le frontend reste **plus restrictif** que le backend sur les paramètres généraux : DIRECTOR peut PATCH `/tenants/settings/` via l'API mais l'UI ne lui montre aucun bouton d'édition. Pas un risque de sécurité, juste une fonctionnalité backend inutilisée — laissé tel quel. |
| DEPARTMENT_HEAD, TEACHER, STUDENT, PARENT, STAFF, ACCOUNTANT, SECRETARY | `settings:read` uniquement | pas de mapping `settings:*` dans leur liste frontend (accès implicitement lecture seule via les pages qui vérifient `settings:read`) | ✅ |

## Levels (`/admin/levels`, `POST/PATCH/DELETE .../levels/`)

| Rôle | Backend | Frontend | Cohérent ? |
|---|---|---|---|
| SUPER_ADMIN | `*` | `levels:manage` | ✅ |
| TENANT_ADMIN | `levels:read`, `levels:write` | `levels:manage` | ✅ |
| **DIRECTOR** | `levels:read`, `levels:write` ✅ (corrigé) | `levels:manage` | ✅ **Corrigé** — `levels:read`/`levels:write` ajoutés au rôle DIRECTOR dans `backend/app/core/security.py` pour aligner le backend sur ce que l'UI promettait déjà. Testé (`test_director_can_write_levels_and_subjects`). |
| DEPARTMENT_HEAD | aucune permission `levels:*` | aucune permission `levels:*` | ✅ (les deux sont cohérents : DEPARTMENT_HEAD ne gère pas les niveaux) |

## Subjects (`/admin/subjects`, `POST/PATCH/DELETE .../subjects/`)

| Rôle | Backend | Frontend | Cohérent ? |
|---|---|---|---|
| SUPER_ADMIN | `*` | `subjects:manage` | ✅ |
| TENANT_ADMIN | `subjects:read`, `subjects:write` | `subjects:manage` | ✅ |
| **DIRECTOR** | `subjects:read`, `subjects:write` ✅ (corrigé) | `subjects:manage` | ✅ **Corrigé** — même fix que pour `levels`. |
| **DEPARTMENT_HEAD** | `subjects:read`, `subjects:write` | `subjects:manage` | ⚠️ **Faux positif corrigé (2026-09)** — voir note ci-dessous. |
| TEACHER | `subjects:read` | pas de `subjects:manage` (lecture implicite via pages qui vérifient `subjects:read`) | ✅ |
| ALUMNI | `subjects:read` | pas de mapping frontend dédié | ✅ (pas de page Subjects exposée aux alumni) |

> ⚠️ **Correction méthodologique (institutional-readiness audit, 2026-09)** :
> la ligne DEPARTMENT_HEAD ci-dessus était marquée ✅ en comparant uniquement
> les *noms* de permission entre les deux fichiers — sans vérifier laquelle
> l'endpoint réel (`backend/app/api/v1/endpoints/academic/subjects.py`)
> vérifiait vraiment. En réalité, ce routeur contrôlait `settings:write` sur
> tous ses endpoints d'écriture, jamais `subjects:write` — un fait invisible
> à un audit qui ne compare que les deux `ROLE_PERMISSIONS`. Résultat concret :
> DEPARTMENT_HEAD avait bien `subjects:write` dans `ROLE_PERMISSIONS`
> (permission jamais vérifiée par aucun endpoint — morte), mais seulement
> `settings:read` (pas `settings:write`) — donc son bouton "modifier une
> matière", pourtant affiché par le frontend, retournait 403 à chaque clic.
> **Corrigé** en changeant les 5 vérifications d'écriture de `subjects.py`
> vers `subjects:write` (les lectures restent sur `settings:read`,
> volontairement non modifiées — voir le commentaire en tête de ce fichier).
> Testé : `test_department_head_can_write_subjects` et
> `test_teacher_still_cannot_write_subjects` (`backend/tests/test_tenant_isolation.py`).
> **Leçon pour les audits futurs** : comparer les noms de permission entre
> frontend et backend ne suffit pas — il faut tracer jusqu'à l'endpoint réel
> pour savoir quelle chaîne `require_permission(...)` compte vraiment.

## Résumé des actions

- **Corrigé** : `levels:read`/`write`, `subjects:read`/`write`,
  `academic_years:read`/`write`, `terms:read`/`write`,
  `classrooms:read`/`write` ajoutés au rôle DIRECTOR côté backend
  (`backend/app/core/security.py`) — ces 5 ressources étaient déjà
  promises côté frontend (`*:manage`) mais bloquées en 403 côté API.
  Testé (`backend/tests/test_tenant_isolation.py`).
- **Non corrigé, volontairement** : DIRECTOR reste sans `settings:manage`
  côté frontend malgré `settings:write` côté backend — asymétrie inverse
  (backend plus permissif que l'UI), sans risque de sécurité, laissée telle
  quelle en attendant une décision produit sur si DIRECTOR doit éditer les
  paramètres généraux depuis l'interface.
- Étendre cet audit aux autres modules (finance, RH, communication) dans une
  passe ultérieure si besoin.

## Audit institutionnel 2026-09 — modules couverts

Suite de l'audit initial (onboarding/settings/levels/subjects), même
méthode appliquée à chaque module de la liste "À auditer ensuite"
ci-dessous. Vraies failles trouvées et corrigées :

- **RH** (PR #159, **P0**) — `hr.py` : tous les endpoints RH/paie/contrats/
  congés ne dépendaient que de `get_current_user()`, aucune permission —
  n'importe quel utilisateur authentifié du tenant pouvait lire/modifier
  les données RH de tout le monde. Corrigé avec `require_permission
  ("hr:read"/"hr:write")`.
- **Messages** (PR #160, #165) — `communication.py` : création/suppression
  d'annonces ouvertes à tout rôle (#160) ; réactions aux messages
  consultables/ajoutables hors de la conversation d'appartenance, sans
  vérification de participation (#165).
- **Bulletins** (PR #162) — `school_life.py::generate_smart_report_card` :
  un élève/parent authentifié pouvait consulter le bulletin de n'importe
  quel autre élève via un `student_id` arbitraire.
- **Parents** (PR #163) — `parents.py` : `GET /parents/` (annuaire complet :
  nom, email, téléphone, adresse, enfants liés) sans aucune permission ;
  `GET /parents/students/{id}/parents/` sans vérification de propriété
  pour le rôle PARENT.
- **Enseignants** — `teachers.py` : gate sur `settings:write` au lieu d'un
  nom de permission dédié, mais même ensemble de rôles au final
  (TENANT_ADMIN/DIRECTOR) que ce qu'attend le frontend — pas de vraie
  faille, juste un nommage incohérent, laissé tel quel.
- **Élèves** — `students.py` : sain (chaque endpoint sur `students:read`/
  `students:write` ; les 2 endpoints self-scopés — dashboard, contacts
  de messagerie — n'exposent que les données du user courant).
- **Alumni** (module découvert en creusant "Messages"/"Élèves", pas dans
  la liste initiale) (PR #164) — `alumni.py` : `student_id` fourni par le
  client faisait autorité pour lire/écrire les candidatures et demandes
  de mentorat d'un autre élève ; deux bugs fonctionnels préexistants
  découverts en testant contre PostgreSQL réel (contrainte `ON CONFLICT`
  manquante bloquant 100% des candidatures, colonne `goals` inexistante
  cassant silencieusement la liste des demandes de mentorat).

Modules vérifiés sains (déjà correctement gatés `require_permission`,
aucun changement nécessaire) : **Journaux d'audit** (`audit.py`),
**Imports/Exports** (`imports.py` — templates de téléchargement
délibérément ouverts, preview/confirm gatés sur `students:write`/
`users:write`), **departments.py** (auto-scopé par appartenance au
département, pas de `require_permission` mais pas de fuite non plus).

> ⚠️ **Faux positif corrigé (2026-09), même défaut méthodologique que pour
> `subjects`/DEPARTMENT_HEAD ci-dessus** : **Finance/Paiements/Factures**
> avaient été marqués "sains" ici en vérifiant que chaque endpoint avait
> bien un `require_permission(...)`, sans vérifier lequel exactement ni si
> les rôles que le frontend expose s'alignaient dessus. En réalité :
> `AdminLayout.tsx` affiche à **DIRECTOR** le lien "Finances" (permission
> frontend `fees:read`, bien accordée), qui appelle `useFees` →
> `GET /payments/fees/` → gardé côté backend par `payments:read`
> (`payments.py::list_fees`) — que DIRECTOR n'a jamais eu dans
> `ROLE_PERMISSIONS` (seulement `finance:read`, une chaîne **jamais
> vérifiée nulle part** dans le backend : `grep -rn 'require_permission("finance'
> backend/app/` ne renvoie rien). Un DIRECTOR qui clique sur son propre
> lien "Finances" obtenait un 403. **Corrigé** en ajoutant `payments:read`
> (lecture seule, comme le frontend) au rôle DIRECTOR dans
> `backend/app/core/security.py`. Testé : `test_director_can_list_fees` /
> `test_director_cannot_create_fee`
> (`backend/tests/test_director_finance_read_access.py`), le second
> confirmant qu'aucun droit d'écriture n'a été accordé en trop.
> ACCOUNTANT (déjà `payments:read`/`write` mais pas `invoices:*`/`fees:*`
> explicitement) reste correct dans les faits : ces deux permissions ne
> sont vérifiées nulle part non plus, `payments:*` couvre déjà tous les
> endpoints réels de factures/frais (`aliases.py`, `payments.py`).

Méthodologie retenue pour la suite : ne jamais se fier à la seule présence
de `require_permission(...)` — vérifier aussi (1) que le jeu de rôles
qu'il autorise correspond à ce que montre le frontend, et (2) pour tout
endpoint prenant un identifiant en paramètre (`student_id`, `message_id`,
`conversation_id`...), qu'il existe une vérification de propriété/
participation quand le rôle appelant n'est pas un rôle "staff" à accès
large. Écrire les tests de régression contre PostgreSQL réel (pas
seulement SQLite, où plusieurs tables opérationnelles n'existent même
pas) — c'est ce qui a révélé les deux bugs fonctionnels d'alumni.py.

## Balayage complet de la navigation admin (2026-09) — 3 bugs de plus, même famille

Suite directe de la correction Finance/DIRECTOR ci-dessus : chaque élément
de `AdminLayout.tsx` tracé jusqu'à son endpoint backend réel (pas juste
comparaison de noms), avec un focus sur les rôles à permissions étroites
(DIRECTOR, DEPARTMENT_HEAD, STAFF, SECRETARY, ACCOUNTANT, TEACHER — les
rôles où ce genre de trou apparaît, SUPER_ADMIN/TENANT_ADMIN ayant
quasiment tout). 3 nouveaux 403-sur-son-propre-lien confirmés et corrigés :

- **DIRECTOR** sur `/admin/schedule` (`schedule:read` frontend accordé,
  mais `GET /schedule/` exige `schedule:read` côté backend — absent) et
  sur `/admin/elearning` (`homework:read` frontend accordé, mais
  `GET /analytics/elearning/courses/`+`.../enrollments/` exigent
  `homework:read` côté backend — absent).
- **DEPARTMENT_HEAD** sur `/admin/enrollments` (`enrollments:read`
  frontend, `GET /enrollments/` exige `enrollments:read` backend —
  absent) et sur `/admin/elearning` (même bug que DIRECTOR ci-dessus).
- **STAFF** sur `/admin/enrollments` (même bug que DEPARTMENT_HEAD ;
  `enrollments:write` ajouté aussi car le frontend accorde à STAFF
  `enrollments:create/update/manage`, impliquant des actions d'écriture
  sur cette même page).

**Corrigé** : `schedule:read`/`write` + `homework:read` ajoutés à DIRECTOR ;
`homework:read` + `enrollments:read` ajoutés à DEPARTMENT_HEAD ;
`enrollments:read`/`write` ajoutés à STAFF (`backend/app/core/security.py`).
Testé : `backend/tests/test_permissions_sweep_2026_09.py` (5 tests,
chacun confirmé 403 avant le fix / 200 après en repassant temporairement
sur l'état pré-correctif).

**Reste du balayage, confirmé sain** : `admissions:read`, le groupe
`students:read` (élèves/listes de classe/gamification/carrières),
`teachers:read` (en réalité `users:read`), `grades:read`/`report_cards:read`,
`academic_years:manage`/`terms:manage`/`faculties:manage`/`departments:read`/
`rooms:read` côté DIRECTOR, `users:read` (alumni/utilisateurs),
`users:update` sur `/admin/hr` (en réalité `hr:read`/`write`) —
tous cohérents de bout en bout entre les deux vocabulaires.

**Une trouvaille corrigée dans le même correctif, hors de la famille
403 ci-dessus** : `/admin/data-import` était gaté sur
`permission: "students:write"` dans `AdminLayout.tsx`, une valeur qui
**n'existe dans aucun rôle** de `src/lib/permissions.ts` (probable faute
de frappe pour `students:import`, la valeur réellement accordée à
SUPER_ADMIN/TENANT_ADMIN/DIRECTOR/STAFF) — ce lien était donc invisible
pour **tous les rôles**, y compris TENANT_ADMIN/SUPER_ADMIN. Pas un 403
(personne ne pouvait même cliquer dessus), mais un lien mort. Corrigé en
remplaçant par `students:import`.

**`/admin/teacher-hours` traité séparément (2026-09-24)** : `GET`/`POST
/hr/teacher-work-hours/` n'existaient nulle part dans le backend — un 404
pour tous les rôles, pas une divergence de permission — et la table
`teacher_work_hours` elle-même n'existait pas non plus :
`academic/departments.py::department_teachers` la référence déjà en SQL
brut pour un total d'heures mensuel et aurait 500 dès sa première exécution
réelle, et `analytics.py` mockait `total_teacher_hours`/`active_teachers`
à 0 avec un commentaire explicite notant l'absence de la table. Corrigé :
table ajoutée (`app/core/operational_tables.py`, RLS automatique via le
sweep générique), endpoints `GET`/`POST /hr/teacher-work-hours/` ajoutés
(`hr.py`), gatés sur un nouveau couple `teacher_progress:read`/`write`
plutôt que sur `hr:read`/`write` (le frontend accorde déjà
`teacher_progress:read` à TENANT_ADMIN/DIRECTOR/DEPARTMENT_HEAD/STAFF/
SECRETARY pour ce nav item — réutiliser `hr:read` aurait aussi donné à
DEPARTMENT_HEAD l'accès aux fiches de paie et contrats de tout le
personnel, hors de son périmètre). Testé :
`backend/tests/test_teacher_work_hours.py` (8 tests, Postgres réel).

**`/admin/bookings` traité séparément (2026-09-24)** : `GET`/`POST
/school-life/bookable-resources/` et `.../bookings/` — même famille de 404
que teacher-hours ci-dessus. Corrigé : tables `bookable_resources`/
`bookings` ajoutées (RLS automatique via le sweep générique), endpoints
CRUD + vérification d'anti-chevauchement ajoutés (`school_life.py`), gatés
sur `school_life:read`/`write` — déjà accordé à TENANT_ADMIN/TEACHER, mais
manquant à DIRECTOR/DEPARTMENT_HEAD/SECRETARY alors que le frontend leur
accorde déjà `rooms:read` pour ce même nav item (`src/lib/permissions.ts`).
Testé : `backend/tests/test_bookings.py` (12 tests, Postgres réel,
incluant le rejet 409 d'un créneau déjà réservé).

**Nouveau balayage complet d'AdminLayout.tsx (2026-09-25)**, même méthode,
limité aux 6 rôles qui atteignent réellement ce layout
(`src/App.tsx` : SUPER_ADMIN/TENANT_ADMIN/DIRECTOR/STAFF/ACCOUNTANT/
SECRETARY) — 3 nouvelles instances trouvées, DIRECTOR ayant déjà été
corrigé pour schedule dans `test_permissions_sweep_2026_09.py` mais pas
STAFF/SECRETARY qui ont pourtant le même droit frontend :

- **STAFF, SECRETARY** sur `/admin/schedule` (frontend `schedule:read`) :
  `GET /schedule/` exige `schedule:read` côté backend, absent des deux
  rôles. Corrigé (`schedule:read`/`write` ajoutés aux deux).
- **STAFF** sur `/admin/scan` (scanner QR de présence, frontend
  `attendance:read`) : la vraie action de la page, `POST
  /school-life/check-ins/`, est gardée par `school_life:write`
  (`_can_access_checkin_for_student()`, `school_life.py`) — STAFF n'avait
  ni `school_life:read` ni `school_life:write`, donc chaque scan échouait
  en 403 malgré la page visible. Corrigé (`school_life:read`/`write`
  ajoutés à STAFF).
- **STAFF, ACCOUNTANT, SECRETARY** sur `/admin/analytics`,
  `/admin/decision-support`, `/admin/ministry-reporting` (frontend
  `dashboard:admin`) : tous les appels KPI (`analytics.py`) exigent
  `analytics:read`, qu'aucun des trois rôles n'avait. La page
  `/admin` (tableau de bord standard) utilise le même `dashboard:admin`
  mais dégrade silencieusement (fallback à 0 dans `src/queries/
  dashboard.ts`) — symptôme plus discret du même trou, mentionné pour
  mémoire mais non bloquant. Corrigé (`analytics:read` ajouté aux trois
  rôles).

Balayage exhaustif du reste des nav items d'AdminLayout (Levels,
AcademicYears, Terms, Campuses, Classrooms, Programs, Faculties,
Semesters, Departments, Certificates, Finances/AccountingExports,
Inventory/Orders, Announcements, Security/AuditLogs, AdvancedExports,
DataImport, HumanResources, Users/Teachers, AlumniMentors/Requests,
Bookings, Events/Clubs/Badges, Messages, KioskDevices/PublicPages/
DataQuality) confirmé sain pour ces 6 rôles — aucune autre divergence
frontend/backend trouvée, et aucun permission frontend orpheline (repeat
du bug `students:write`/`students:import`). Testé :
`backend/tests/test_permissions_sweep_2026_09_25.py` (6 tests, Postgres
réel, chacun confirmé 403 avant le fix / 200 après en repassant
temporairement sur l'état pré-correctif).

## Balayage des interfaces TEACHER/STUDENT/PARENT/ALUMNI (2026-09-26)

Suite directe du balayage d'AdminLayout ci-dessus : ces 5 interfaces
(`DepartmentLayout`, `TeacherLayout`, `StudentLayout`, `ParentLayout`,
`AlumniLayout`, plus un contrôle de `SuperAdminLayout`) ne gatent pas
leurs liens sur une chaîne de permission frontend comme AdminLayout —
l'accès à la page est purement basé sur le rôle (`ProtectedRoute
allowedRoles=[...]`, `src/App.tsx`). Le bug de cette famille prend donc
une forme différente : la page, visible pour le rôle, appelle un
endpoint backend qui soit n'existe pas du tout (404), soit manque une
vérification de propriété. 4 bugs confirmés et corrigés :

- **TEACHER** sur `/teacher/session-attendance` ("Badges", le scanner QR
  de présence) : `POST .../check-ins/sessions/start/`, `PATCH
  .../sessions/{id}/end/` et `GET .../check-ins/badges/?qr_code_data=...`
  n'existaient nulle part — la fonctionnalité entière (démarrer une
  session, scanner un badge, la terminer) était un 404 à chaque étape.
  Corrigé : les deux endpoints de cycle de vie de session ajoutés
  (`school_life.py`), colonnes `subject_id`/`start_time`/`end_time`
  ajoutées à `check_in_sessions` (`operational_tables.py`, migration
  additive), et un nouvel endpoint de résolution de badge ajouté — à ne
  pas confondre avec `GET /school-life/badges/`, qui liste des badges de
  gamification sans rapport ; le vrai identifiant scannable est
  `students.card_uid` (déjà utilisé par le flux kiosque,
  `kiosk.py::kiosk_scan`).
- **STUDENT** sur `/student/careers` (onglet Mentors) : le frontend
  appelait `GET /alumni/admin/mentorship-requests/` — l'endpoint
  **admin**, gardé sur `users:read`, que STUDENT n'a jamais — pour
  afficher ses propres demandes de mentorat. 403 sur sa propre page.
  Corrigé côté frontend uniquement (`studentsService.ts`) : appel du
  point d'entrée self-scopé existant `GET /alumni/mentorship-requests/`,
  qui ignore déjà tout `student_id` fourni par le client et se limite à
  l'appelant.
- **Ventes / historique des commandes (2026-11-11)** — `GET
  /inventory/orders/{id}/items/` exige `inventory:read`,
  `POST /inventory/orders/{id}/cancel/` exige `inventory:write` (mêmes
  permissions que la liste et la création de vente) ; commande d'un autre
  établissement → 404.
- **PARENT** sur `/parent/messages` et `/parent/appointments` : les deux
  pages appelaient chacune un endpoint différent (`/parents/children-
  teachers/` et `/parents/teachers/` respectivement) — aucun des deux
  n'existait. Sur Messages, l'échec était silencieux (avalé par un
  try/catch retournant `[]`) : un parent ne pouvait jamais voir un seul
  enseignant à qui écrire. Sur Appointments, le sélecteur d'enseignant
  restait vide. Corrigé par un unique nouvel endpoint `GET /parents/
  children-teachers/` (scopé aux enseignants des classes des propres
  enfants de l'appelant, via `teacher_assignments` joint sur les
  inscriptions actives — même schéma de jointure que
  `departments.py::department_teachers`), et les deux pages pointées
  dessus.
- **Carrières / mentorat (2026-11-11)** — `PATCH /alumni/admin/mentorship-requests/{id}/`
  exige `users:write` (TENANT_ADMIN, DIRECTOR) ; même établissement (sinon
  404). Candidatures et demandes de mentorat sont toujours attribuées à la
  fiche élève de l'appelant (`students.user_id`), jamais au `student_id`
  fourni par le client ; un compte sans fiche élève reçoit 403.
- **Rendez-vous parents-enseignants (2026-11-11)** — aucune nouvelle
  permission. Côté enseignant (`/school-life/appointment-slots/…`,
  `school_life:read` / `school_life:write`) : un enseignant ne crée, ne
  supprime et ne voit que **ses** créneaux et rendez-vous ; un titulaire de
  `settings:write` (direction / administration) agit pour tout enseignant de
  l'établissement. Côté parent (`/parents/appointments/…`,
  `/parents/appointment-slots/`, `me:read` + rôle PARENT obligatoire) :
  réservation uniquement pour un enfant rattaché (`parent_students`, sinon
  403), annulation uniquement de ses propres rendez-vous (sinon 404).
  Enseignant, date et heure sont lus dans le créneau de l'établissement,
  jamais pris du client. Tests : `backend/tests/test_appointments_end_to_end.py`,
  parcours E2E 16.
- **ALUMNI** (faille de sécurité) sur `GET /alumni/document-requests/
  {id}/history/` : la vérification de propriété acceptait `tenant_id =
  :tenant_id` comme alternative à la possession de la demande — ce qui
  admet N'IMPORTE QUEL utilisateur authentifié du tenant (un autre
  ALUMNI, un STUDENT, un PARENT...), pas seulement le personnel, malgré
  le commentaire du code affirmant l'inverse. Un utilisateur curieux
  pouvait lire l'historique d'actions (changements de statut, notes de
  validation) de la demande de document d'un autre alumnus. Corrigé :
  la vérification alternative est maintenant `user_has_permission(...,
  "users:read")`, la permission que le commentaire décrivait réellement.

Testé : `backend/tests/test_teacher_student_parent_alumni_2026_09_26.py`
(10 tests, Postgres réel, chacun confirmé en échec avant le fix — sauf
les 3 cas déjà sains par construction — puis en succès après) et
`src/features/students/services/__tests__/studentsService.test.ts`
(2 nouveaux tests couvrant le bon point d'entrée appelé).

**Hors périmètre de ce correctif, mis en tâche de suivi séparée** :
`/department/reports`, `/department/alerts-history` et une partie de
`/department/calendar` (DEPARTMENT_HEAD) appellent des endpoints
`/department-portal/members/`, `/department-portal/reports/stats/` et
`/department-portal/alerts/*` qui n'existent nulle part — une
fonctionnalité d'alertes entière à concevoir, pas un simple ajout de
permission (toujours en attente).

## Rattachement des check-ins QR à leur session (2026-09-26)

Suite du correctif TEACHER/STUDENT/PARENT/ALUMNI ci-dessus (PR #236) :
le scanner QR (`ClassSessionAttendance.tsx`) envoyait et lisait déjà un
`session_id` sur chaque check-in, mais `student_check_ins` (un vrai
modèle ORM, contrairement à `check_in_sessions` qui est une table
opérationnelle en SQL brut) n'avait pas cette colonne — Pydantic
ignorait silencieusement le champ à l'écriture, et la requête de lecture
l'ignorait aussi. Chaque check-in était donc enregistré sans lien avec
sa session, et le compteur "présents" affiché pour une session en cours
incluait en réalité tous les check-ins jamais faits pour le tenant.

Corrigé par une migration Alembic additive (`20260926_0001`, colonne
nullable, sans contrainte de clé étrangère vers `check_in_sessions` — ce
tableau opérationnel est créé au démarrage de l'application, pas par
Alembic, donc une FK au niveau base de données créerait un risque
d'ordre d'exécution ; la relation reste appliquée au niveau applicatif
uniquement), le modèle/schéma/CRUD/endpoint mis à jour en conséquence.
Aucun changement frontend nécessaire (le scanner envoyait déjà le bon
champ). Testé :
`backend/tests/test_check_in_session_scoping_2026_09_26.py` (2 tests,
PostgreSQL réel, confirmés en échec avant le correctif puis en succès
après ; migration testée dans les deux sens — upgrade et downgrade —
sur une base entièrement neuve).

## Construction du backend Rapports/Alertes du chef de département (2026-09-26)

Dernier point laissé en suspens par le balayage TEACHER/STUDENT/PARENT/
ALUMNI (PR #236) : les pages "Rapports & Statistiques" et "Historique
des Alertes" de DEPARTMENT_HEAD (`/department/reports`,
`/department/alerts-history`, et une partie de `/department/calendar`)
appelaient des endpoints qui n'existaient nulle part — `GET
/department-portal/members/`, `GET .../reports/stats/`, `POST
.../alerts/send/`, `POST .../alerts/` et `GET .../alerts/`. Contrairement
au reste de l'audit, ce n'était pas un simple oubli de permission mais
une fonctionnalité jamais construite côté serveur.

Construit à partir des données déjà exposées par ce routeur
(`teacher_assignments`, `enrollments`, `attendance`, `grades`, `exams`,
`classroom_departments`) plutôt qu'un nouveau système :

- `GET /members/` : résout le département de l'appelant, dans la forme
  `[{department_id, departments: {...}}]` que les 3 pages attendent
  depuis toujours — tout `user_id`/`tenant_id` fourni par le client est
  ignoré, comme sur chaque endpoint de ce routeur.
- `GET /reports/stats/` : agrège effectifs, présences (globales et par
  classe), moyenne des notes, examens et enseignants pour la période et
  les classes demandées — les `class_ids` fournis par le client sont
  croisés avec les classes réelles du département de l'appelant
  (`_get_department_classroom_ids`), jamais utilisés tels quels.
- `POST /alerts/send/` : envoie l'alerte par email **au chef de
  département appelant lui-même** via `EmailSender` (le service déjà
  utilisé pour les alertes de plateforme et les rappels de paiement) —
  `departmentId`/`tenantId` envoyés par le frontend sont ignorés,
  re-dérivés de la session authentifiée ; répond `email_sent: false`
  sans erreur si aucun fournisseur d'email n'est configuré (même
  convention que l'alerte de santé plateforme existante).
- `POST /alerts/` / `GET /alerts/` : persistent et listent l'historique
  dans une nouvelle table opérationnelle `department_alerts`, strictement
  scopée au département de l'appelant.

**Bug préexistant découvert au passage, hors périmètre de ce correctif
(tâche de suivi séparée)** : `GET /department-portal/attendance/`
(page "Présences" du chef de département, déjà existante) interroge la
table `attendance` avec des noms de colonnes (`class_id`, `notes`) qui
n'existent pas sur la table réelle (`classroom_id`, `reason`) — cet
endpoint plante très probablement en 500 sur PostgreSQL réel. Non corrigé
ici pour ne pas élargir le périmètre de ce correctif.

Testé :
`backend/tests/test_department_alerts_and_reports_2026_09_26.py`
(7 tests, PostgreSQL réel, isolation entre départements vérifiée
explicitement pour les statistiques et l'historique d'alertes ; chacun
confirmé en échec avant le correctif puis en succès après).

## Correction de `GET /department-portal/attendance/` (2026-09-26)

Bug trouvé au passage lors de la construction du backend Rapports/Alertes
ci-dessus, corrigé séparément comme annoncé : cet endpoint (page "Suivi
des présences" du chef de département, déjà existante) interrogeait la
table `attendance` réelle avec des noms de colonnes (`a.class_id`,
`a.notes`) qui n'existent pas dessus — les vraies colonnes sont
`classroom_id` et `reason` (`app/models/attendance.py`). Chaque appel
levait `UndefinedColumn` et renvoyait un 500 sur PostgreSQL réel ; ce
défaut ne se voyait pas sur la suite de tests SQLite par défaut, d'où son
passage inaperçu. Corrigé en alignant les deux occurrences de `class_id`
sur `classroom_id` et `notes` sur `reason`, en conservant `notes` comme
nom de champ dans la réponse JSON (c'est ce que `DeptAttendanceRecord`/
`DepartmentAttendance.tsx` attendent déjà côté frontend — aucun
changement frontend nécessaire).

Testé :
`backend/tests/test_department_attendance_column_fix_2026_09_26.py`
(2 tests, PostgreSQL réel, confirmés en échec — 500 — avant le correctif
puis en succès après, y compris avec le filtre `classroom_id`).

## Fiabilisation de `test_operational_indexes.py` en isolation (PR #240, 2026-09-27)

En creusant les "18 échecs PostgreSQL préexistants" mentionnés dans
plusieurs correctifs précédents de cette même piste d'audit, il s'est
avéré qu'ils n'ont jamais été réels : le workflow CI
(`.github/workflows/ci.yml`, job "Backend Tests (PostgreSQL)") exécute
`alembic upgrade head` avant `pytest`, ce que la reproduction locale
utilisée jusqu'ici omettait — elle ne faisait que
`Base.metadata.create_all()`. Avec `alembic upgrade head` réellement
appliqué, la suite complète passe à 0 échec (1628 passed / 18 skipped
avant ce correctif). L'historique CI confirme 5 exécutions vertes
consécutives sur les 5 derniers merges.

Un seul bug réel de fragilité de test (inoffensif en CI, seulement visible
en exécution isolée/locale) a été trouvé et corrigé au passage :
`test_operational_indexes.py` appelait `ensure_operational_tables(engine)`
enveloppé dans un `try/except Exception: pass` qui masquait un échec de
setup réel quand ce fichier tournait seul ou en premier dans une session
(le schéma ORM, dont dépendent les FK du DDL brut, n'existait pas encore).
Corrigé en appelant `get_test_client()` avant d'importer `engine`
(garantit `Base.metadata.create_all()`), et en retirant le `try/except`
qui n'avait plus lieu d'être.

Testé : suite complète (1628 passed / 18 skipped / 0 failed, `alembic
upgrade head` appliqué) avant et après le correctif ; suite SQLite par
défaut (1183 passed) inchangée.

## Audit ID-paramètre : 9 fuites par absence de contrôle de propriété (PR #241, 2026-09-27)

Reprise de la méthodologie d'audit établie (chercher, pour chaque
endpoint accessible à un rôle restreint/auto-scopé — STUDENT, PARENT,
ALUMNI, ou TEACHER pour ses propres élèves —, si la ressource identifiée
par un paramètre d'URL est bien vérifiée comme appartenant à l'appelant,
au-delà du simple `tenant_id`). 9 failles réelles trouvées et corrigées,
avec suite de régression PostgreSQL réel dédiée (14 tests, chacun confirmé
en échec avant le correctif correspondant puis en succès après) :

- `operational/school_life.py::read_grades` et `::read_attendance`
  n'avaient **aucun** contrôle de permission (`Depends(get_current_user)`
  seul) — n'importe quel utilisateur authentifié, de n'importe quel rôle,
  pouvait omettre le filtre `student_id` et recevoir toutes les notes/
  présences du tenant. Corrigé avec `grades:read`/`attendance:read` et un
  scoping identique à celui d'`academic/grades.py::list_grades`.
- `academic/students.py::list_students` et `::get_student` n'avaient
  aucun scoping — un PARENT (`students:read`) pouvait lister/lire
  n'importe quel élève du tenant, pas seulement ses propres enfants.
  ALUMNI détenait aussi `students:read` sans aucun usage légitime
  (jamais consommé côté frontend) — retiré entièrement de
  `ROLE_PERMISSIONS["ALUMNI"]`, avec `attendance:read` (même raison).
- `academic/grades.py::list_grades` scopait déjà STUDENT/PARENT, mais un
  trou préexistant laissait ALUMNI (détient `grades:read` pour son propre
  bulletin) tomber dans la branche non filtrée — corrigé en intégrant
  ALUMNI au même helper de scoping. `::get_grade` et
  `::get_student_average` (routes par id) n'avaient aucun scoping du
  tout.
- `academic/homework.py::get_homework` renvoyait la soumission de
  **tous** les élèves (contenu, note, feedback) pour un id de devoir,
  quel que soit l'appelant.
- `finance/payments.py::get_payment_receipt` et
  `finance/payment_schedules.py::get_payment_schedule` récupéraient par
  id + tenant_id uniquement — un PARENT pouvait lire le reçu ou
  l'échéancier d'une autre famille en devinant/énumérant un id, alors que
  la liste des factures voisine scopait déjà PARENT à ses propres
  enfants.

Laissé délibérément hors périmètre, documenté dans la PR comme suivi de
sévérité moindre (pas une fuite vers un rôle non autorisé, mais un
dépassement de périmètre) : un TEACHER, disposant d'`attendance:write`
sur tout le tenant, pouvait modifier/supprimer la présence d'une classe
qui n'est pas la sienne (`PATCH`/`DELETE /attendance/{id}/` et le
`PUT /school-life/attendance/{id}/` miroir) — corrigé séparément
ci-dessous.

Testé : `backend/tests/test_ownership_scoping_2026_09_26.py` (14 tests,
PostgreSQL réel) ; suite complète (1642 passed / 18 skipped / 0 failed,
`alembic upgrade head` appliqué) et suite SQLite par défaut inchangées.

## Durcissement du périmètre TEACHER sur les présences (2026-09-27)

Suivi direct du point laissé en suspens dans le correctif ci-dessus : un
TEACHER détient `attendance:write` sur tout le tenant, donc sans ce
correctif n'importe quel enseignant pouvait modifier ou supprimer la
présence d'une classe qu'il n'enseigne pas — `PATCH`/
`DELETE /attendance/{id}/` (`academic/attendance.py`) et le
`PUT /school-life/attendance/{id}/` miroir
(`operational/school_life.py`). Pas une fuite vers un rôle non autorisé
(un enseignant peut déjà lire/écrire des présences en général), mais un
élargissement du périmètre au-delà du "mes propres classes" que
présente l'interface. Le `DELETE /school-life/attendance/{id}/` miroir
exige déjà `settings:write`, qu'un TEACHER ne détient jamais — non
concerné, aucun changement nécessaire.

Corrigé en réutilisant la table `schedule` (déjà utilisée pour la même
vérification par `operational/schedule.py::_can_view_roster` —
`schedule.teacher_id == appelant`) : un nouvel helper
`_teacher_may_modify` (dupliqué par fichier, même convention que
`_allowed_student_ids_for_caller`) vérifie qu'une ligne `schedule`
prouve que l'appelant enseigne bien la classe (`classroom_id`) de
l'enregistrement de présence visé. Les rôles privilégiés et les
enregistrements sans `classroom_id` (propriété indéterminable — données
anciennes) restent sans restriction, pour ne rien casser d'existant.

Testé : `backend/tests/test_teacher_attendance_scope_2026_09_27.py`
(7 tests, PostgreSQL réel, les 3 tests négatifs confirmés en échec avant
le correctif puis en succès après) ; suite complète (`alembic upgrade
head` appliqué) et suite SQLite par défaut inchangées, aucune régression.

## Endpoints de listage sans aucun contrôle de permission (2026-09-27)

Nouveau passage d'audit ciblant des modules jamais couverts jusqu'ici
(bibliothèque, clubs, inventaire/POS). Même classe de bug que les
correctifs précédents de cette piste : un endpoint `GET` de listage
n'avait **aucune** dépendance de permission (`Depends(get_current_user)`
seul), alors que les endpoints d'écriture sur la même ressource exigent
une vraie permission — 3 fichiers concernés :

- `operational/library.py::list_borrowers` (`GET /library/borrowers/`) :
  n'importe quel utilisateur authentifié du tenant pouvait lister tous
  les emprunteurs actifs (nom complet + email), sans lien avec ses
  propres emprunts. Corrigé avec `library:read` (actuellement détenu
  uniquement par `TENANT_ADMIN`) — `list_resources` (catalogue, sans
  PII) reste volontairement ouvert.
- `operational/clubs.py::list_memberships` (`GET /clubs/memberships/`) :
  même trou, renvoyait chaque adhésion (élève + club + rôle) sur tout le
  tenant. Corrigé avec `clubs:read` (`TENANT_ADMIN` uniquement) —
  `list_clubs` (catalogue des clubs) reste ouvert. **2026-11-12** :
  `clubs:read` accordé aussi à `DIRECTOR`, qui gère déjà clubs et membres
  (`settings:write`) mais dont la page Clubs répondait 403 (constat du
  parcours 09). `ACCOUNTANT`, `TEACHER` etc. restent refusés (testé).
- `operational/inventory.py::list_categories`/`list_items`/
  `list_transactions`/`list_orders` : même trou sur les 4 — `list_orders`
  renvoyait en plus l'historique d'achats de chaque élève (nom, matricule,
  montant) sur tout le tenant. Corrigé avec `inventory:read` (détenu par
  `TENANT_ADMIN`/`DIRECTOR`/`STAFF`/`ACCOUNTANT`/`SECRETARY` — aucun rôle
  restreint STUDENT/PARENT/TEACHER/ALUMNI ne le détient).

Testé : `backend/tests/test_no_permission_listing_endpoints_2026_09_27.py`
(9 tests — 6 négatifs confirmés en échec avant le correctif, en succès
après, via `git stash`) ; suite complète (`alembic upgrade head`
appliqué) et suite SQLite par défaut inchangées, aucune régression.

## Endpoints de listage sans aucun contrôle de permission — 3e balayage (2026-09-27)

Même famille de bug que la section "Balayage complet de la navigation
admin" ci-dessus et que la section homonyme déjà présente dans une PR
sœur ouverte le même jour (`fix/no-permission-listing-endpoints`) : un
`GET` de listage n'avait *aucune* dépendance de permission
(`Depends(get_current_user)` seul), alors que des routes sœurs sur la
même ressource exigent une vraie permission. Trouvé par un 3e balayage
systématique ciblant les fichiers d'endpoints jamais encore audités
cette session.

- `operational/incidents.py::list_incidents` (`GET /incidents/`) —
  aucun contrôle, alors que `create_incident`/`update_incident`/
  `resolve_incident`/`assign_incident` sur le même routeur exigent tous
  `settings:write`. N'importe quel utilisateur authentifié du tenant
  pouvait lire tout l'historique d'incidents en clair (titre,
  description, notes, `student_ids`, localisation, identité du
  rapporteur/résolveur), tenant-wide, paginé mais sans aucune
  restriction. Corrigé en alignant sur `settings:write`, exactement
  comme ses routes sœurs — `DIRECTOR` détient déjà `settings:write`
  (`backend/app/core/security.py`), donc aucune régression pour ce rôle.
- `operational/infrastructure.py::read_enrollments`
  (`GET /infrastructure/enrollments/`) — aucun contrôle, alors que sa
  propre route alias `aliases.py::list_enrollments_alias`
  (`GET /enrollments/`, qui sert les mêmes données) exige déjà
  `enrollments:read`. Corrigé en alignant sur `enrollments:read`, pour
  faire correspondre les deux chemins d'accès à la même ressource.
- `operational/communication.py::get_messaging_users`
  (`GET /communication/messaging/users/`) — aucun contrôle. N'importe
  quel utilisateur authentifié (STUDENT/PARENT/ALUMNI compris) pouvait
  énumérer id/nom/email/rôles de tous les utilisateurs du tenant. Le
  frontend n'appelle cette route que depuis des composants de
  composition de message réservés à l'admin
  (`AdminMessageComposer`/`ExternalMessageComposer`, rendus uniquement
  sur `/admin/messages` et `/admin/users`) ; corrigé en exigeant
  `users:read`, qui correspond à la sémantique réelle de la route
  ("lister tous les utilisateurs") et aux rôles déjà censés y accéder
  (`TEACHER` le détient déjà, par exemple).

Testé :
`backend/tests/test_incidents_enrollments_messaging_permissions_2026_09_27.py`
(10 tests — STUDENT/PARENT refusés sur les 3 routes, DIRECTOR/TEACHER
acceptés selon leurs permissions existantes ; PostgreSQL réel pour la
partie `incidents` (table opérationnelle SQL brute), les 6 tests
négatifs confirmés en échec avant le correctif puis en succès après) ;
suite complète (`alembic upgrade head` appliqué) et suite SQLite par
défaut, aucune régression.

## Fuite de secrets tenant via `GET /tenants/INFOS/` — 4e balayage (2026-09-27)

Trouvé par un 4e balayage systématique des fichiers d'endpoints jamais
encore couverts par les 3 précédents. Bug différent des sections
ci-dessus (pas une absence de permission sur une route de listage, mais
une seconde route qui re-expose un champ déjà identifié comme sensible
et déjà protégé ailleurs) mais avec le même niveau de gravité.

`tenant.settings` est un blob JSON plat partagé par tous les écrans de
paramétrage — il contient aussi de vrais secrets tiers (clés API
CinetPay/PayTech, mot de passe SMTP, jetons WhatsApp Cloud API, clé
Resend), lus directement par `app/services/payment_gateways.py`,
`app/services/notifications.py` et `operational/parents.py`.
`GET /tenants/settings/` avait déjà été corrigé pour retirer ces clés du
retour à quiconque ne détient pas `settings:write`
(`_TENANT_SETTINGS_SECRET_KEYS`, voir plus haut dans ce document). Mais
`GET /tenants/INFOS/` (`core/tenants.py::get_tenant_infos`) est une
seconde route, apparemment oubliée lors de ce premier correctif, qui
renvoie le même `tenant.settings` **sans aucune redaction ni aucun
contrôle de permission** (`Depends(get_current_user)` seul) — n'importe
quel utilisateur authentifié du tenant (STUDENT, PARENT, TEACHER…)
pouvait donc lire ces secrets en clair via cette route alternative.

Corrigé en appliquant exactement la même redaction que
`get_tenant_settings` : `_TENANT_SETTINGS_SECRET_KEYS` a été déplacé
avant les deux fonctions (au lieu d'être défini juste avant
`get_tenant_settings` seul) et est maintenant réutilisé par
`get_tenant_infos`, qui retire les clés secrètes du sous-objet
`settings` pour tout appelant qui ne détient pas `settings:write`. Pas
de nouveau contrôle `require_permission` ajouté (le frontend appelle
cette route pour tout utilisateur authentifié afin de lire des métadonnées
non sensibles comme le nom du tenant, la devise, etc. — `QuickEnrollmentDialog`
et d'autres composants), exactement la même approche que le correctif
précédent sur `/tenants/settings/`.

Testé : `backend/tests/test_tenant_settings_secret_redaction.py` étendu
avec une nouvelle classe `TestTenantInfosSecretRedaction` (12 tests au
total dans le fichier après extension) — mêmes rôles/scénarios que la
classe existante pour `/tenants/settings/`, adaptés à la structure
imbriquée (`body["settings"]`) de `/tenants/INFOS/` ; les 4 tests
négatifs confirmés en échec avant le correctif (`git stash` du
correctif) puis en succès après. Suite complète exécutée sur PostgreSQL
16 réel (`alembic upgrade head` appliqué) : 1701 passed/18 skipped ;
suite SQLite par défaut : 1218 passed/501 skipped ; aucune régression.

## Injection de FK inter-tenant sur les associations matière↔niveau/département/prérequis — 5e balayage (2026-09-28)

Trouvé par un 5e balayage systématique combinant recherche de fuites de
secrets (rien de nouveau trouvé — `billing.py`, `mfa.py`, `webhooks.py`,
`saas_enterprise.py`, `imports.py`, `kiosk.py` sont déjà correctement
scopés) et recherche d'IDOR/BOLA sur les endpoints à paramètre `{id}`
non encore couverts. Bug différent des sections précédentes : pas une
absence de permission ni une fuite de secret, mais l'absence de
vérification qu'un identifiant fourni par l'appelant appartient bien à
son propre tenant avant de l'utiliser comme clé étrangère.

`crud/academic.py::create_subject`/`update_subject` inséraient
`department_ids`/`level_ids`/`prerequisite_subject_ids` (fournis dans le
corps de la requête) tels quels dans les tables d'association
`subject_departments`/`subject_levels`/`subject_prerequisites`, et
`academic/subjects.py::assign_subject_to_level` insérait `subject_id`/
`level_id` (paramètres d'URL) de la même façon — sans aucune vérification
qu'ils appartiennent au tenant de l'appelant. `departments.id`/
`levels.id`/`subjects.id` sont des clés primaires globalement uniques
(pas des clés composites scopées par tenant), donc n'importe quel
TENANT_ADMIN/DEPARTMENT_HEAD détenant `subjects:write` dans son propre
tenant pouvait fournir l'UUID d'un département/niveau/matière d'un
**autre** tenant et créer une ligne d'association inter-tenant
persistante — exactement la même classe de bug déjà corrigée sur les
affectations d'enseignants (`_validate_assignment_fks` dans
`academic/teachers.py`) et l'inscription aux matières
(`_validate_student_and_subjects_in_tenant` dans `aliases.py`), mais
manquée ici.

Corrigé en ajoutant `crud/academic.py::_validate_subject_association_fks`
(même convention que `_validate_assignment_fks`) appelée en tout début de
`create_subject`/`update_subject`, levant une `ValueError` (convertie en
404 par les endpoints) si un `department_id`/`level_id`/
`prerequisite_subject_id` n'existe pas dans le tenant de l'appelant ; et
en ajoutant une vérification directe (requêtes ORM sur `Subject`/`Level`
filtrées par `tenant_id`) dans `assign_subject_to_level` avant l'insertion.
Impact réel limité à la pollution d'intégrité inter-tenant et à un oracle
d'existence faible (succès/échec de l'insertion) — les endpoints de
lecture (`get_subject_levels`, etc.) filtrent déjà correctement sur le
vrai `tenant_id` de la ligne d'association, donc ce bug ne permettait pas
en lui-même de lire le contenu d'un autre tenant.

Testé :
`backend/tests/test_subject_association_fk_validation_2026_09_28.py`
(9 tests — département/niveau/matière-prérequise d'un autre tenant
refusés sur `create_subject`, niveau d'un autre tenant refusé sur
`update_subject`, matière/niveau d'un autre tenant refusés sur
`assign_subject_to_level` ; les 6 tests négatifs confirmés en échec avant
le correctif puis en succès après, via `git stash`). Suite complète
exécutée sur PostgreSQL 16 réel (`alembic upgrade head` appliqué) : 1727
passed/1 skipped ; suite SQLite par défaut : 1244 passed/484 skipped ;
aucune régression.

## Injection de FK inter-tenant sur classes/semestres/salles préférées — 6e balayage (2026-09-28)

Suite directe de la section précédente : un 6e balayage systématique a
cherché la même classe de bug (identifiant fourni par l'appelant, référençant
une table à clé primaire globalement unique, utilisé comme clé étrangère
sans vérifier qu'il appartient au tenant de l'appelant) dans les zones
d'association/FK non encore couvertes. 4 nouvelles instances trouvées,
toutes dans `crud/academic.py` et ses endpoints :

- `create_classroom` (`POST /infrastructure/classrooms/`) — insérait
  `level_id`/`campus_id`/`program_id`/`academic_year_id`/`main_room_id`
  (tous des `TenantMixin` à PK globalement unique) et `department_ids`
  tels quels, sans aucune vérification. Corrigé avec un nouveau helper
  `_validate_classroom_fks` (même convention que
  `_validate_subject_association_fks`), appelé en tout début de
  `create_classroom`.
- `assign_subject_to_classroom`
  (`POST /infrastructure/classrooms/{class_id}/subjects/{subject_id}/`) —
  insérait `class_id`/`subject_id` (paramètres d'URL) sans aucune
  vérification. Corrigé avec des vérifications directes
  (`crud.get_classroom`/`crud.get_subject`) avant l'insertion, même
  pattern que le correctif de `assign_subject_to_level` (section
  précédente).
- `create_subject_preferred_room` (`POST /subject-preferred-rooms/`) —
  insérait `subject_id`/`room_id` tels quels. Corrigé par une
  vérification d'appartenance au tenant avant l'insertion/la
  déduplication.
- `create_semester` (`POST /semesters/`) — insérait `academic_year_id`
  tel quel. Corrigé par une vérification d'appartenance au tenant avant
  la création. `update_semester` n'est pas concerné : `SemesterUpdate` ne
  permet pas de modifier `academic_year_id`.

Dans chaque cas, une `ValueError` levée côté `crud/academic.py` est
convertie en 404 par l'endpoint, exactement comme pour le correctif
précédent sur les associations de matières.

Testé :
`backend/tests/test_classroom_semester_preferred_room_fk_validation_2026_09_28.py`
(15 tests — FK d'un autre tenant refusées sur les 4 endpoints, plus les
cas positifs (associations valides dans le même tenant acceptées) ; les
11 tests négatifs confirmés en échec avant le correctif puis en succès
après, via `git stash`). Suite complète exécutée sur PostgreSQL 16 réel
(`alembic upgrade head` appliqué) : 1742 passed/1 skipped ; suite SQLite
par défaut : 1259 passed/484 skipped ; aucune régression.

Non retenu comme correctif séparé (signalé pour information seulement) :
`create_faculty`/`update_faculty` acceptent aussi un `dean_id`
(`users.id`) non vérifié, mais l'impact se limite à une référence
d'affichage orpheline (nom du doyen), pas à une pollution structurelle
des données — laissé pour un futur balayage si jugé prioritaire.

## Périmètre TEACHER sur les inscriptions et les évaluations (2026-10-12)

Trouvé par les parcours E2E (`tests/e2e/journeys/`, voir
`docs/E2E_JOURNEYS.md`) : la saisie des notes était **impossible pour tout
enseignant**, pour deux gardes trop larges posées en 2026-09.

| Endpoint | Avant | Après |
|---|---|---|
| `GET /infrastructure/enrollments/` | `enrollments:read` (TEACHER ne l'a pas → 403 sur ses propres classes) | `enrollments:read`, **ou** TEACHER affecté à la classe demandée (`class_id` obligatoire) |
| `POST /assessments/` | `settings:write` (bouton « Nouvelle évaluation » enseignant → 403) | `settings:write`, **ou** TEACHER avec `grades:write` affecté à la classe — et à la matière si l'affectation en précise une |
| `PUT` / `DELETE /assessments/{id}/` | `settings:write` | idem ; pour `PUT`, droit requis sur l'évaluation actuelle **et** sur sa destination (pas de déplacement vers la classe d'un collègue) |

- Source du rattachement : voir la section suivante (règle unifiée
  affectation OU emploi du temps, 2026-10-12).
- `ROLE_PERMISSIONS` inchangé (aucune permission globale ajoutée au rôle
  TEACHER), donc `src/lib/permissions.ts` inchangé.
- Tests : `backend/tests/test_enrollments_teacher_scope.py` (6) et
  `backend/tests/test_assessments_teacher_scope.py` (9), PostgreSQL ; les
  cas positifs échouent sans le correctif, les refus (autre classe, autre
  matière, sans classe, autre établissement, autre rôle) passent dans les
  deux cas.
- Corrigé au passage : `GET /assessments/` ne renvoyait pas `class_id`,
  champ sur lequel la saisie des notes filtre — aucune évaluation ne
  s'affichait jamais (`tests/test_assessment_business_rules.py`).

## Périmètre TEACHER unifié : affectation OU emploi du temps (2026-10-12)

Une seule règle, `app/core/teacher_scope.py::teacher_teaches_class` : un
enseignant **enseigne une classe** s'il y est affecté (`teacher_assignments`)
**ou** s'il y a un créneau (`schedule`). Quand la matière compte
(évaluations), la ligne doit porter sur cette matière ou n'en préciser
aucune. Rôles privilégiés (SUPER_ADMIN, TENANT_ADMIN, DIRECTOR,
DEPARTMENT_HEAD, SECRETARY, STAFF) jamais restreints.

| Endpoint | Avant | Après |
|---|---|---|
| `POST /attendance/`, `POST /attendance/bulk/` | **aucune vérification de classe** (un enseignant pointait n'importe quelle classe) | enseignant limité à ses classes (403 sinon) |
| `PATCH` / `DELETE /attendance/{id}/`, `PUT /school-life/attendance/{id}/` | emploi du temps seul (affecté mais non planifié → 403 pour corriger sa propre saisie) | affectation OU emploi du temps |
| `GET /infrastructure/enrollments/`, écriture `/assessments/` (#305) | affectation seule | affectation OU emploi du temps |

Inchangé : enregistrement sans `classroom_id` (données anciennes) toujours
permissif en modification ; `ROLE_PERMISSIONS` et `permissions.ts` inchangés.

Tests : `backend/tests/test_teacher_scope_unified.py` (9 ; 5 échouent sans le
correctif, 4 témoins passent dans les deux cas) ; suites
`test_teacher_attendance_scope_2026_09_27.py`,
`test_enrollments_teacher_scope.py`, `test_assessments_teacher_scope.py`
inchangées et vertes.

## Périmètre PARENT sur les listes financières (2026-10-13)

Le rôle PARENT détient `payments:read` pour consulter les factures et
paiements de SES enfants. Seuls `GET /payments/invoices/` et les routes par
identifiant (reçu, échéancier) appliquaient cette règle ; quatre listes
renvoyaient les données de **toutes les familles de l'établissement** :

| Route | Données exposées |
|---|---|
| `GET /invoices/` (alias) | factures + nom, matricule, téléphone de l'élève |
| `GET /payments/payments/` | paiements |
| `GET /payments/export/` | export CSV des paiements |
| `GET /payment-schedules/` | échéanciers (montants, échéances, statut) |

Correctif : `app/core/parent_scope.py::parent_student_filter`, appliqué aux
cinq listes (dont `/payments/invoices/`, qui reprend la même règle). Un parent
non privilégié (sans rôle de `FINANCE_PRIVILEGED_ROLES`) ne voit que ses
enfants ; `student_id` d'une autre famille → 403 ; sans enfant lié → liste
vide. Aucun autre rôle non privilégié ne détient `payments:read`.
Tests : `backend/tests/test_parent_finance_scope.py` (26 cas).

## Capacités et services d'une école — 2026-12-27

| Route | Rôle | Effet |
|---|---|---|
| `GET /platform/tenants/{id}/capacity/` | SUPER_ADMIN (403 sinon) | limites, usage, état de WhatsApp, de l'e-mail et de l'IA (noms de réglages manquants, jamais une valeur) |
| `PATCH /platform/tenants/{id}/capacity/` | SUPER_ADMIN (403 sinon) | limites propres à l'école, activation de l'IA ; audit `UPDATE_CAPACITY` |

- Réglage dans `tenants.settings.platform_capacity`, clé protégée : une école ne peut pas l'écrire. Une limite propre survit au changement d'offre.
- Une limite propre d'élèves vaut pour la création, l'import et la conversion d'une admission. La limite d'**offre** reste
  contrôlée à la création individuelle seulement, comme avant.
- Enseignants (rôle TEACHER) et personnel (STAFF, SECRETARY, ACCOUNTANT) : contrôle à l'attribution du rôle et à l'import, 409 au-delà ;
  aucune limite tant que la plateforme n'en fixe pas.
- IA : quota mensuel (`tenant_quota_usage.ai_period`, mois UTC), 429 au-delà ; les réponses locales ne sont pas décomptées. IA coupée : 403.

Tests : `backend/tests/test_platform_capacity.py`.

## IA (`POST /ai/chat`, `POST /ai/audit`) — 2026-10-25

Chaque appel consomme le quota Groq partagé de la plateforme. Les deux routes
restent réservées à l'offre « pro » (`require_plan("pro")`).

| Route | Rôles autorisés | Limites |
|---|---|---|
| `POST /ai/chat` | **personnel de l'établissement** depuis le 2026-12-19 (`AI_CHAT_ROLES` : SUPER_ADMIN, TENANT_ADMIN, DIRECTOR, DEPARTMENT_HEAD, TEACHER, STAFF, ACCOUNTANT, SECRETARY ; 403 pour élève, parent, ancien élève, rôles ministériels et tout rôle inconnu). Plus de chatbot dans les espaces élève et parent ; module « ai » vérifié côté serveur (`education_paths.py`) | 20/min **par compte** ; message ≤ 4 000 caractères (sinon 422) ; historique tronqué aux 20 derniers tours, sans tour `system` fourni par le client |
| `POST /ai/audit` | `ai:audit` : SUPER_ADMIN, TENANT_ADMIN, DIRECTOR (403 sinon) | 10/min **par compte** ; données ≤ 50 Ko (sinon 422) |

Frontend : `ai:audit` ajouté aux mêmes trois rôles dans `src/lib/permissions.ts`
(aucun écran ne l'utilise encore : `AIAuditButton` n'est monté nulle part).
Tests : `backend/tests/test_ai_routes_quota_rbac.py`.

## Sessions et historique des connexions (2026-11-02)

| Endpoint | Contrôle | Périmètre |
|---|---|---|
| `GET /auth/sessions/` | authentifié (`get_current_user`) | ses propres sessions uniquement |
| `DELETE /auth/sessions/{sid}/` | authentifié | une session d'un autre compte ou inconnue → 404 |
| `GET /users/{user_id}/sessions/` | `users:write` + `resolve_current_tenant_id` | compte d'un autre établissement → 404 |
| `DELETE /users/{user_id}/sessions/{sid}/` | `users:write` + tenant | idem ; journalisé `SESSION_REVOKED` (acteur = administrateur) |
| `GET /audit/?resource_type=AUTH` | `audit:read` (inchangé) | établissement courant |

Aucune permission nouvelle : `users:write` est déjà celle qui permet de
désactiver un compte (`PATCH /users/{id}/toggle-status/`), opération plus
forte que la révocation d'une session. Le frontend n'affiche l'historique
que si l'API l'autorise (403 → message explicite, pas de liste vide). Tests :
`backend/tests/test_server_sessions.py` (403 rôle, 404 cross-tenant, 404 sur
la session d'un autre compte).

## Réinscription par un parent connecté (2026-11-03)

| Route | Permission | Rôles | Contrôles |
|---|---|---|---|
| `GET /admissions/reenrollments/mine/` | `admissions:reenroll` | PARENT | ne renvoie que les demandes des enfants liés au parent (`parent_students`) |
| `POST /admissions/reenrollments/` | `admissions:reenroll` | PARENT | enfant lié au parent (sinon 403) ; année et niveau du même établissement (sinon 404) ; une seule demande en cours par enfant et par année (409) ; coordonnées du parent lues sur son compte, jamais dans la requête ; audit `ADMISSION_SUBMITTED` |

- Sources synchronisées : `ROLE_PERMISSIONS["PARENT"]` (`backend/app/core/security.py`),
  `PARENT` (`src/lib/permissions.ts`), ce document.
- La page `/parent/pre-registration` lit les années et niveaux par
  `GET /academic-years/` et `GET /levels/` (`settings:read`, déjà détenu par PARENT).
- Écart préexistant **non corrigé ici** : le frontend déclare
  `admissions:manage` / `admissions:convert` là où le backend n'a que
  `admissions:write` (règle d'or n° 3) — voir `docs/audit/BUGS_AND_GAPS.md` (RBAC-01).

## Changement de classe atomique (A5, 2026-11-10)

`POST /enrollments/{enrollment_id}/transfer/` (corps `{class_id}`) :
`enrollments:write` (aucune nouvelle permission — mêmes rôles que le retrait
et l'inscription : TENANT_ADMIN, DIRECTOR, SECRETARY, STAFF, et SUPER_ADMIN par `*`) +
`resolve_current_tenant_id`. Inscription ou classe d'un autre établissement :
404 (indiscernable d'un identifiant inexistant) ; classe d'une autre année,
même classe ou inscription déjà inactive : 409. TEACHER / PARENT / STUDENT :
403. L'ancienne inscription passe à `TRANSFERRED` (historique conservé),
tracé `TRANSFER_ENROLLMENT` dans le journal d'audit. Frontend : action
« Changer de classe » de `EnrollmentManager` (même garde d'affichage que la
page Inscriptions). Tests : `backend/tests/test_enrollment_transfer.py`.

## Rattachement du parent à la conversion d'une candidature (A3, 2026-11-10)

`POST /admissions/{id}/convert/` reste sous `admissions:write` (TENANT_ADMIN,
DIRECTOR, SECRETARY, STAFF). Le rattachement du parent qu'il fait désormais
(compte PARENT de l'établissement trouvé par e-mail, ou identité parent en
attente créée puis liée via `parent_students`) exige **en plus**
`settings:write` — la même permission que `POST /parents/` et
`POST /student-parents/` : la conversion n'ouvre pas au secrétariat la
création de comptes. Sans elle, l'élève est créé et la réponse renvoie
`parent_link: {status: "skipped", reason: "not_permitted"}`. Un e-mail
appartenant à un compte d'un autre établissement (ou à un compte non parent)
n'est jamais rattaché, et la réponse ne nomme pas l'établissement. Aucune
nouvelle permission. Tests : `backend/tests/test_admission_parent_link.py`.

## E-learning : modules, leçons, progression (2026-11-12)

Aucune nouvelle permission ; règles d'accès dans `backend/app/api/v1/endpoints/academic/elearning.py`.

| Action | Route | Qui |
|---|---|---|
| Lire le programme d'un cours (brouillons compris) | `GET /analytics/elearning/courses/{id}/content/` | `homework:read` (personnel) |
| Créer / modifier / supprimer un module ou une leçon | `POST …/courses/{id}/modules/`, `PUT/DELETE …/modules/{id}/`, `POST …/modules/{id}/lessons/`, `PUT/DELETE …/lessons/{id}/` | `homework:write` ; un **TEACHER** non privilégié seulement sur les cours dont il est l'auteur (`teacher_id`) |
| Modifier / supprimer un cours | `PUT/DELETE /analytics/elearning/courses/{id}/` | `homework:write` ; même règle d'auteur (avant : tout enseignant sur tout cours) |
| Voir ses cours, lire les leçons publiées, terminer une leçon | `GET /me/elearning/courses/`, `GET /me/elearning/courses/{id}/`, `POST /me/elearning/lessons/{id}/complete/` | `homework:read` **et** une fiche élève reliée au compte (`students.user_id`) ; sinon 403 (parents, personnel) |

Visibilité côté élève : cours de son établissement, publiés (`is_published` ou
`status = published`), sans niveau ou du niveau de la classe de son inscription
active ; seules les leçons publiées. Tables sous RLS (FORCE) :
`elearning_modules` (colonne `tenant_id` ajoutée), `elearning_lessons`,
`elearning_lesson_progress`. Contenu affiché en texte brut ; lien `https://`
uniquement.
Statistiques (`GET /analytics/elearning/enrollments/`, `enrolled_count`) :
déduites de `elearning_lesson_progress` ; `elearning_enrollments` est aussi
sous RLS (FORCE) depuis la migration `20261112_0002`.

## Espace élève et destinataires de messagerie (audit de recette, 2026-11-12)

| Action | Route | Qui |
|---|---|---|
| Lire sa fiche et ses inscriptions | `GET /students/me/` | compte relié à une fiche élève (`students.user_id`) ; 403 sinon |
| Demander sa réinscription / voir sa demande | `POST /students/me/reenroll/`, `GET /students/me/reenrollment/` | idem ; année et niveau de l'établissement (400 sinon), une demande en cours par année (409) ; audit `STUDENT_REENROLL_REQUEST` |
| Choisir un destinataire (formulaire de l'administration) | `GET /communication/messaging/recipients/` | `communications:write` : personnel et parents, sans e-mail ; avec `users:read` : tous les comptes, e-mails compris |
| E-mail externe (adresses des comptes) | onglet « E-mail externe », `GET /communication/messaging/users/` | `users:read` (inchangé ; onglet masqué sinon) |

## Gardes du menu admin alignées sur l'API (2026-11-12)

Le parcours 09 signale désormais tout 403 sur une page du menu d'un rôle.
Deux entrées étaient affichées au comptable avec `students:read` alors que
leurs appels exigent davantage :

| Entrée | Garde (avant → après) | Appels de la page |
|---|---|---|
| Carrières & Stages (`/admin/careers`) | `students:read` → `users:read` | `GET /alumni/admin/job-applications/`, `/alumni/admin/event-registrations/` (`users:read`) |
| Listes de classe (`/admin/class-lists`) | `students:read` → `enrollments:read` | `GET /enrollments/`, `/departments/` |

Aucune permission backend ne change pour ces deux entrées : seul le menu
du comptable les masque (test : `src/routes/admin-navigation-contract.test.ts`).

## Personnel par cycle pédagogique — enregistrement (lot B1, 2026-11-16)

Aucune nouvelle permission. Les restrictions sont enregistrées ici ; leur
application (refus par défaut, puis filtrage par lots) est décrite dans la
section « Périmètre par cycle — application (lot B2a) » ci-dessous
(`cycle_policy_available=false` tant que le filtrage des écrans de données
n'est pas livré, lots B2b à B2e).

| Action | Route | Qui |
|---|---|---|
| Lister le personnel et ses cycles | `GET /education/staff-cycles/` | `settings:read` **et** TENANT_ADMIN / SUPER_ADMIN (403 sinon : la liste expose noms et e-mails du personnel) |
| Remplacer les cycles d'un compte | `PUT /education/staff-cycles/{user_id}/` (corps `{expected_cycle_ids, cycle_ids}`) | `settings:write` **et** TENANT_ADMIN / SUPER_ADMIN |

Règles (modèle opt-in validé le 2026-11-16) : aucun cycle attribué = aucune
restriction ; seuls DIRECTOR, DEPARTMENT_HEAD, SECRETARY, STAFF et ACCOUNTANT
peuvent être restreints (422 pour TEACHER seul, TENANT_ADMIN, SUPER_ADMIN,
PARENT, STUDENT — la liste vide reste acceptée pour retirer une affectation
périmée). Compte d'un autre établissement : 404 ; cycle d'un autre
établissement ou inconnu : 422 (et refus par la clé étrangère composite
`(tenant_id, cycle_id)` en base) ; cycle archivé ajouté : 409 ; ensemble
attendu périmé : 409, sans effet. Audit `ASSIGN_STAFF_CYCLES` dans la même
transaction ; changement effectif → `token_version` du compte incrémenté
(reconnexion, caches hors ligne purgés). Table `staff_cycle_assignments`
sous RLS (ENABLE + FORCE). Calcul du périmètre : `backend/app/core/cycle_scope.py`.
Tests : `backend/tests/test_staff_cycle_assignments.py`,
`src/components/settings/__tests__/EducationStaffCycleSettings.test.tsx`.

## Périmètre par cycle — application (lot B2a, 2026-11-16)

Aucune nouvelle permission : `ROLE_PERMISSIONS` est inchangé. Le périmètre par
cycle s'ajoute à la permission, il ne l'élargit jamais.

Règle (garde centrale dans `get_current_user`, après le contrôle des modules) :
un compte portant au moins une affectation de cycle (`staff_cycle_assignments`,
lue en base à chaque requête, sous RLS) est **restreint**, sauf SUPER_ADMIN et
TENANT_ADMIN (jamais restreints, même avec une affectation résiduelle). Un
compte uniquement élève / parent / ancien n'entraîne aucune requête. Une
affectation résiduelle sur un compte devenu non restreignable (ex. TEACHER seul)
le garde restreint. Le dictionnaire utilisateur porte `_cycle_ids` (liste triée,
ou `None` si non restreint).

Pour un compte restreint, chaque route a une politique dans
`backend/app/core/cycle_routes.py`, clé `(méthode, gabarit complet de route)`.
**Ce registre est la source exacte** de la liste des routes autorisées ; ce
document n'en donne que le résumé :

| Politique | Effet |
|---|---|
| `INDEPENDENT` | passage : la réponse ne dépend d'aucun élève ni classe (auth, `/auth/sessions/`, MFA, profil propre, notifications / appareils propres, consentements propres `/consent/` et `/consent/record/`, `/billing/subscription/`, lecture de la structure (dont `/infrastructure/programs|rooms|all-subject-levels/` et l'alias `/rooms/`, `/rooms/count/`), `tenants/settings*` en lecture, `education/catalog|configuration|cycles` en lecture) |
| `FILTERED` | passage : la route filtre elle-même par `_cycle_ids` (élèves, classes, inscriptions : lot B2b) |
| `DENY` (défaut) | `403` `{"error_code": "CYCLE_SCOPE_DENIED"}` ; route absente du registre, méthode différente (HEAD…) ou non résolue = refus |

La WebSocket temps réel (`/realtime/ws/...`, authentification JWT propre, hors
`get_current_user`) refuse un compte restreint (fermeture `4003`). Un compte
**multi-rôles** restreint (DIRECTOR+TEACHER, SECRETARY+PARENT) perd aussi ses
portails enseignant / parent (routes refusées) jusqu'aux lots B2b à B2e.
`GET /tenants/{tenant_id}/` est refusé (réservé au portail super-admin).

Les entrées `INDEPENDENT` / `FILTERED` sont exactes (jamais par préfixe) ;
écritures de structure, RH, communication, utilisateurs (hors `/users/me/`),
RGPD, inventaire, bibliothèque, enquêtes, clubs, alumni, e-learning, audit et IA
sont refusés. Élèves, notes, présences, finances et agrégats le restent jusqu'aux
lots B2b à B2e, qui passeront les routes en `FILTERED` avec les briques de
`cycle_scope.py` (`student_scope_clause`, `class_scope_clause`,
`require_student_in_scope` / `require_class_in_scope` : élève ou classe hors
cycle = **404**, jamais 403). Élève sans niveau ou dont le niveau n'a pas de
cycle : visible des seuls comptes non restreints ; seule une inscription
`ACTIVE` de l'année courante compte (sans année courante : toute inscription
`ACTIVE`). Tests : `backend/tests/test_cycle_scope_gate.py`,
`backend/tests/test_cycle_route_classification.py`.

### Lot B2b (2026-11-16) : élèves, classes, inscriptions, recherche

Aucune permission ajoutée, aucune migration. Routes passées en `FILTERED`
(le handler filtre ; objet hors périmètre = **404**, jamais 403, y compris
l'objet inexistant ou d'un autre établissement ; en écriture, tous les
identifiants reçus sont vérifiés **avant** toute écriture) :

- élèves : `GET /students/` (liste, `total` et pagination exacts : le
  périmètre est une condition SQL du CRUD), `GET /students/{id}/`,
  `GET /students/{id}/enrollment/` (une inscription passée dans une classe
  d'un autre cycle est masquée), `PATCH|PUT|DELETE /students/{id}/` ;
- classes : `GET /classrooms/` et `GET /infrastructure/classrooms/` (classes
  du périmètre), `.../classrooms/{id}/subjects/` et `/departments/` (classe du
  périmètre), `GET /infrastructure/classroom-departments/` ;
- inscriptions : `GET /enrollments/`, `/enrollments/counts/`,
  `GET /infrastructure/enrollments/` et `/counts/` (seules les classes du
  périmètre, compteurs compris ; **règle** : la classe de l'inscription ET
  l'élève sont dans le périmètre, voir ci-dessous) ; `POST /enrollments/` et
  `POST /infrastructure/enrollments/` (classe cible **et** élève dans le
  périmètre) ; `POST /enrollments/{id}/transfer/` (inscription d'origine et
  classe cible) ; `DELETE /enrollments/{id}/` ;
- liens et matières d'élève : `GET|POST|DELETE /student-parents/`,
  `GET|POST /student-subjects/`, `DELETE /student-subjects/{subject_id}/`
  (l'élève visé, directement ou par le lien, doit être dans le périmètre) ;
- `GET /search/` : les élèves sont limités au périmètre, le type `payments` est
  **retiré** pour un compte restreint (même comptable) jusqu'au lot B2d ;
  `teachers` (annuaire du personnel), `subjects` et `levels` (structure) ne
  contiennent aucune donnée d'élève et restent.

**Élève sans inscription active** (ou dont la classe n'a pas de niveau / de
cycle) : il n'appartient à aucun cycle, donc invisible d'un compte restreint ;
**son inscription reste réservée aux comptes non restreints** (404 pour un
compte restreint, décision validée). Pour inscrire un nouvel élève, passer
par un compte non restreint.

`INDEPENDENT` : `GET /search/types/`, `GET /infrastructure/programs/`,
`/rooms/`, `/rooms/count/`, `/all-subject-levels/` (structure, sans donnée
d'élève ni effectif) ; `GET /students/me/`, `/students/me/reenrollment/`,
`POST /students/me/reenroll/` et `GET /students/messaging-recipients/`
(filtrés sur l'`user_id` du compte : un compte du personnel sans fiche élève
n'obtient rien, avec une fiche élève liée il n'obtient que la sienne).

Restent `DENY` : `POST /students/` (création, décision Q3),
`GET /students/dashboard/` (agrégats, lot B2e), écritures de classe
(`POST /classrooms/`, `POST|PUT|DELETE /infrastructure/classrooms/...`,
affectation de matières), écritures `programs` / `rooms` (Q4).

Comptes non restreints, TENANT_ADMIN, TEACHER (règle `teacher_scope` inchangée)
et PARENT (`parent_scope` inchangé) : comportement identique à avant. Tests :
`backend/tests/test_cycle_scope_students.py`.

### Lot B2c-1 (2026-11-17) : évaluations, notes, présences, devoirs, relevés

Aucune permission ajoutée (`ROLE_PERMISSIONS` inchangé), aucune migration.
Deux règles, appliquées par le handler (objet hors périmètre ou inexistant ou
d'un autre établissement = **404** identique, jamais 403) :

- **donnée d'un élève** (note, présence, rendu de devoir, relevé, moyenne,
  historique de notes) : visible et modifiable seulement si l'**élève** est dans
  le périmètre (même règle que B2b : inscription ACTIVE de l'année courante dans
  un cycle du compte). **L'historique suit l'élève** : un élève du périmètre
  montre toutes ses notes, présences et rendus, y compris passés dans une classe
  d'un autre cycle ;
- **donnée d'une classe** (évaluation, devoir, séance) : visible et modifiable
  seulement si la **classe** est dans le périmètre. Une évaluation, un devoir
  ou une présence **sans classe** n'appartient à aucun cycle : réservé aux
  comptes non restreints.

**Écriture** : l'élève ET l'évaluation / la classe sont vérifiés **avant** toute
écriture. Une note ou une présence qui existe déjà dans une classe d'un autre
cycle (élève du périmètre passé d'un cycle à l'autre) reste lisible mais n'est
pas modifiable par ce compte. Un déplacement (changer l'élève, l'évaluation ou
la classe d'une donnée) exige que la source ET la destination soient dans le
périmètre. **Lots** (`POST /grades/bulk`, `POST /attendance/bulk/`) : chaque
élément est vérifié ; **un seul élément hors périmètre refuse tout le lot
(404), aucune écriture partielle.**

Routes `FILTERED` (canoniques et alias) :

| Famille | Routes | Règle |
|---|---|---|
| Évaluations | `GET\|POST /assessments/`, `GET\|PUT\|DELETE /assessments/{id}/` | classe |
| Notes | `GET\|POST /grades/`, `GET\|PUT\|DELETE /grades/{id}/`, `POST /grades/bulk`, `GET /grades/student/{id}/average/` | élève (+ évaluation en écriture) |
| Historique de notes | `GET /grades/history/`, `GET /grade-history/` | élève (via la note) |
| Présences | `GET\|POST /attendance/`, `POST /attendance/bulk/`, `GET /attendance/stats/`, `PATCH\|DELETE /attendance/{id}/` | élève (+ classe en écriture) ; les compteurs ne couvrent que les élèves du périmètre |
| Devoirs | `GET\|POST /homework/`, `GET\|PUT\|DELETE /homework/{id}/` | classe |
| Rendus | `GET /homework/submissions/{student_id}/`, `POST /homework/{id}/submit/`, `PUT /homework/{id}/submissions/{sid}/`, `POST /homework/submissions/{sid}/grade/`, `GET /homework-submissions/`, `PUT /homework-submissions/{sid}` | élève ; en écriture devoir ET élève |
| Relevés | `GET /transcripts/{student_id}/` | élève (toutes classes) |
| Sessions d'examen | `GET /exam-sessions/` | structure (semestre) : lecture ; le nombre d'évaluations ne compte que les classes du compte |
| Séances, pointages | `GET /class-sessions/`, `/class-sessions/active/`, `GET /student-check-ins/` | classe / élève |

`INDEPENDENT` : `PUT /presence/` (présence en ligne : le compte ne peut écrire
que la sienne, un autre utilisateur exige TENANT_ADMIN/SUPER_ADMIN, jamais
restreints). **Restent `DENY`** : `POST /exam-sessions/` et
`PATCH /exam-sessions/{id}/` (écritures de structure, décision Q4) ; **toute la
vie scolaire** (`/school-life/...` : bulletins, certificats, incidents,
doublons `/school-life/grades|assessments|attendance/`) jusqu'au lot B2c-2 ;
finances (B2d) ; agrégats d'établissement et tableaux de bord (B2e).

Limites connues : un compte restreint ne peut pas saisir une donnée sans classe
(évaluation, devoir, présence) ; `GET /attendance/` garde son `total` historique
(nombre de lignes renvoyées). Depuis le 21 novembre 2026, les deux alias
de séances lisent `check_in_sessions`. Ils exigent `school_life:read` et
filtrent les classes du cycle avant de retourner une liste. L’alias
`/student-check-ins/` utilise le modèle de pointage. Un agent habilité voit son périmètre,
un enseignant ses inscrits actifs ou les pointages de ses propres séances, une famille
les dossiers liés à son compte. Les filtres de classe et de cycle restent cumulatifs.
Comptes non restreints, TENANT_ADMIN, TEACHER
(`teacher_scope`) et PARENT (`parent_scope`) : comportement identique à avant.
**Limites d'écran** (mises à jour par B2c-2 : la fiche élève, `LiveAttendance`,
`Badges`, `QrScanPage` et `ReportCards` s'appuient désormais sur des routes
`FILTERED`, voir ci-dessous ; **non vérifié écran par écran**). Un identifiant
mal formé ou un `null` explicite visant une destination (élève, évaluation,
classe) est refusé en 404 sans écriture ; un objet inexistant et un objet hors
périmètre renvoient exactement le même message 404.
Tests : `backend/tests/test_cycle_scope_schooling.py`.

### Lot B2c-2 (2026-11-17) : vie scolaire, bulletins, incidents, alertes, badges, rendez-vous

Aucune permission ajoutée (`ROLE_PERMISSIONS` inchangé), aucune migration. Mêmes
règles que B2c-1 : donnée d'élève = l'élève est dans le périmètre (l'historique
suit l'élève) ; donnée de classe = la classe l'est ; écriture = **chaque**
identifiant reçu ou résolu (élève, classe, évaluation, séance, incident →
élève) vérifié **avant** toute écriture ; `PUT` = état actuel ET final ; lots
tout ou rien ; objet inexistant, hors périmètre ou d'un autre établissement =
**404 identique**. 65 routes, jusque-là refusées (`403 CYCLE_SCOPE_DENIED`) :
**51 `FILTERED`, 5 `INDEPENDENT`, 9 `DENY`**.

| Famille | Routes | Règle |
|---|---|---|
| Jumelles B2c-1 | `GET\|POST /school-life/{assessments,grades,attendance}/`, `PUT\|DELETE .../{id}/` | mêmes contrôles que les routes canoniques (classe / élève + évaluation / élève + classe) |
| Pointages | `GET\|POST /school-life/check-ins/`, `GET .../check-ins/assignments/` | élève ; en écriture élève ET séance (donc sa classe) |
| Séances de pointage | `GET\|POST .../check-ins/sessions/`, `POST .../sessions/start/`, `PATCH .../sessions/{id}/end/` | classe de la séance (une séance sans classe n'appartient à aucun cycle) |
| Cartes, badges | `GET /school-life/student-cards/`, `POST .../issue/`, `DELETE .../{student_id}/`, `GET /school-life/badges/`, `GET .../students-without-badges/`, `GET\|POST /student-badges/`, `DELETE /student-badges/{id}/`, `GET .../check-ins/badges/` | élève ; une carte hors périmètre se comporte comme un code inconnu (réponse `null`, comme avant pour un code inconnu) |
| Bulletins, attestations | `POST .../generate-report-card/v2/`, `.../pdf/`, `.../generate-certificate/pdf/`, `.../generate-report-cards/batch/`, `GET .../report-cards/class-summary/` | bulletin : élève ET classe ; attestation : élève ; lot et synthèse : classe. Vérifiés **avant** la mise en file ARQ (le worker n'a pas d'utilisateur) : hors périmètre = 404 et **aucune tâche créée** |
| Tâches | `GET /school-life/jobs/{job_id}/` | un compte restreint ne lit que les tâches qu'il a lancées (`payload.user_id`, posé côté serveur à la création) dont la classe est toujours dans son périmètre ; une tâche sans créateur enregistré lui est masquée |
| Alertes précoces | `GET\|POST .../early-warnings/`, `GET .../paginated/`, `GET .../summary/`, `PUT .../{id}/` | élève ; liste et pagination filtrées avant comptage ; `summary` n'agrège que les alertes des élèves du périmètre (comme les compteurs de présence). Reste réservé à la direction (`_management_only`) |
| Incidents | `GET\|POST /incidents/`, `PUT .../{id}/`, `.../assign/`, `.../resolve/` | voir ci-dessous |
| Rendez-vous | `GET .../appointment-slots/appointments/`, `PATCH .../appointments/{id}/`, `DELETE .../appointment-slots/{id}/` | un rendez-vous rattaché à un élève hors périmètre est masqué (404) ; un rendez-vous sans élève reste lisible |
| Inscriptions aux événements | `GET\|POST /school-life/event-registrations/` | élève ; une inscription sans élève (ancien élève) n'appartient à aucun cycle |

**Incidents multi-élèves (choix).** Un incident est visible, modifiable, assignable
ou résolvable **seulement si TOUS ses élèves sont dans le périmètre** (et s'il en
a au moins un ; création : au moins un élève, tous dans le périmètre). Le titre,
la description et les notes sont communs à toutes les parties : montrer un
incident dont un élève est hors périmètre divulguerait son contenu, et ne masquer
que les élèves ne protégerait pas le texte libre. Le lien historique
`incidents.student_id` reste lu pour les données existantes. Depuis la migration
`20261122_0001`, `incident_parties` porte tous les élèves d'un nouvel incident
avec sa propre policy RLS. Le filtre combine les deux représentations et applique
la règle « tous les participants » avant pagination.

**Tâches (choix).** `jobs.payload.user_id` enregistre le créateur : les tâches
sont donc filtrées par créateur (et par classe encore dans le périmètre). Les
tâches créées avant ce lot sans `user_id` ne sont lisibles que des comptes non
restreints.

`INDEPENDENT` : `GET /school-life/events/` et `events/export.ics`,
`GET /school-life/bookable-resources/`, `GET /school-life/bookings/` (aucune
donnée d'élève ni de classe : vérifié dans le code et par test ; les réservations
exposent le nom et l'e-mail de la personne qui a réservé, donnée du personnel) ;
`GET /school-life/appointment-slots/` (créneaux : aucune donnée d'élève ni de
classe).

**Créneaux de rendez-vous : un compte restreint ne gère que les siens.**
`POST /school-life/appointment-slots/`, `POST .../bulk/` et
`DELETE .../{slot_id}/` sont `FILTERED` : pour un compte restreint,
`teacher_id` doit être le compte lui-même (par défaut c'est le cas) ; pour un
autre enseignant, **404** identique à un créneau inexistant, sans écriture (lot :
un seul créneau d'un autre enseignant refuse tout, avant la première insertion).
Comptes non restreints : inchangé. Limite connue (oracle minimal) : le
`booked_count` d'un créneau visible compte aussi les rendez-vous d'élèves hors
périmètre (un nombre, aucune identité) ; la suppression d'un créneau qui porte un
tel rendez-vous répond 404 comme un créneau inexistant.

**Restent `DENY`** : écritures des événements, ressources réservables et
réservations (données d'établissement, décision Q4) ;
`GET /school-life/gamification/stats/` (agrégat d'établissement, lot B2e).
Finances (B2d) et tableaux de bord (B2e) inchangés.

Limites : un compte restreint ne peut pas créer une évaluation via
`POST /school-life/assessments/` (le schéma ne porte pas de classe : l'évaluation
n'appartiendrait à aucun cycle ; utiliser `POST /assessments/`) ; il ne crée pas de
séance de pointage sans classe ; un incident sans élève lié, une alerte ou un
rendez-vous d'élève hors périmètre lui sont invisibles ; un compte restreint ne
peut pas enregistrer un ancien élève à un événement. Le lot de bulletins d'une
classe suit la règle « classe dans le périmètre » (le roster est celui de
l'année de la classe). Défauts préexistants relevés, **non corrigés** : voir
`docs/STATUT_ACTUEL.md` (2026-11-17, B2c-2). Comptes non restreints,
TENANT_ADMIN, TEACHER (`teacher_scope`) et PARENT (`parent_scope`) seuls :
comportement identique à avant. **Un compte restreint qui cumule PARENT (ou
TEACHER)** est soumis au périmètre de cycle, sans union avec ses droits de parent :
ses propres enfants hors cycle répondent 404 (bulletin, pointage en écriture) ou
sont absents des listes (pointages, `/school-life/grades/`).

**Limites d'écran (compte restreint)** : appels encore `DENY` côté écrans :
`StudentDetail` (`GET /payments/invoices/`, `GET /parents/students/{id}/parents/`,
`DELETE /parents/link/{id}/`) ; `Gamification.tsx`
(`/school-life/gamification/stats/`) ; `SchoolCalendar` et `admin.ts` (création,
modification, suppression d'événement) ; `Bookings.tsx` (réservations, y compris
réserver une salle). `Incidents.tsx` permet désormais de sélectionner plusieurs
élèves ; un incident sans élève reste volontairement invisible à un compte
restreint. Inscriptions aux événements : compteurs partiels
(seules les inscriptions d'élèves du périmètre).

**Défaut métier restant à confirmer** : `POST /school-life/check-ins/` reste
ouvert à un élève ou un parent pour lui-même ou son enfant. Les accès
`/student-badges/`, `GET /school-life/assessments/`, `gamification/stats` et le
périmètre enseignant des pointages ont été traités dans des lots séparés ; le
filtre de cycle reste inchangé. Tests :
`backend/tests/test_cycle_scope_school_life.py`.

### Borne de classe et diffusion du pointage (2026-11-21)

Le jeton révoquable de la borne reste limité à son établissement et à la salle
configurée. Lors d’un scan, le serveur ne rattache le mouvement qu’à une séance
`ACTIVE` du jour correspondant au créneau de cette salle : même établissement,
même classe, même matière et même enseignant lorsque le créneau en porte un.
La lecture enseignant conserve ensuite la règle existante « élèves de ses classes
ou ses propres séances » ; la lecture secrétariat conserve permission, tenant et
périmètre de cycles. Le frontend n’envoie aucun identifiant de séance de confiance
depuis la borne : le rattachement est calculé côté serveur. Preuves :
`backend/tests/test_kiosk.py` et `src/queries/admin.check-ins.test.ts`.

La reprise hors ligne ne stocke pas le jeton de la borne dans IndexedDB : il
reste dans le stockage local déjà utilisé et n’est ajouté qu’au moment de
l’envoi. Chaque entrée en attente est cloisonnée par le slug de l’établissement ;
la synchronisation n’envoie jamais la file d’un autre slug. Côté serveur, le
rejeu est cloisonné par le tenant résolu depuis le jeton **et** l’identifiant de
l’appareil. La clé du client ne choisit donc ni l’établissement, ni la salle, ni
la séance. Preuves : `src/pages/public/kioskQueue.test.ts` et les cas de rejeu /
appareils distincts de `backend/tests/test_kiosk.py`.

### Écran Badges : onglets et permissions d'affichage (P15-L8, 2026-12-26)

Aucune permission nouvelle. Le serveur décide ; l'interface ne fait que masquer.

| Onglet (`/admin/badges?tab=…`) | Affiché si (interface) | Exigé par le serveur |
|---|---|---|
| Vérifier (`verify`), Cartes émises (`cards`), Visiteurs (`visitors`) | `students:update` | `students:write` |
| Personnel (`staff`) | `hr_directory:read` | `hr_directory:read` / `hr_directory:write` |
| Paramètres (lien vers les réglages de présence) | `settings:manage` | `settings:write` |

`POST /id-badges/verify/` renvoie aussi la photo de l'élève, pour le contrôle visuel.

### Pointages : retard, double scan, correction (P15-L6, 2026-12-26)

Aucune permission nouvelle.

| Route | Permission | Effet |
|---|---|---|
| `PATCH /school-life/check-ins/{check_in_id}/` | `students:write` | corrige le sens ou l'heure (24 h au plus, jamais dans le futur) |
| `POST /school-life/check-ins/{check_in_id}/cancel/` | `students:write` | retire un pointage enregistré par erreur |

Motif obligatoire ; valeurs d'origine au journal (`CHECK_IN_CORRECTED`, `CHECK_IN_CANCELLED`). Périmètre
par cycle appliqué (FILTERED). Un enseignant ne peut pas corriger un pointage.

Réglages lus par la borne dans `tenant.settings` : `lateThresholdMinutes` (15), `scanDebounceSeconds`
(30, 0 = désactivé), `kioskShowPhoto` (vrai), `notifyParentsOnScan` (faux ; notification dans l'application
seulement, jamais de SMS ni d'e-mail). Un scan hors connexion transmet sa durée d'attente
(`delay_seconds`, 24 h au plus) : le retard est calculé sur l'heure réelle du passage.

Absence automatique (P16) : `autoAbsenceFromBadge` (faux). Traitement du worker toutes les 15 min, sans
permission nouvelle : 30 min après un cours dont la salle a une borne, les inscrits porteurs d'une carte
valable et sans badge sont marqués `ABSENT` (journal `AUTO_ABSENCE`, auteur « Traitement automatique »).
Rien n'est inscrit si aucun élève de la classe n'a badgé, un jour férié du calendrier, ou si une présence
existe déjà. Un appel saisi ensuite, ou un badge arrivé en différé, remplace l'absence automatique.

### Badges du personnel et des visiteurs, vérification (P15-L5, 2026-12-26)

Aucune permission nouvelle. Module « attendance ». Un compte restreint à des cycles est refusé (famille DENY).

| Route | Permission |
|---|---|
| `GET /id-badges/staff/` | `hr_directory:read` |
| `POST /id-badges/staff/issue/`, `POST /id-badges/staff/{employee_id}/end/` | `hr_directory:write` |
| `GET` / `POST /id-badges/visitors/`, `POST /id-badges/visitors/{badge_id}/end/` | `students:write` |
| `POST /id-badges/verify/` | `students:write` |

Un badge visiteur est valable le jour même seulement. La vérification n'enregistre aucun passage ; un
refus est journalisé (`BADGE_VERIFY_REFUSED`) sans le code lu. Autre établissement : 404.

### Cartes d'élèves : cycle de vie et historique (P15-L3, 2026-12-25)

Aucune permission nouvelle : tout passe par `students:write` (mêmes rôles que l'émission des cartes),
établissement résolu par `resolve_current_tenant_id`, périmètre par cycle appliqué (FILTERED).

| Route | Permission | Effet |
|---|---|---|
| `POST /school-life/student-cards/{student_id}/lost/` | `students:write` | carte close « LOST » avec motif ; nouvelle carte émise par défaut |
| `GET /school-life/student-cards/history/` | `students:write` | historique des cartes (filtre élève, statut), 500 lignes au plus |

Table `id_badges` (RLS ENABLE + FORCE) : une ligne par carte émise, une seule ACTIVE par élève.
Un code déjà émis ne peut plus être réattribué (409). La borne refuse une carte expirée (410,
journalisé `KIOSK_SCAN_REFUSED` / `expired_card`). Élève d'un autre établissement : 404.

### Bornes : carte seule et gestion par permission (P15-L1, 2026-12-25)

- **Identifiant accepté.** `POST /kiosk/scan/` n'accepte plus que `students.card_uid`, révocable et réémis en cas de perte. L'UUID de l'élève et le matricule, permanents et pour le second devinable, sont refusés (404). Révoquer ou réémettre une carte ferme donc vraiment la borne à l'ancienne carte. La recherche par matricule reste possible pour le personnel connecté, dans les écrans de vie scolaire.
- **Badge numérique.** Le badge de l'élève et du parent (`StudentDigitalBadge`) encode `card_uid`. Si aucune carte n'a été émise, il n'affiche aucun QR.
- **Gestion des bornes.** `POST/GET/DELETE /kiosk/devices/` passe par `require_permission("settings:write")`, accordée à TENANT_ADMIN et DIRECTOR, et à SUPER_ADMIN par `*`. Les droits sont identiques à l'ancienne liste de rôles codée en dur, mais ils suivent désormais la matrice.
- **Journal des refus.** Un scan refusé est journalisé : `KIOSK_SCAN_REFUSED`, acteur `kiosk:<id de l'appareil>`. Le code présenté n'est pas conservé.
- **Limite de débit.** `/kiosk/scan/` reste couvert par la limite globale de 100 requêtes par minute (SlowAPIMiddleware).
- **Preuves.** `backend/tests/test_kiosk.py` (`test_scan_by_student_uuid_is_refused`, `test_scan_by_registration_number_is_refused`, `test_revoked_card_is_refused_even_though_the_student_still_exists`, `test_refused_scan_is_audited_without_storing_the_payload`, `TestDeviceManagementAccessControl`) et `src/components/student/__tests__/StudentDigitalBadge.test.tsx`.

### Lot B2d (2026-11-18, repris sur `1aeb97f` le 2026-11-23) : finances

Aucune permission ajoutée (`ROLE_PERMISSIONS` inchangé), aucune migration. Règle
unique : **une donnée financière est visible ssi son élève est dans le périmètre**
du compte (inscription ACTIVE de l'année courante dans une classe d'un de ses
cycles). Tout identifiant reçu ou résolu (facture → élève, paiement → élève, et
facture pour l'annuler, échéancier → facture → élève) est vérifié **avant** toute
écriture, tout envoi et toute mise en file ; objet inexistant, d'un autre
établissement ou hors périmètre = **404 identique** ; totaux, export et
indicateurs sont calculés **après** filtrage. 45 routes, jusque-là refusées
(`403 CYCLE_SCOPE_DENIED`) : **27 `FILTERED`, 3 `INDEPENDENT`, 12 `DENY`**, plus
3 routes publiques hors registre (voir plus bas).

| Famille | Routes | Règle |
|---|---|---|
| Factures | `GET\|POST /payments/invoices/` et `/invoices/` ; `PUT\|DELETE .../{invoice_id}/` (les deux URL) | liste filtrée avant `LIMIT` et comptage ; création : élève dans le périmètre ; `PUT` : élève **actuel ET final** (une facture ne sort pas du périmètre ; `student_id` nul = 422 du schéma, sans effet) ; `DELETE` : la condition de périmètre est **dans la requête `FOR UPDATE`** de #554 (aucune fenêtre entre contrôle et verrou), l'alias délègue à la même fonction ; une facture hors périmètre répond 404 même si elle porte des paiements (jamais le 400 « paiements enregistrés ») |
| Paiements (lecture) | `GET /payments/payments/`, `GET /payments/{payment_id}/receipt/`, `GET /payments/export/`, `GET /payments/overview/` | élève du paiement ; `export` : aucune ligne hors périmètre ; `overview` : factures et paiements comptés sur le seul périmètre |
| Paiements (écriture) | `POST /payments/register/`, `POST /payments/{payment_id}/reverse/`, `POST /payments/intent/` | `register` : facture vérifiée avant l'encaissement **et** la même condition est reprise dans l'`UPDATE` atomique de la facture (verrou et idempotence de #554 intacts) ; `reverse` : paiement ET facture décrémentée dans le périmètre ; `intent` : vérifié avant tout appel à la passerelle et avant l'écriture du paiement `PENDING` (route du personnel, `payments:write` : le portail parent est `/parents/payments/create/`) |
| Échéanciers | `GET\|POST\|DELETE /payment-schedules/`, `GET\|PUT\|DELETE .../{schedule_id}` | un échéancier n'est rattaché qu'à une **facture** (ni classe ni niveau) : il suit l'élève de sa facture ; `POST` en lot et `DELETE ?invoice_id=` : tout ou rien, avant la première écriture |
| Envois | `POST /payments/send-invoice-email/`, `POST /payments/send-reminders/` | facture vérifiée avant toute trace d'audit, tâche ou notification ; relance avec liste explicite : **une seule facture hors périmètre ou inexistante = 404 pour toute la liste** (rien en file, aucune notification, aucune ligne d'audit) ; relance « tous les impayés » (liste absente ou vide) : **seuls les élèves du périmètre sont relancés**. `GET /payments/reminders/preview/` (`payments:write`) : aperçu calculé sur le même périmètre, sans écriture |
| Compte famille | `GET /payments/families/`, `GET /payments/families/{parent_id}/`, `POST /payments/families/{parent_id}/register/` | `payments:write` (personnel ; un parent reçoit 403). Seuls les enfants du périmètre sont visibles ; **une seule facture hors périmètre ou d'une autre famille = 404, rien n'est encaissé**. Parent : `GET /parents/family-account/`, toujours son propre compte |
| Export comptable | `GET /payments/accounting-export/`, `PUT .../settings/`, `GET\|POST .../batches/`, `POST .../batches/{batch_id}/approve\|cancel/`, `GET .../batches/{batch_id}/file/` | `payments:write` (un parent reçoit 403) ; l'approbateur n'est jamais l'auteur du lot. **Refusé à tout compte limité à un cycle** (défaut `DENY`) : il ne voit qu'une partie de la caisse. Éteint par défaut (`ACCOUNTING_EXPORT_ENABLED`) |
| Indicateurs | `GET /analytics/financial-kpis/`, `revenue-trend/`, `revenue-by-category/`, `debt-aging/` | agrégats des seules factures des élèves du périmètre ; `outstandingByClass` ne ventile que les classes du périmètre ; le périmètre est résolu **hors** du `try` historique qui convertit les erreurs en zéros |

`INDEPENDENT` (lecture seule, aucune donnée d'élève) : `GET /payments/fees/`
(tarifs de l'établissement), `GET /payments/sequence/` (jeton aléatoire),
`GET /billing/plans/` (catalogue d'offres de la plateforme).

**Restent `DENY`** : `POST|PUT|DELETE /payments/fees/` (écritures de structure,
décision Q4) ; `/billing/*` hors `subscription/` et `plans/` (souscription,
annulation, demandes, confirmation, rejet, expiration : actions de TENANT_ADMIN
ou SUPER_ADMIN, jamais restreints) ; `/parents/invoices/pdf/`,
`/parents/payment-schedules/`, `/parents/payments/create/` (portail parent, lot
B2e). `GET /parents/payments/return/` et les webhooks `/parents/payments/webhook/*`
n'utilisent pas `get_current_user` (publics) : hors registre, inchangés.

Briques ajoutées à `app/core/cycle_scope.py` : `student_scope_and`,
`require_invoice(s)_in_scope`, `require_payment_in_scope`,
`require_schedule_in_scope`. Comptes non restreints, administrateurs, ACCOUNTANT
non restreint et PARENT (`parent_scope`) : comportement identique à avant (les
tests existants qui surchargent `get_current_user` portent `"_cycle_ids": None`).

Limites : un compte restreint ne voit ni ne crée de facture pour un élève sans
inscription active dans son périmètre (nouvel inscrit non encore affecté à une
classe) ; un paiement dont l'élève est dans le périmètre mais dont la facture
est celle d'un autre élève (donnée incohérente) est lisible mais non annulable ;
les écrans financiers de `StudentDetail` et du tableau de bord appellent d'autres
routes (`/dashboard-kpis/`, `/parents/...`) restées `DENY` jusqu'au lot B2e.
Défauts préexistants relevés, **non corrigés** : voir `docs/STATUT_ACTUEL.md`
(2026-11-18, B2d). Tests : `backend/tests/test_cycle_scope_finance.py`.

### CHECKINS-SELF-01 tranché (2026-11-23)

`POST /school-life/check-ins/` exige **`school_life:write`** (TENANT_ADMIN, DIRECTOR,
DEPARTMENT_HEAD, TEACHER, STAFF, SECRETARY) : un pointage est saisi par le personnel ou par une
borne (`/kiosk/scan/`, jeton d'appareil). Élève et parent (auparavant autorisés pour eux-mêmes /
leurs enfants) reçoivent 403 : un élève ne peut plus se déclarer présent à distance. Aucun écran
élève ou parent n'appelait cette route. Les règles d'enseignant (ses classes) et de périmètre par
cycle sont inchangées. Le « défaut métier restant à confirmer » ci-dessus est donc clos.
Tests : `backend/tests/test_school_life_checkins_and_event_registrations_idor.py`.

### Correctifs finance préexistants (2026-11-23)

- `POST /payments/send-invoice-email/` : **`payments:write`** (auparavant `payments:read`, donc
  parent et directeur lecture). La route répond **501** : aucun envoi de facture par courriel
  n'existe (elle annonçait un faux succès) ; facture vérifiée (établissement, cycle) avant la
  réponse, aucune trace d'audit. L'action est retirée de `InvoiceActions`.
- `POST /payments/invoices/` et `POST /invoices/` : élève vérifié dans l'établissement pour tout
  compte (404), en plus du périmètre par cycle. Aucun changement de `ROLE_PERMISSIONS`.
  Tests : `backend/tests/test_finance_preexisting_defects.py`.

### Lot B2e-1 (2026-11-23) : indicateurs académiques et tableau de bord

Aucune permission ajoutée (`ROLE_PERMISSIONS` inchangé), aucune migration. Neuf routes `GET`
jusque-là refusées à un compte restreint passent `FILTERED` : `/analytics/academic-kpis/`,
`academic-stats/`, `students-at-risk/`, `operational-kpis/`, `attendance-trend/`,
`grades-distribution/`, `dashboard-kpis/`, `risk-scores/summary/`, `risk-scores/`.

| Donnée agrégée | Règle pour un compte restreint |
|---|---|
| Notes, présences, inscriptions, factures, scores de risque | élèves du périmètre seulement (inscription ACTIVE de l'année en cours, règle Q1) |
| Ventilation par classe, nombre de classes | classes du périmètre seulement |
| Nombre d'enseignants | enseignants affectés à une classe du périmètre (`teacher_assignments`) |
| `risk-scores/?student_ids=` | un élève hors périmètre n'apparaît pas, même demandé explicitement |

Le périmètre est résolu hors des blocs `try` : une erreur de périmètre n'est jamais convertie en
indicateur vide. Comptes non restreints : requêtes inchangées. Restent DENY :
`cash-flow-forecast` (projection fictive, ANALYTICS-MOCK-01 — route retirée le 2026-11-23, lot S1), `ministry-*`, `elearning/*`.
Tests : `backend/tests/test_cycle_scope_analytics.py` (10 rouges sans le filtrage).

### Lot B2e-3 (2026-11-23) : statistiques d'admission

`GET /admissions/stats/` passe `FILTERED` (décision Q-E1) : un compte restreint ne compte que
les candidatures dont le niveau demandé (`admission_applications.level_id`) appartient à un de
ses cycles ; une candidature sans niveau ou d'un niveau sans cycle est exclue. Les autres routes
d'admission restent `DENY`. Aucune permission ni migration. Restent `DENY` faute de périmètre
compatible : le portail de département (`/department-portal/*`, limité au département et non au
cycle) et l'e-learning (`/analytics/elearning/*`, gestion des cours) — voir CYCLE-PORTAL-GAP-01.
Tests : `backend/tests/test_cycle_scope_admission_stats.py`.

### CYCLE-PORTAL-GAP-01 (2026-11-23) : portail de département × cycle

Un chef de département limité à des cycles accède désormais à son portail, réduit à
l'intersection **classes du département ∩ classes de son périmètre** (point unique
`_get_department_classroom_ids`, compte obligatoire en argument). `GET /my-department/` et
`/members/` : INDEPENDENT (aucune donnée d'élève). 15 routes FILTERED : tableau de bord, classes,
élèves, enseignants, présences, emploi du temps, rapports, examens (lecture et écriture), alertes.
Examens sans classe : visibles, mais création et modification réservées aux comptes non
restreints (Q-P1). Alertes : enregistrées, envoyées et visibles seulement si toutes leurs classes
sont dans le périmètre (Q-P2). Pour **tous** les comptes : un `classroom_id` hors du département
répond 404 (DEPT-CLASS-IDOR-01). Aucune permission ni migration.
Tests : `backend/tests/test_cycle_scope_department_portal.py`.

### Lot B3 (2026-11-23) : écrans selon le périmètre par cycle, indicateur activé

`GET /education/my-scope/` (INDEPENDENT, tout compte connecté) : `restricted`, `cycles` du compte
et, pour un compte restreint, l'accès écran par écran de l'administration. L'accès est **déduit
côté serveur** du classement des routes (`app/core/cycle_pages.py` : chaque écran rattaché à ses
routes `GET` ; écran accessible si aucune n'est `DENY`) — le frontend ne tient aucune seconde
liste. Le menu (`isPathEnabled`) combine modules de l'établissement et périmètre ; un écran hors
périmètre ouvert par son URL affiche « Écran hors de votre périmètre » au lieu d'erreurs 403.
Comptes non restreints : `pages = null`, rien n'est masqué. `cycle_policy_available` vaut
désormais `true` (constante unique `CYCLE_POLICY_AVAILABLE`). Restent refusés à un compte
restreint (décision Q-B3-2, ouverture module par module) : messagerie et annonces, RH,
bibliothèque, inventaire, e-learning, clubs, enquêtes, anciens élèves, utilisateurs, enseignants,
admissions (hors statistiques), emploi du temps. Q-B3-1 : un compte restreint qui cumule un rôle
enseignant ou parent garde la perte de ces portails (comportement B2a, affiché dans Paramètres).
Tests : `backend/tests/test_cycle_pages.py` (complétude du menu et du routeur, routes existantes,
accès déduit, `my-scope`), Vitest (`cycle-scope-screens`, `useEducationModules.cycle-scope`),
parcours E2E 23 (secrétariat restreint : menu, aucun 403, écran hors périmètre).

### Messagerie pour les comptes limités à des cycles (2026-11-24, décision Q-B3-2)

Premier module ouvert après B3. INDEPENDENT (données des seules conversations dont le compte est
participant, contrôle déjà présent) : liste des conversations, messages (lecture et envoi),
réactions, saisie en cours, recherche, présence, non-lus, sondage, lecture des annonces.
FILTERED : `GET /messaging/recipients/` et `/messaging/users/` (tout le personnel ; parents d'un
enfant du périmètre ; élèves du périmètre ; jamais les anciens élèves), `POST /conversations/`
(destinataire de cette liste, sinon 404 sans écriture), fils WhatsApp et réponse (élève du fil
dans le périmètre). Restent DENY : publication et suppression d'annonces, courriels groupés
(tout l'établissement), forums (e-learning), destinataires « enseignant ». Aucune permission ni
migration. Tests : `backend/tests/test_cycle_scope_messaging.py` (3 rouges sans le filtre).

### TEACHER-RECIPIENTS-STATUS-01 (2026-11-24)

`GET /communication/messaging/teacher-recipients/` exige **`users:read`** (auparavant tout compte
connecté) : détenue par tout le personnel, enseignants et chefs de département compris, et par
aucune famille (décision Q-T1). `communications:write` n'a pas été retenue : ni TEACHER ni
DEPARTMENT_HEAD ne la détiennent. Aucun écran élève ou parent n'appelait la route ; aucun
changement de `ROLE_PERMISSIONS`. Tests : `backend/tests/test_teacher_recipients.py`.

### Emploi du temps et enseignants pour les comptes limités à des cycles (2026-11-24, Q-B3-2)

FILTERED : `GET|POST /schedule/`, `GET /schedule-slots/`, `GET /schedule/{slot_id}/roster/`,
`PUT|DELETE /schedule/{slot_id}/`, `PUT /schedule/classes/{class_id}/replace/`, `GET|POST /teachers/`,
`PUT|DELETE /teachers/{assignment_id}/`, `GET /teachers/{teacher_id}/schedule/`. Créneaux et
affectations des seules classes du périmètre ; classe actuelle et cible vérifiées avant toute
écriture (404 identique hors périmètre) ; affectation sans classe refusée à un compte restreint
(403, elle vaut pour tout l'établissement) ; conflits de salle ou d'enseignant contrôlés sur tout
l'établissement avec le message générique existant (Q-S1). `GET /teachers/dashboard/` reste DENY
(portail enseignant, Q-B3-1). INDEPENDENT : lectures de structure `GET /levels/{id}/subjects/`,
`/subjects/{id}/departments|levels|prerequisites/`. **TEACHERS-LIST-01** : `GET /teachers/` exige
`users:read` (auparavant `settings:read`, détenue aussi par élèves et parents). Aucune migration.
Tests : `backend/tests/test_cycle_scope_schedule_teachers.py` (4 rouges sans le filtrage).

### Admissions pour les comptes limités à des cycles (2026-11-24, Q-B3-2, Q-A1)

FILTERED : `GET /admissions/`, `GET /admissions/{admission_id}/`, `GET /admissions/{admission_id}/timeline/`,
`POST /admissions/`, `PATCH /admissions/{admission_id}/`, `PATCH /admissions/{admission_id}/status/`,
`DELETE /admissions/{admission_id}/`, `POST /admissions/{admission_id}/convert/`. Candidatures d'un
niveau des cycles du compte (sans niveau, niveau sans cycle ou d'un autre cycle : 404 identique à
une candidature inexistante) ; création sans niveau refusée (403) ; niveau cible vérifié avant toute
modification. Conversion : `class_id` facultatif ; obligatoire pour un compte restreint (403 sinon)
et dans ses cycles (404) ; l'élève est inscrit dans cette classe pour l'année de la candidature,
dans la même transaction (classe d'un autre niveau : 400, rien n'est créé). Inchangés : formulaires
publics, `GET /admissions/reenrollments/mine/` et `POST /admissions/reenrollments/` (portail parent,
DENY pour un compte restreint, Q-B3-1). Aucune migration ; aucune permission modifiée.
Tests : `backend/tests/test_cycle_scope_admissions.py` (3 rouges sans le filtrage).

### Réponses aux messages des formulaires de contact (2026-11-25, Q-C1, Q-C2)

`POST /public-pages/submissions/{submission_id}/reply/` : `require_permission("admissions:write")`
**et** rôle de la boîte de réception (TENANT_ADMIN, DIRECTOR, STAFF — `_require_staff_min`, comme la
liste et « marquer comme lu »). Message d'un autre établissement : 404 ; enseignant, élève, parent,
comptable : 403. Limite : 20 réponses par minute. L'e-mail part au visiteur au nom de
l'établissement ; adresse de réponse = e-mail de contact publié (`landing.contact_email`, désormais
modifiable dans l'éditeur du site), jamais celle de l'agent. Historique `public_form_replies`
(RLS FORCE) ; un échec d'envoi est enregistré (FAILED) et signalé (502). Compte limité à des
cycles : route refusée (DENY par défaut). `GET /public-pages/submissions/` renvoie en plus
`replies`. Tests : `backend/tests/test_public_form_replies.py`.

Historique des pages publiques (CMS-1a, 2026-11-30) : `GET /public-pages/{id}/versions/` et
`GET /public-pages/{id}/versions/{version_id}/` suivent la lecture des pages (administration, direction,
personnel) ; `POST /public-pages/{id}/versions/{version_id}/restore/` suit leur modification
(administration, direction). Aucune permission nouvelle. Tests : `backend/tests/test_public_page_versions.py`.

Brouillon des pages publiques (CMS-1b, 2026-11-30) : `GET /public-pages/{id}/draft/` suit la lecture des
pages (administration, direction, personnel) ; `PUT /public-pages/{id}/draft/` et
`POST /public-pages/{id}/publish/` sont réservés à l'administration et à la direction. **Droit réduit (D1) :**
une page créée par le personnel est toujours non publiée. Tests : `backend/tests/test_public_page_drafts.py`.

Archivage des pages publiques (CMS-1d, D4, 2026-11-30) : `DELETE /public-pages/{id}/` archive au lieu de
supprimer ; `POST /public-pages/{id}/unarchive/` remet en service. Tous deux réservés à l'administration et
à la direction (inchangé). Tests : `backend/tests/test_public_page_archive.py`.

Relecture des pages publiques (CMS-1d, 2026-11-30), **désactivée par défaut** :
`PUT /public-pages/editorial-workflow/` est réservé à l'administration (pas à la direction). Activée, elle
**réduit** les droits : ni modification directe du contenu, ni mise en ligne sans brouillon validé, et la
dernière personne à avoir modifié un brouillon ne peut pas le valider. `POST …/draft/submit/`,
`…/request-changes/` et `…/approve/` : administration et direction. Aucune permission nouvelle.
Les routes génériques de réglages (`settings:write`) ignorent ce réglage.
Tests : `backend/tests/test_public_page_review.py`.

### Ressources humaines et comptes limités à des cycles (décision 2026-11-25, option A)

Les routes `/hr/*` (employés, contrats, congés, bulletins de paie, numéro d'employé) restent **DENY**
pour un compte limité à des cycles : un employé n'est rattaché à aucun cycle (le champ « service »
est un texte libre) et ces données (salaires, IBAN, sécurité sociale) concernent tout
l'établissement. L'écran RH l'explique (`educationModules.outOfScopeHrReason`). Ouvrir la RH par
cycle demanderait un lien employé → cycle (migration) : non retenu.

### Droits RH par donnée (HR-PERMS-01, LOT-03, matrice validée le 2026-11-30)

| Donnée (permission) | TENANT_ADMIN | DIRECTOR | ACCOUNTANT | SECRETARY | STAFF |
|---|---|---|---|---|---|
| Annuaire (`hr_directory`) | L/É | L/É | L | L/É | L |
| Congés (`hr_leave`) | L/É | L/É | L | L/É | — |
| Contrats et salaires (`hr_contracts`) | L/É | L/É | L | — | — |
| Paie, banque, sécurité sociale (`hr_payroll`) | L/É | L | L/É | — | — |

- Banque et sécurité sociale sont masquées (`null`) sans `hr_payroll:read`. Une valeur masquée
  renvoyée vide n'efface rien ; une valeur non vide sans `hr_payroll:write` donne 403.
- ACCOUNTANT modifie la banque d'une fiche, sans pouvoir modifier le reste de l'annuaire.
- `hr:read` / `hr:write`, inchangées, ne couvrent plus que les demandes des anciens élèves et les
  carrières : elles n'ouvrent plus aucune donnée du personnel.
- Écritures tracées dans `audit_logs`, dans la même transaction : noms des champs, jamais les valeurs.
- Miroir : `src/lib/permissions.ts`. Le menu RH suit `hr_directory:read` : il devient visible pour
  ACCOUNTANT, SECRETARY et STAFF, qui n'y accédaient que par l'adresse.


## TEACHER : seulement les élèves de ses classes (2026-12-13)

Décision du propriétaire : un enseignant ne voit pas les élèves de tout l'établissement.
Les permissions (`students:read`, `grades:read`, `attendance:read`, `users:read`) ne changent
pas ; c'est leur **portée** qui est limitée, dans `app/core/cycle_scope.py`
(`is_student_scope_restricted`, `scoped_class_ids`).

- **Élève visible** : inscription `ACTIVE` de l'année courante dans une classe où l'enseignant
  est affecté ou présent à l'emploi du temps. Sans classe, il ne voit aucun élève.
- **Données** : fiches, notes (toutes matières de ses classes), présences, devoirs, contacts des
  familles, points, recherche, annuaire. Hors de ses classes : liste vide ou 404.
- **Devoirs** : créés ou déplacés uniquement vers une de ses classes (classe obligatoire).
- **Non concernés** : un compte qui porte aussi un rôle de gestion (`PRIVILEGED_SCOPE_ROLES`).
- **Enseignant et parent** : ses propres enfants restent visibles.
- **Exceptions voulues** : il voit toujours SES rendez-vous avec des parents et SES séances de
  pointage en entier, même pour un élève d'une autre classe (`without_teacher_rule`).

Toute nouvelle route lisible par un enseignant et portant une donnée d'élève doit utiliser ces
briques. Preuve : `backend/tests/test_teacher_reads_only_own_students.py`.

## DEPARTMENT_HEAD : seulement les classes de son département (2026-12-13)

Même principe que pour l'enseignant : les permissions ne changent pas, leur **portée** est limitée
dans `app/core/cycle_scope.py` (`is_scoped_department_head`, `department_class_ids`).

- **Classes visibles** : celles des départements qu'il dirige (`departments.head_id`) ; à défaut,
  de ceux dont il est membre. S'il est aussi enseignant, ses classes s'y ajoutent.
- **Lecture et écriture** : élèves, notes, présences, inscriptions, emploi du temps, incidents,
  familles. Hors du département : liste vide ou 404. Sans département : aucun élève.
- **Candidatures** : celles des niveaux de ses classes.
- **Non concernés** : un compte qui porte aussi un rôle plus large (direction, secrétariat,
  personnel, comptabilité).

Preuve : `backend/tests/test_department_head_reads_only_own_department.py`.

## Relier un parent et lire les annonces (2026-12-14)

- **`parents:link`** (nouvelle) : TENANT_ADMIN, DIRECTOR, SECRETARY. Elle protège
  `POST /parents/link/` et `POST /student-parents/`, auparavant sous
  `settings:write` : le secrétariat voyait le bouton « Ajouter parent » et
  recevait un refus. Le compte relié doit déjà être un parent de
  l'établissement. Créer une fiche parent et retirer un lien restent sous
  `settings:write`. Côté interface : `parents:link` et `parents:manage`.
- **`GET /communication/announcements/`** : toujours sans permission, mais une
  annonce n'est renvoyée qu'à ses destinataires, à son auteur et aux rôles qui
  gèrent les annonces (`communications:write`). Tous les rôles cochés, ou aucun :
  tout le monde. Le chef de département reçoit celles du personnel et des
  enseignants.

Tests : `backend/tests/test_announcements_audience.py`.
