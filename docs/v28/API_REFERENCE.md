# Référence API — Gestion Scolaire Pro (V28)

> Générée le 2026-12-16 depuis le code de `main` (`app.openapi()`, FastAPI), sans base de données ni réseau. 542 chemins, 731 opérations, 74 groupes. **Ne pas modifier à la main** : regénérer (procédure en bas de page).

## Règles communes

- Préfixe : `/api/v1`. Les chemins se terminent par une barre oblique.
- Authentification : jeton JWT `Authorization: Bearer …` (sauf routes publiques : connexion, mot de passe oublié, pages publiques, webhooks signés).
- Établissement : déduit du compte et revérifié côté serveur (RLS PostgreSQL). Un en-tête ou un identifiant fourni par le client n'ouvre jamais l'accès à un autre établissement.
- Droits : chaque route exige une permission `ressource:action` (`backend/app/core/security.py`, `docs/PERMISSIONS_MATRIX.md`). Un module désactivé renvoie 403.
- Écritures rejouables (présences hors ligne, paiements) : en-tête `Idempotency-Key`.
- En production, `/docs`, `/redoc` et `openapi.json` sont **désactivés** (`DEBUG=false`) : ce document en tient lieu.

## Points à corriger relevés à la génération

- Le bloc `info` d'OpenAPI renvoie vers `https://schoolflowpro.com/support`, ancien nom de domaine : à remplacer par le contact réel (décision humaine).
- La description annonce « 100 requêtes / minute par IP » : limite non revérifiée ici (V28 ne mesure pas les débits).

## Opérations par groupe

### Academic Years (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/academic-years/` | List Academic Years |
| POST | `/api/v1/academic-years/` | Create Academic Year |
| GET | `/api/v1/academic-years/{ay_id}/` | Get Academic Year |
| PUT | `/api/v1/academic-years/{ay_id}/` | Update Academic Year |
| DELETE | `/api/v1/academic-years/{ay_id}/` | Delete Academic Year |

### Gamification (14)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/achievement-definitions/` | List Achievement Definitions |
| POST | `/api/v1/achievement-definitions/` | Create Achievement Definition |
| PATCH | `/api/v1/achievement-definitions/{achievement_id}/` | Update Achievement Definition |
| DELETE | `/api/v1/achievement-definitions/{achievement_id}/` | Delete Achievement Definition |
| GET | `/api/v1/gamification/event-logs/` | List Gamification Event Logs |
| POST | `/api/v1/gamification/process-event/` | Process Gamification Event |
| GET | `/api/v1/gamification/rules/` | List Gamification Rules |
| POST | `/api/v1/gamification/rules/` | Create Gamification Rule |
| PATCH | `/api/v1/gamification/rules/{rule_id}/` | Update Gamification Rule |
| DELETE | `/api/v1/gamification/rules/{rule_id}/` | Delete Gamification Rule |
| GET | `/api/v1/point-transactions/` | List Point Transactions |
| POST | `/api/v1/point-transactions/` | Create Point Transaction |
| GET | `/api/v1/student-achievements/` | List Student Achievements |
| POST | `/api/v1/student-achievements/` | Award Student Achievement |

### Admissions (17)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/admissions/` | List Admissions |
| POST | `/api/v1/admissions/` | Create Admission |
| POST | `/api/v1/admissions/public/apply/` | Public Apply |
| POST | `/api/v1/admissions/public/reenroll/` | Public Reenroll |
| GET | `/api/v1/admissions/public/status/` | Public Check Status |
| GET | `/api/v1/admissions/public/tenant-info/{slug}/` | Public Tenant Info |
| POST | `/api/v1/admissions/public/upload-document/` | Public Upload Document |
| POST | `/api/v1/admissions/public/verify-student/` | Public Verify Student |
| POST | `/api/v1/admissions/reenrollments/` | Create My Reenrollment |
| GET | `/api/v1/admissions/reenrollments/mine/` | List My Reenrollments |
| GET | `/api/v1/admissions/stats/` | Get Stats |
| GET | `/api/v1/admissions/{admission_id}/` | Get Admission |
| PATCH | `/api/v1/admissions/{admission_id}/` | Edit Admission |
| DELETE | `/api/v1/admissions/{admission_id}/` | Delete Admission |
| POST | `/api/v1/admissions/{admission_id}/convert/` | Convert To Student |
| PATCH | `/api/v1/admissions/{admission_id}/status/` | Transition Status |
| GET | `/api/v1/admissions/{admission_id}/timeline/` | Get Admission Timeline |

### AI (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/ai/audit` | Audit |
| POST | `/api/v1/ai/chat` | Chat |

### Alumni Portal (19)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/alumni/admin/document-requests/` | Admin List Document Requests |
| GET | `/api/v1/alumni/admin/event-registrations/` | Admin List Event Registrations |
| GET | `/api/v1/alumni/admin/job-applications/` | Admin List Job Applications |
| GET | `/api/v1/alumni/admin/mentors/` | Admin List Mentors |
| GET | `/api/v1/alumni/admin/mentorship-requests/` | Admin List Mentorship Requests |
| PATCH | `/api/v1/alumni/admin/mentorship-requests/{request_id}/` | Admin Update Mentorship Request Status |
| GET | `/api/v1/alumni/careers/applications/` | List Job Applications |
| POST | `/api/v1/alumni/careers/applications/` | Create Job Application |
| GET | `/api/v1/alumni/careers/events/` | Alumni Career Events |
| GET | `/api/v1/alumni/careers/jobs/` | Alumni Job Offers |
| GET | `/api/v1/alumni/careers/mentors/` | Alumni Mentors |
| GET | `/api/v1/alumni/dashboard/` | Alumni Dashboard |
| GET | `/api/v1/alumni/document-requests/` | List Document Requests |
| POST | `/api/v1/alumni/document-requests/` | Create Document Request |
| PATCH | `/api/v1/alumni/document-requests/{request_id}/cancel/` | Cancel Document Request |
| GET | `/api/v1/alumni/document-requests/{request_id}/history/` | Get Request History |
| GET | `/api/v1/alumni/mentorship-requests/` | List Mentorship Requests Student |
| POST | `/api/v1/alumni/mentorship-requests/` | Create Mentorship Request |
| GET | `/api/v1/alumni/messaging/staff-recipients/` | Alumni Staff Recipients |

### Analytics (23)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/analytics/academic-kpis/` | Get Academic Kpis |
| GET | `/api/v1/analytics/academic-stats/` | Get Academic Stats |
| GET | `/api/v1/analytics/attendance-trend/` | Get Attendance Trend |
| GET | `/api/v1/analytics/dashboard-kpis/` | Get Dashboard Kpis |
| GET | `/api/v1/analytics/debt-aging/` | Get Debt Aging |
| GET | `/api/v1/analytics/elearning/courses/` | List Elearning Courses |
| POST | `/api/v1/analytics/elearning/courses/` | Create Elearning Course |
| PUT | `/api/v1/analytics/elearning/courses/{course_id}/` | Update Elearning Course |
| DELETE | `/api/v1/analytics/elearning/courses/{course_id}/` | Delete Elearning Course |
| GET | `/api/v1/analytics/elearning/courses/{course_id}/modules/` | List Course Modules |
| GET | `/api/v1/analytics/elearning/enrollments/` | List Course Enrollments |
| GET | `/api/v1/analytics/financial-kpis/` | Get Financial Kpis |
| GET | `/api/v1/analytics/grades-distribution/` | Get Grades Distribution |
| GET | `/api/v1/analytics/home/` | Get Admin Home |
| GET | `/api/v1/analytics/ministry-export/csv/` | Export Ministry Csv |
| GET | `/api/v1/analytics/ministry-kpis/` | Get Ministry Kpis |
| GET | `/api/v1/analytics/ministry-stats/levels/` | Get Ministry Stats By Level |
| GET | `/api/v1/analytics/operational-kpis/` | Get Operational Kpis |
| GET | `/api/v1/analytics/revenue-by-category/` | Get Revenue By Category |
| GET | `/api/v1/analytics/revenue-trend/` | Get Revenue Trend |
| GET | `/api/v1/analytics/risk-scores/` | Get Analytics Risk Scores |
| GET | `/api/v1/analytics/risk-scores/summary/` | Get Analytics Risk Summary |
| GET | `/api/v1/analytics/students-at-risk/` | Get Students At Risk |

### E-learning (10)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/analytics/elearning/courses/{course_id}/content/` | Get Course Content |
| POST | `/api/v1/analytics/elearning/courses/{course_id}/modules/` | Create Module |
| PUT | `/api/v1/analytics/elearning/lessons/{lesson_id}/` | Update Lesson |
| DELETE | `/api/v1/analytics/elearning/lessons/{lesson_id}/` | Delete Lesson |
| PUT | `/api/v1/analytics/elearning/modules/{module_id}/` | Update Module |
| DELETE | `/api/v1/analytics/elearning/modules/{module_id}/` | Delete Module |
| POST | `/api/v1/analytics/elearning/modules/{module_id}/lessons/` | Create Lesson |
| GET | `/api/v1/me/elearning/courses/` | List My Courses |
| GET | `/api/v1/me/elearning/courses/{course_id}/` | Get My Course |
| POST | `/api/v1/me/elearning/lessons/{lesson_id}/complete/` | Complete Lesson |

### Assessments (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/assessments/` | Get Assessments |
| POST | `/api/v1/assessments/` | Create Assessment |
| GET | `/api/v1/assessments/{id}/` | Get Assessment Detail |
| DELETE | `/api/v1/assessments/{id}/` | Delete Assessment |
| PUT | `/api/v1/assessments/{id}/` | Update Assessment |

### Attendance (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/attendance/` | Get Attendance |
| POST | `/api/v1/attendance/` | Create Attendance |
| POST | `/api/v1/attendance/bulk/` | Create Attendance Bulk |
| GET | `/api/v1/attendance/stats/` | Get Attendance Stats |
| PATCH | `/api/v1/attendance/{attendance_id}/` | Update Attendance |
| DELETE | `/api/v1/attendance/{attendance_id}/` | Delete Attendance |

### Audit Logs (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/audit/` | List Audit Logs |
| POST | `/api/v1/audit/` | Create Audit Log |
| GET | `/api/v1/audit/data-quality/` | List Data Quality Anomalies |
| POST | `/api/v1/audit/data-quality/run-checks/` | Run Data Quality Checks |
| PATCH | `/api/v1/audit/data-quality/{anomaly_id}/` | Resolve Data Quality Anomaly |
| POST | `/api/v1/audit/log` | Create Audit Log Alias |

### Authentication (19)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/auth/bootstrap/` | Bootstrap Admin |
| POST | `/api/v1/auth/change-password/` | Change Password |
| GET | `/api/v1/auth/diag/` | Diagnostics |
| POST | `/api/v1/auth/forgot-password/` | Forgot Password |
| GET | `/api/v1/auth/login-diagnostics/` | Login Diagnostics |
| POST | `/api/v1/auth/login/` | Login |
| POST | `/api/v1/auth/logout-all/` | Logout All Devices |
| POST | `/api/v1/auth/logout/` | Logout |
| GET | `/api/v1/auth/me/` | Get Current User Info |
| POST | `/api/v1/auth/refresh/` | Refresh Token |
| POST | `/api/v1/auth/register-school/` | Register School |
| POST | `/api/v1/auth/register/` | Register |
| POST | `/api/v1/auth/reset-forced-password/` | Reset Forced Password |
| POST | `/api/v1/auth/reset-password/` | Reset Password |
| GET | `/api/v1/auth/sessions/` | List My Sessions |
| DELETE | `/api/v1/auth/sessions/{session_id}/` | Revoke My Session |
| GET | `/api/v1/auth/validate-reset-token/` | Validate Reset Token |
| GET | `/api/v1/trusted-devices/` | List Trusted Devices |
| POST | `/api/v1/trusted-devices/` | Register Trusted Device |

### Billing (8)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/billing/cancel/` | Cancel Subscription |
| POST | `/api/v1/billing/maintenance/expire/` | Run Subscription Expiry |
| GET | `/api/v1/billing/plans/` | List Billing Plans |
| GET | `/api/v1/billing/requests/` | List Pending Requests |
| POST | `/api/v1/billing/requests/{subscription_id}/confirm/` | Confirm Subscription Payment |
| POST | `/api/v1/billing/requests/{subscription_id}/reject/` | Reject Subscription Request |
| POST | `/api/v1/billing/subscribe/` | Request Subscription |
| GET | `/api/v1/billing/subscription/` | Get Subscription |

### Campuses (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/campuses/` | List Campuses |
| POST | `/api/v1/campuses/` | Create Campus |
| GET | `/api/v1/campuses/{campus_id}/` | Get Campus |
| PUT | `/api/v1/campuses/{campus_id}/` | Update Campus |
| DELETE | `/api/v1/campuses/{campus_id}/` | Delete Campus |

### Class Sessions (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/class-sessions/` | List Class Sessions |
| GET | `/api/v1/class-sessions/active/` | List Active Class Sessions |

### Classrooms (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/classrooms/` | List Classrooms Alias |
| POST | `/api/v1/classrooms/` | Create Classroom Alias |

### Clubs (7)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/clubs/` | List Clubs |
| POST | `/api/v1/clubs/` | Create Club |
| GET | `/api/v1/clubs/memberships/` | List Memberships |
| POST | `/api/v1/clubs/memberships/` | Add Club Member |
| DELETE | `/api/v1/clubs/memberships/{membership_id}/` | Remove Club Member |
| PUT | `/api/v1/clubs/{club_id}/` | Update Club |
| DELETE | `/api/v1/clubs/{club_id}/` | Delete Club |

### Communication (27)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/communication/announcements/` | Get Announcements |
| POST | `/api/v1/communication/announcements/` | Create Announcement |
| DELETE | `/api/v1/communication/announcements/{announcement_id}/` | Delete Announcement |
| GET | `/api/v1/communication/conversations/` | List Conversations |
| POST | `/api/v1/communication/conversations/` | Create Or Find Conversation |
| GET | `/api/v1/communication/conversations/{conversation_id}/messages/` | Get Messages |
| POST | `/api/v1/communication/conversations/{conversation_id}/messages/` | Send Message |
| POST | `/api/v1/communication/conversations/{conversation_id}/reply-whatsapp/` | Reply Whatsapp |
| GET | `/api/v1/communication/conversations/{conversation_id}/typing/` | Get Typing Participants |
| GET | `/api/v1/communication/forums/` | List Forums |
| POST | `/api/v1/communication/forums/` | Create Forum |
| GET | `/api/v1/communication/forums/post-counts/` | Get Forum Post Counts |
| PATCH | `/api/v1/communication/forums/{forum_id}/` | Update Forum |
| DELETE | `/api/v1/communication/forums/{forum_id}/` | Delete Forum |
| GET | `/api/v1/communication/messages/search/` | Search My Messages |
| GET | `/api/v1/communication/messages/{message_id}/reactions/` | List Message Reactions |
| POST | `/api/v1/communication/messages/{message_id}/reactions/` | Add Message Reaction |
| DELETE | `/api/v1/communication/messages/{message_id}/reactions/` | Remove Message Reaction |
| GET | `/api/v1/communication/messaging/poll/` | Poll New Messages |
| GET | `/api/v1/communication/messaging/recipients/` | Get Messaging Recipients |
| GET | `/api/v1/communication/messaging/teacher-recipients/` | Get Teacher Recipients |
| GET | `/api/v1/communication/messaging/unread-count/` | Get Unread Count |
| GET | `/api/v1/communication/messaging/users/` | Get Messaging Users |
| GET | `/api/v1/communication/presence/{user_id}/` | Get User Presence |
| POST | `/api/v1/communication/send-notification-email/` | Send Notification Email |
| GET | `/api/v1/communication/whatsapp-threads/` | List Whatsapp Threads |
| GET | `/api/v1/communication/whatsapp-threads/{thread_id}/messages/` | List Whatsapp Thread Messages |

### RGPD (14)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/consent/` | List Consents |
| POST | `/api/v1/consent/record/` | Record Consent |
| GET | `/api/v1/rgpd/audit-logs/` | Get Rgpd Audit Logs |
| GET | `/api/v1/rgpd/check-retention/{user_id}/` | Check Legal Retention |
| POST | `/api/v1/rgpd/direct-delete/{user_id}/` | Direct Delete User |
| GET | `/api/v1/rgpd/export-history/` | Get Rgpd Export History |
| GET | `/api/v1/rgpd/export-history/me/` | Get My Rgpd Export History |
| POST | `/api/v1/rgpd/export/` | Export User Data |
| GET | `/api/v1/rgpd/requests/` | List Deletion Requests |
| POST | `/api/v1/rgpd/requests/` | Create Deletion Request |
| PATCH | `/api/v1/rgpd/requests/{request_id}/` | Process Deletion Request |
| GET | `/api/v1/rgpd/retention-risks/` | Get Rgpd Retention Risks |
| GET | `/api/v1/rgpd/search/` | Search Users For Rgpd |
| GET | `/api/v1/rgpd/stats/` | Get Rgpd Stats |

### E-Learning (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/course-discussions/` | List Course Discussions |
| POST | `/api/v1/course-discussions/` | Create Course Discussion |
| GET | `/api/v1/courses/` | List Courses Alias |
| GET | `/api/v1/quiz-questions/` | List Quiz Questions |
| POST | `/api/v1/quiz-questions/` | Create Quiz Question |
| DELETE | `/api/v1/quiz-questions/{question_id}/` | Delete Quiz Question |

### Department Portal (17)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/department-portal/alerts/` | Create Department Alert |
| GET | `/api/v1/department-portal/alerts/` | List Department Alerts |
| POST | `/api/v1/department-portal/alerts/send/` | Send Department Alert Email |
| GET | `/api/v1/department-portal/attendance/` | Department Attendance |
| GET | `/api/v1/department-portal/classrooms/` | Department Classrooms |
| GET | `/api/v1/department-portal/dashboard/` | Department Dashboard |
| GET | `/api/v1/department-portal/exams/` | Department Exams |
| POST | `/api/v1/department-portal/exams/` | Create Exam |
| PUT | `/api/v1/department-portal/exams/{exam_id}/` | Update Exam |
| DELETE | `/api/v1/department-portal/exams/{exam_id}/` | Delete Exam |
| GET | `/api/v1/department-portal/members/` | Get Department Membership |
| GET | `/api/v1/department-portal/my-department/` | Get My Department |
| GET | `/api/v1/department-portal/reports/grades/` | Department Grades Report |
| GET | `/api/v1/department-portal/reports/stats/` | Department Report Stats |
| GET | `/api/v1/department-portal/schedule/` | Department Schedule |
| GET | `/api/v1/department-portal/students/` | Department Students |
| GET | `/api/v1/department-portal/teachers/` | Department Teachers |

### Departments (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/departments/` | Read Departments |
| POST | `/api/v1/departments/` | Create Department |
| GET | `/api/v1/departments/{dept_id}/` | Read Department |
| PUT | `/api/v1/departments/{dept_id}/` | Update Department |
| DELETE | `/api/v1/departments/{dept_id}/` | Delete Department |

### Education modules (11)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/education/catalog/` | Read Catalog |
| GET | `/api/v1/education/configuration/` | Read Configuration |
| PUT | `/api/v1/education/configuration/` | Write Configuration |
| GET | `/api/v1/education/cycles/` | List Cycles |
| POST | `/api/v1/education/cycles/` | Create Cycle |
| PATCH | `/api/v1/education/cycles/{cycle_id}/` | Update Cycle |
| PUT | `/api/v1/education/cycles/{cycle_id}/levels/` | Assign Cycle Levels |
| GET | `/api/v1/education/my-scope/` | Get My Scope |
| POST | `/api/v1/education/preview/` | Preview Configuration |
| GET | `/api/v1/education/staff-cycles/` | List Staff Cycles |
| PUT | `/api/v1/education/staff-cycles/{user_id}/` | Assign Staff Cycles |

### Enrollments (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/enrollments/` | List Enrollments Alias |
| POST | `/api/v1/enrollments/` | Create Enrollment Alias |
| GET | `/api/v1/enrollments/counts/` | Enrollment Counts Alias |
| DELETE | `/api/v1/enrollments/{enrollment_id}/` | Withdraw Enrollment Alias |
| POST | `/api/v1/enrollments/{enrollment_id}/transfer/` | Transfer Enrollment Alias |

### LMD Exam Sessions (3)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/exam-sessions/` | List Exam Sessions |
| POST | `/api/v1/exam-sessions/` | Create Exam Session |
| PATCH | `/api/v1/exam-sessions/{session_id}/` | Update Exam Session |

### Faculties (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/faculties/` | Read Faculties |
| POST | `/api/v1/faculties/` | Create Faculty |
| GET | `/api/v1/faculties/{faculty_id}/` | Read Faculty |
| PUT | `/api/v1/faculties/{faculty_id}/` | Update Faculty |
| DELETE | `/api/v1/faculties/{faculty_id}/` | Delete Faculty |

### Grade History (1)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/grade-history/` | List Grade History Alias |

### Grades (8)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/grades/` | List Grades |
| POST | `/api/v1/grades/` | Create Grade |
| POST | `/api/v1/grades/bulk` | Create Bulk Grades |
| GET | `/api/v1/grades/history/` | List Grade History |
| GET | `/api/v1/grades/student/{student_id}/average/` | Get Student Average |
| GET | `/api/v1/grades/{grade_id}/` | Get Grade |
| PUT | `/api/v1/grades/{grade_id}/` | Update Grade |
| DELETE | `/api/v1/grades/{grade_id}/` | Delete Grade |

### Health (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/health/` | Health Check |
| GET | `/health/` | Compatibility readiness probe |
| GET | `/health/live` | Liveness probe |
| GET | `/health/ready` | Readiness probe |

### Homework Submissions (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/homework-submissions/` | List Homework Submissions |
| PUT | `/api/v1/homework-submissions/{submission_id}` | Update Homework Submission |

### Homework (9)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/homework/` | List Homework |
| POST | `/api/v1/homework/` | Create Homework |
| GET | `/api/v1/homework/submissions/{student_id}/` | Get Student Submissions |
| POST | `/api/v1/homework/submissions/{submission_id}/grade/` | Grade Submission |
| GET | `/api/v1/homework/{homework_id}/` | Get Homework |
| PUT | `/api/v1/homework/{homework_id}/` | Update Homework |
| DELETE | `/api/v1/homework/{homework_id}/` | Delete Homework |
| PUT | `/api/v1/homework/{homework_id}/submissions/{submission_id}/` | Update Student Submission Content |
| POST | `/api/v1/homework/{homework_id}/submit/` | Submit Homework |

### Human Resources (32)

| Méthode | Chemin | Résumé |
|---|---|---|
| PUT | `/api/v1/hr/alumni-document-requests/{request_id}/` | Admin Update Document Request |
| POST | `/api/v1/hr/alumni-mentors/` | Create Alumni Mentor |
| PUT | `/api/v1/hr/alumni-mentors/{mentor_id}/` | Update Alumni Mentor |
| DELETE | `/api/v1/hr/alumni-mentors/{mentor_id}/` | Delete Alumni Mentor |
| POST | `/api/v1/hr/alumni-request-history/` | Create Request History Entry |
| POST | `/api/v1/hr/career-events/` | Create Career Event |
| PUT | `/api/v1/hr/career-events/{event_id}/` | Update Career Event |
| DELETE | `/api/v1/hr/career-events/{event_id}/` | Delete Career Event |
| GET | `/api/v1/hr/contracts/` | Read Contracts |
| POST | `/api/v1/hr/contracts/` | Create Contract |
| PUT | `/api/v1/hr/contracts/{contract_id}/` | Update Contract |
| DELETE | `/api/v1/hr/contracts/{contract_id}/` | Delete Contract |
| GET | `/api/v1/hr/employees/` | Read Employees |
| POST | `/api/v1/hr/employees/` | Create Employee |
| GET | `/api/v1/hr/employees/{employee_id}/` | Read Employee |
| PUT | `/api/v1/hr/employees/{employee_id}/` | Update Employee |
| DELETE | `/api/v1/hr/employees/{employee_id}/` | Delete Employee |
| PUT | `/api/v1/hr/job-applications/{application_id}/` | Update Job Application |
| POST | `/api/v1/hr/job-offers/` | Create Job Offer |
| PUT | `/api/v1/hr/job-offers/{offer_id}/` | Update Job Offer |
| DELETE | `/api/v1/hr/job-offers/{offer_id}/` | Delete Job Offer |
| GET | `/api/v1/hr/last-employee-number/` | Read Last Employee Number |
| GET | `/api/v1/hr/leave-requests/` | Read Leave Requests |
| POST | `/api/v1/hr/leave-requests/` | Create Leave Request |
| PUT | `/api/v1/hr/leave-requests/{leave_id}/` | Update Leave Status |
| DELETE | `/api/v1/hr/leave-requests/{leave_id}/` | Delete Leave Request |
| GET | `/api/v1/hr/payslips/` | Read Payslips |
| POST | `/api/v1/hr/payslips/` | Create Payslip |
| PUT | `/api/v1/hr/payslips/{payslip_id}/` | Update Payslip |
| DELETE | `/api/v1/hr/payslips/{payslip_id}/` | Delete Payslip |
| GET | `/api/v1/hr/teacher-work-hours/` | List Teacher Work Hours |
| POST | `/api/v1/hr/teacher-work-hours/` | Create Teacher Work Hour |

### Data Import (10)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/import/jobs/{job_id}/` | Get Import Job Status |
| POST | `/api/v1/import/parents/confirm/` | Confirm Parent Import |
| POST | `/api/v1/import/parents/preview/` | Preview Parent Import |
| GET | `/api/v1/import/parents/template/` | Download Parent Template |
| POST | `/api/v1/import/students/confirm/` | Confirm Student Import |
| POST | `/api/v1/import/students/preview/` | Preview Student Import |
| GET | `/api/v1/import/students/template/` | Download Student Template |
| POST | `/api/v1/import/teachers/confirm/` | Confirm Teacher Import |
| POST | `/api/v1/import/teachers/preview/` | Preview Teacher Import |
| GET | `/api/v1/import/teachers/template/` | Download Teacher Template |

### Incidents (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/incidents/` | List Incidents |
| POST | `/api/v1/incidents/` | Create Incident |
| PUT | `/api/v1/incidents/{incident_id}/` | Update Incident |
| PUT | `/api/v1/incidents/{incident_id}/assign/` | Assign Incident |
| PUT | `/api/v1/incidents/{incident_id}/resolve/` | Resolve Incident |

### Infrastructure (21)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/infrastructure/all-subject-levels/` | Read All Subject Levels |
| GET | `/api/v1/infrastructure/classroom-departments/` | Read Classroom Departments |
| GET | `/api/v1/infrastructure/classrooms/` | Read Classrooms |
| POST | `/api/v1/infrastructure/classrooms/` | Create Classroom |
| PUT | `/api/v1/infrastructure/classrooms/{class_id}/` | Update Classroom |
| DELETE | `/api/v1/infrastructure/classrooms/{class_id}/` | Delete Classroom |
| GET | `/api/v1/infrastructure/classrooms/{class_id}/departments/` | Read Classroom Departments |
| GET | `/api/v1/infrastructure/classrooms/{class_id}/subjects/` | Read Classroom Subjects |
| POST | `/api/v1/infrastructure/classrooms/{class_id}/subjects/{subject_id}/` | Assign Subject To Classroom |
| DELETE | `/api/v1/infrastructure/classrooms/{class_id}/subjects/{subject_id}/` | Remove Subject From Classroom |
| GET | `/api/v1/infrastructure/enrollments/` | Read Enrollments |
| POST | `/api/v1/infrastructure/enrollments/` | Create Enrollment |
| GET | `/api/v1/infrastructure/enrollments/counts/` | Read Enrollment Counts |
| GET | `/api/v1/infrastructure/programs/` | Read Programs |
| POST | `/api/v1/infrastructure/programs/` | Create Program |
| PATCH | `/api/v1/infrastructure/programs/{program_id}/` | Update Program |
| DELETE | `/api/v1/infrastructure/programs/{program_id}/` | Delete Program |
| GET | `/api/v1/infrastructure/rooms/` | Read Rooms |
| POST | `/api/v1/infrastructure/rooms/` | Create Room |
| GET | `/api/v1/infrastructure/rooms/count/` | Count Rooms |
| DELETE | `/api/v1/infrastructure/rooms/{room_id}/` | Delete Room |

### Inventory & POS (12)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/inventory/adjust/` | Adjust Stock |
| GET | `/api/v1/inventory/categories/` | List Categories |
| POST | `/api/v1/inventory/categories/` | Create Category |
| GET | `/api/v1/inventory/items/` | List Items |
| POST | `/api/v1/inventory/items/` | Create Item |
| PATCH | `/api/v1/inventory/items/{item_id}/` | Update Item |
| DELETE | `/api/v1/inventory/items/{item_id}/` | Delete Item |
| GET | `/api/v1/inventory/orders/` | List Orders |
| POST | `/api/v1/inventory/orders/` | Create Order |
| POST | `/api/v1/inventory/orders/{order_id}/cancel/` | Cancel Order |
| GET | `/api/v1/inventory/orders/{order_id}/items/` | List Order Items |
| GET | `/api/v1/inventory/transactions/` | List Transactions |

### Invoices (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/invoices/` | List Invoices Alias |
| POST | `/api/v1/invoices/` | Create Invoice Alias |
| PUT | `/api/v1/invoices/{invoice_id}/` | Update Invoice Alias |
| DELETE | `/api/v1/invoices/{invoice_id}/` | Delete Invoice Alias |

### Kiosk (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/kiosk/devices/` | List Kiosk Devices |
| POST | `/api/v1/kiosk/devices/` | Create Kiosk Device |
| DELETE | `/api/v1/kiosk/devices/{device_id}/` | Revoke Kiosk Device |
| POST | `/api/v1/kiosk/scan/` | Kiosk Scan |

### Levels (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/levels/` | List Levels |
| POST | `/api/v1/levels/` | Create Level |
| GET | `/api/v1/levels/{level_id}/` | Get Level |
| PUT | `/api/v1/levels/{level_id}/` | Update Level |
| DELETE | `/api/v1/levels/{level_id}/` | Delete Level |
| GET | `/api/v1/levels/{level_id}/subjects/` | Get Level Subjects |

### Library (11)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/library/borrow/` | Borrow Resource |
| GET | `/api/v1/library/borrowers/` | List Borrowers |
| GET | `/api/v1/library/categories/` | List Categories |
| POST | `/api/v1/library/categories/` | Create Category |
| PUT | `/api/v1/library/categories/{category_id}/` | Update Category |
| DELETE | `/api/v1/library/categories/{category_id}/` | Delete Category |
| GET | `/api/v1/library/resources/` | List Resources |
| POST | `/api/v1/library/resources/` | Create Resource |
| PUT | `/api/v1/library/resources/{resource_id}/` | Update Resource |
| DELETE | `/api/v1/library/resources/{resource_id}/` | Delete Resource |
| POST | `/api/v1/library/return/` | Return Resource |

### MFA (16)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/mfa/backup-codes/` | List Backup Codes |
| GET | `/api/v1/mfa/backup-codes/count/` | Count Backup Codes |
| POST | `/api/v1/mfa/backup-codes/generate/` | Generate Backup Codes |
| POST | `/api/v1/mfa/backup-codes/verify/` | Verify Backup Code |
| POST | `/api/v1/mfa/login/verify/` | Verify Login Mfa |
| GET | `/api/v1/mfa/otp/remaining/` | Get Otp Remaining |
| POST | `/api/v1/mfa/otp/request/` | Request Otp |
| POST | `/api/v1/mfa/otp/verify/` | Verify Otp |
| POST | `/api/v1/mfa/setup/enroll/` | Setup Enroll Totp |
| POST | `/api/v1/mfa/setup/verify/` | Setup Verify Totp |
| GET | `/api/v1/mfa/status/` | Get Mfa Status |
| POST | `/api/v1/mfa/toggle/` | Toggle Mfa |
| POST | `/api/v1/mfa/totp/disable/` | Disable Totp |
| POST | `/api/v1/mfa/totp/enroll/` | Enroll Totp |
| GET | `/api/v1/mfa/totp/status/` | Get Totp Status |
| POST | `/api/v1/mfa/totp/verify/` | Verify Totp |

### Ministry (National Supervision) (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/ministry/overview/` | Get National Overview |
| GET | `/api/v1/ministry/overview/export/` | Export National Overview Csv |

### Notifications (16)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/notifications/` | Read Notifications |
| POST | `/api/v1/notifications/` | Create Notification |
| POST | `/api/v1/notifications/bulk/` | Create Bulk Notifications |
| DELETE | `/api/v1/notifications/clear-read/` | Clear Read Notifications |
| POST | `/api/v1/notifications/mark-all-read/` | Mark All As Read |
| GET | `/api/v1/notifications/preferences/` | Read Notification Preferences |
| PUT | `/api/v1/notifications/preferences/` | Update Notification Preferences |
| POST | `/api/v1/notifications/send-parent-alert/` | Send Parent Alert |
| GET | `/api/v1/notifications/settings/` | Get Notification Channel Settings |
| PATCH | `/api/v1/notifications/settings/` | Update Notification Channel Settings |
| GET | `/api/v1/notifications/subscriptions/` | Read Subscriptions |
| POST | `/api/v1/notifications/subscriptions/` | Create Subscription |
| DELETE | `/api/v1/notifications/subscriptions/` | Delete Subscription |
| POST | `/api/v1/notifications/whatsapp/test/` | Send Whatsapp Test Message |
| PATCH | `/api/v1/notifications/{notification_id}/` | Update Notification |
| DELETE | `/api/v1/notifications/{notification_id}/` | Delete Notification |

### Parents (29)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/parents/` | List Parents |
| POST | `/api/v1/parents/` | Create Parent |
| GET | `/api/v1/parents/appointment-slots/` | List Parent Appointment Slots |
| POST | `/api/v1/parents/appointment-slots/` | Create Parent Appointment Slot |
| GET | `/api/v1/parents/appointments/` | List Parent Appointments |
| POST | `/api/v1/parents/appointments/` | Create Parent Appointment |
| POST | `/api/v1/parents/appointments/{appointment_id}/cancel/` | Cancel Parent Appointment |
| GET | `/api/v1/parents/children-teachers/` | Read Children Teachers |
| GET | `/api/v1/parents/children/` | Read Parent Children |
| GET | `/api/v1/parents/dashboard/` | Get Parent Dashboard |
| GET | `/api/v1/parents/family-account/` | Read Own Family Account |
| GET | `/api/v1/parents/grades/` | List Parent Grades |
| POST | `/api/v1/parents/invoices/pdf/` | Generate Invoice Pdf |
| POST | `/api/v1/parents/link/` | Create Parent Student Link |
| DELETE | `/api/v1/parents/link/{link_id}/` | Remove Parent Student Link |
| GET | `/api/v1/parents/payment-schedules/` | List Parent Payment Schedules |
| POST | `/api/v1/parents/payments/create/` | Create Parent Payment |
| GET | `/api/v1/parents/payments/return/` | Payment Return |
| POST | `/api/v1/parents/payments/webhook/cinetpay/` | Cinetpay Webhook |
| POST | `/api/v1/parents/payments/webhook/orange-money/` | Orange Money Webhook |
| POST | `/api/v1/parents/payments/webhook/paytech/` | Paytech Webhook |
| POST | `/api/v1/parents/payments/webhook/wave/` | Wave Webhook |
| DELETE | `/api/v1/parents/pending/{parent_id}/` | Delete Pending Parent |
| POST | `/api/v1/parents/report-cards/generate/` | Generate Report Card |
| GET | `/api/v1/parents/risk-scores/` | Get Risk Scores |
| GET | `/api/v1/parents/students/{student_id}/parents/` | Read Student Parents |
| GET | `/api/v1/parents/terms/` | List Parent Terms |
| POST | `/api/v1/parents/transcript/generate/` | Generate Parent Transcript |
| GET | `/api/v1/parents/unlinked-students/` | Get Unlinked Students |

### Payment Schedules (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/payment-schedules/` | List Payment Schedules |
| POST | `/api/v1/payment-schedules/` | Create Payment Schedules |
| DELETE | `/api/v1/payment-schedules/` | Delete Payment Schedules By Filter |
| GET | `/api/v1/payment-schedules/{schedule_id}` | Get Payment Schedule |
| PUT | `/api/v1/payment-schedules/{schedule_id}` | Update Payment Schedule |
| DELETE | `/api/v1/payment-schedules/{schedule_id}` | Delete Payment Schedule |

### Payments (26)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/payments/export/` | Export Payments Csv |
| GET | `/api/v1/payments/families/` | Find Families |
| GET | `/api/v1/payments/families/{parent_id}/` | Read Family Account |
| GET | `/api/v1/payments/families/{parent_id}/receipt/{receipt_number}/pdf/` | Get Family Receipt Pdf |
| POST | `/api/v1/payments/families/{parent_id}/register/` | Register Family Payment |
| GET | `/api/v1/payments/fees/` | List Fees |
| POST | `/api/v1/payments/fees/` | Create Fee |
| PUT | `/api/v1/payments/fees/{fee_id}/` | Update Fee |
| DELETE | `/api/v1/payments/fees/{fee_id}/` | Delete Fee |
| POST | `/api/v1/payments/intent/` | Create Payment Intent |
| GET | `/api/v1/payments/invoices/` | List Invoices |
| POST | `/api/v1/payments/invoices/` | Create Invoice Atomic |
| GET | `/api/v1/payments/invoices/export/` | Export Invoices Csv |
| PUT | `/api/v1/payments/invoices/{invoice_id}/` | Update Invoice Endpoint |
| DELETE | `/api/v1/payments/invoices/{invoice_id}/` | Delete Invoice Endpoint |
| GET | `/api/v1/payments/overview/` | Finance Overview |
| GET | `/api/v1/payments/payments/` | List Payments |
| POST | `/api/v1/payments/register/` | Register Payment |
| GET | `/api/v1/payments/reminders/automation/` | Read Reminder Automation |
| PUT | `/api/v1/payments/reminders/automation/` | Update Reminder Automation |
| GET | `/api/v1/payments/reminders/preview/` | Preview Payment Reminders |
| POST | `/api/v1/payments/send-invoice-email/` | Send Invoice Email |
| POST | `/api/v1/payments/send-reminders/` | Send Payment Reminders |
| GET | `/api/v1/payments/sequence/` | Get Next Sequence |
| GET | `/api/v1/payments/{payment_id}/receipt/` | Get Payment Receipt |
| POST | `/api/v1/payments/{payment_id}/reverse/` | Reverse Payment |

### Platform (SaaS Enterprise) (7)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/platform/branding/me/` | Get My Branding |
| PATCH | `/api/v1/platform/branding/me/` | Update My Branding |
| GET | `/api/v1/platform/domains/me/` | List My Domains |
| POST | `/api/v1/platform/domains/me/` | Create My Domain |
| GET | `/api/v1/platform/plans/` | List Plans |
| GET | `/api/v1/platform/usage/me/` | Get My Tenant Usage |
| GET | `/api/v1/platform/usage/tenants/{tenant_id}/` | Get Tenant Usage As Platform |

### Platform (SaaS) (11)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/platform/email/health/` | Get Email Health |
| POST | `/api/v1/platform/email/test-send/` | Send Test Email |
| GET | `/api/v1/platform/jobs/health/` | Get Jobs Health |
| GET | `/api/v1/platform/saas-metrics/` | Get Saas Metrics |
| GET | `/api/v1/platform/security/database-role/` | Get Database Role Security |
| GET | `/api/v1/platform/tenants/` | List Platform Tenants |
| GET | `/api/v1/platform/tenants/{tenant_id}/health/` | Get Tenant Health |
| POST | `/api/v1/platform/tenants/{tenant_id}/impersonate/` | Impersonate Tenant |
| GET | `/api/v1/platform/tenants/{tenant_id}/integrations-health/` | Get Tenant Integrations Health |
| PATCH | `/api/v1/platform/tenants/{tenant_id}/subscription/` | Update Tenant Subscription |
| GET | `/api/v1/platform/webhooks/recent-failures/` | Get Recent Webhook Failures |

### Presence (1)

| Méthode | Chemin | Résumé |
|---|---|---|
| PUT | `/api/v1/presence/` | Update Presence |

### Public Pages (Admin) (24)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/public-pages/` | Create Public Page |
| GET | `/api/v1/public-pages/` | List Public Pages |
| GET | `/api/v1/public-pages/editorial-workflow/` | Get Editorial Workflow |
| PUT | `/api/v1/public-pages/editorial-workflow/` | Set Editorial Workflow |
| GET | `/api/v1/public-pages/nav/` | List Nav Pages |
| POST | `/api/v1/public-pages/reorder/` | Reorder Public Pages |
| GET | `/api/v1/public-pages/submissions/` | List Form Submissions |
| GET | `/api/v1/public-pages/submissions/export/` | Export Submissions Csv |
| DELETE | `/api/v1/public-pages/submissions/{submission_id}/` | Delete Submission |
| PATCH | `/api/v1/public-pages/submissions/{submission_id}/mark-read/` | Mark Submission Read |
| POST | `/api/v1/public-pages/submissions/{submission_id}/reply/` | Reply To Submission |
| GET | `/api/v1/public-pages/{page_id}/` | Get Public Page |
| PUT | `/api/v1/public-pages/{page_id}/` | Update Public Page |
| DELETE | `/api/v1/public-pages/{page_id}/` | Delete Public Page |
| GET | `/api/v1/public-pages/{page_id}/draft/` | Get Page Draft |
| PUT | `/api/v1/public-pages/{page_id}/draft/` | Save Page Draft |
| POST | `/api/v1/public-pages/{page_id}/draft/approve/` | Approve Page Draft |
| POST | `/api/v1/public-pages/{page_id}/draft/request-changes/` | Request Page Draft Changes |
| POST | `/api/v1/public-pages/{page_id}/draft/submit/` | Submit Page Draft |
| POST | `/api/v1/public-pages/{page_id}/publish/` | Publish Page Draft |
| POST | `/api/v1/public-pages/{page_id}/unarchive/` | Unarchive Public Page |
| GET | `/api/v1/public-pages/{page_id}/versions/` | List Page Versions |
| GET | `/api/v1/public-pages/{page_id}/versions/{version_id}/` | Get Page Version |
| POST | `/api/v1/public-pages/{page_id}/versions/{version_id}/restore/` | Restore Page Version |

### Push Subscriptions (3)

| Méthode | Chemin | Résumé |
|---|---|---|
| DELETE | `/api/v1/push-subscriptions/` | Delete Push Subscription |
| POST | `/api/v1/push-subscriptions/onesignal-link/` | Onesignal Link User |
| POST | `/api/v1/push-subscriptions/upsert/` | Upsert Push Subscription |

### Rooms (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/rooms/` | List Rooms Alias |
| POST | `/api/v1/rooms/` | Create Room Alias |
| GET | `/api/v1/rooms/count/` | Count Rooms Alias |
| DELETE | `/api/v1/rooms/{room_id}/` | Delete Room Alias |

### Schedule Slots (1)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/schedule-slots/` | List Schedule Slots Alias |

### Schedule (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/schedule/` | List Schedule |
| POST | `/api/v1/schedule/` | Create Schedule Slot |
| PUT | `/api/v1/schedule/classes/{class_id}/replace/` | Replace Class Schedule |
| PUT | `/api/v1/schedule/{slot_id}/` | Update Schedule Slot |
| DELETE | `/api/v1/schedule/{slot_id}/` | Delete Schedule Slot |
| GET | `/api/v1/schedule/{slot_id}/roster/` | Get Schedule Slot Roster |

### School Events (1)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/school-events/` | List School Events |

### School Life (56)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/school-life/appointment-slots/` | List Appointment Slots |
| POST | `/api/v1/school-life/appointment-slots/` | Create Appointment Slot |
| GET | `/api/v1/school-life/appointment-slots/appointments/` | List Teacher Appointments |
| PATCH | `/api/v1/school-life/appointment-slots/appointments/{appointment_id}/` | Update Teacher Appointment Status |
| POST | `/api/v1/school-life/appointment-slots/bulk/` | Bulk Create Appointment Slots |
| DELETE | `/api/v1/school-life/appointment-slots/{slot_id}/` | Delete Appointment Slot |
| GET | `/api/v1/school-life/assessments/` | Read Assessments |
| POST | `/api/v1/school-life/assessments/` | Create Assessment |
| PUT | `/api/v1/school-life/assessments/{assessment_id}/` | Update Assessment |
| DELETE | `/api/v1/school-life/assessments/{assessment_id}/` | Delete Assessment |
| GET | `/api/v1/school-life/attendance/` | Read Attendance |
| POST | `/api/v1/school-life/attendance/` | Create Attendance |
| PUT | `/api/v1/school-life/attendance/{attendance_id}/` | Update Attendance |
| DELETE | `/api/v1/school-life/attendance/{attendance_id}/` | Delete Attendance |
| GET | `/api/v1/school-life/badges/` | List Badges |
| GET | `/api/v1/school-life/bookable-resources/` | List Bookable Resources |
| POST | `/api/v1/school-life/bookable-resources/` | Create Bookable Resource |
| PUT | `/api/v1/school-life/bookable-resources/{resource_id}/` | Update Bookable Resource |
| PATCH | `/api/v1/school-life/bookable-resources/{resource_id}/` | Patch Bookable Resource |
| GET | `/api/v1/school-life/bookings/` | List Bookings |
| POST | `/api/v1/school-life/bookings/` | Create Booking |
| PUT | `/api/v1/school-life/bookings/{booking_id}/` | Update Booking Status |
| GET | `/api/v1/school-life/check-ins/` | Read Check Ins |
| POST | `/api/v1/school-life/check-ins/` | Create Check In |
| GET | `/api/v1/school-life/check-ins/assignments/` | List Check In Assignments |
| GET | `/api/v1/school-life/check-ins/badges/` | Lookup Check In Badge |
| GET | `/api/v1/school-life/check-ins/sessions/` | List Check In Sessions |
| POST | `/api/v1/school-life/check-ins/sessions/` | Create Check In Session |
| POST | `/api/v1/school-life/check-ins/sessions/start/` | Start Check In Session |
| PATCH | `/api/v1/school-life/check-ins/sessions/{session_id}/end/` | End Check In Session |
| GET | `/api/v1/school-life/event-registrations/` | List Event Registrations |
| POST | `/api/v1/school-life/event-registrations/` | Create Event Registration |
| GET | `/api/v1/school-life/events/` | Read Events |
| POST | `/api/v1/school-life/events/` | Create Event |
| GET | `/api/v1/school-life/events/export.ics` | Export Events Ics |
| PUT | `/api/v1/school-life/events/{event_id}/` | Update Event |
| DELETE | `/api/v1/school-life/events/{event_id}/` | Delete Event |
| GET | `/api/v1/school-life/gamification/stats/` | Get Gamification Stats |
| POST | `/api/v1/school-life/generate-certificate/pdf/` | Generate Certificate Pdf |
| POST | `/api/v1/school-life/generate-report-card/pdf/` | Generate Report Card Pdf |
| POST | `/api/v1/school-life/generate-report-card/v2/` | Generate Smart Report Card |
| POST | `/api/v1/school-life/generate-report-cards/batch/` | Generate Batch Report Cards |
| GET | `/api/v1/school-life/grades/` | Read Grades |
| POST | `/api/v1/school-life/grades/` | Create Grade |
| PUT | `/api/v1/school-life/grades/{grade_id}/` | Update Grade |
| DELETE | `/api/v1/school-life/grades/{grade_id}/` | Delete Grade |
| GET | `/api/v1/school-life/jobs/{job_id}/` | Get School Life Job Status |
| GET | `/api/v1/school-life/report-cards/class-summary/` | Get Report Card Class Summary |
| GET | `/api/v1/school-life/student-cards/` | List Student Cards |
| POST | `/api/v1/school-life/student-cards/issue/` | Issue Student Cards |
| DELETE | `/api/v1/school-life/student-cards/{student_id}/` | Revoke Student Card |
| GET | `/api/v1/school-life/students-without-badges/` | Students Without Badges |
| GET | `/api/v1/student-badges/` | List Student Badges |
| POST | `/api/v1/student-badges/` | Create Student Badge |
| DELETE | `/api/v1/student-badges/{badge_id}/` | Delete Student Badge |
| GET | `/api/v1/student-check-ins/` | List Student Check Ins |

### Early Warnings (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/school-life/early-warnings/` | List Early Warnings |
| POST | `/api/v1/school-life/early-warnings/` | Create Early Warning |
| GET | `/api/v1/school-life/early-warnings/paginated/` | List Early Warnings Paginated |
| GET | `/api/v1/school-life/early-warnings/summary/` | Early Warnings Summary |
| PUT | `/api/v1/school-life/early-warnings/{warning_id}/` | Update Early Warning |

### Search (2)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/search/` | Global Search |
| GET | `/api/v1/search/types/` | List Searchable Types |

### Semesters (7)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/semesters/` | Read Semesters |
| POST | `/api/v1/semesters/` | Create Semester |
| GET | `/api/v1/semesters/{semester_id}/` | Read Semester |
| PUT | `/api/v1/semesters/{semester_id}/` | Update Semester |
| DELETE | `/api/v1/semesters/{semester_id}/` | Delete Semester |
| GET | `/api/v1/semesters/{semester_id}/progression/{student_id}/` | Get Semester Progression Eligibility |
| GET | `/api/v1/semesters/{semester_id}/validation/{student_id}/` | Get Semester Validation |

### Shared Notes (8)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/shared-note-comments/` | List Note Comments |
| POST | `/api/v1/shared-note-comments/` | Create Note Comment |
| GET | `/api/v1/shared-note-likes/` | List Note Likes |
| POST | `/api/v1/shared-note-likes/` | Like Note |
| DELETE | `/api/v1/shared-note-likes/` | Unlike Note |
| GET | `/api/v1/shared-notes/` | List Shared Notes |
| POST | `/api/v1/shared-notes/` | Create Shared Note |
| DELETE | `/api/v1/shared-notes/{note_id}` | Delete Shared Note |

### Storage (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/storage/presigned-url/{object_name}` | Get Presigned Url |
| GET | `/api/v1/storage/presigned-url/{object_name}/` | Get Presigned Url |
| POST | `/api/v1/storage/upload` | Upload File |
| POST | `/api/v1/storage/upload/` | Upload File |

### Student-Parents (3)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/student-parents/` | List Student Parent Links |
| POST | `/api/v1/student-parents/` | Create Student Parent Link |
| DELETE | `/api/v1/student-parents/` | Delete Student Parent Link |

### Student Subjects (3)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/student-subjects/` | List Student Subjects |
| POST | `/api/v1/student-subjects/` | Assign Subjects To Student |
| DELETE | `/api/v1/student-subjects/{subject_id}/` | Unassign Subject From Student |

### Students (12)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/students/` | List Students |
| POST | `/api/v1/students/` | Create Student |
| GET | `/api/v1/students/dashboard/` | Get Student Dashboard |
| GET | `/api/v1/students/me/` | Get My Student Profile |
| POST | `/api/v1/students/me/reenroll/` | Submit My Reenrollment |
| GET | `/api/v1/students/me/reenrollment/` | Get My Reenrollment |
| GET | `/api/v1/students/messaging-recipients/` | Get Student Messaging Recipients |
| GET | `/api/v1/students/{student_id}/` | Get Student |
| PATCH | `/api/v1/students/{student_id}/` | Update Student |
| PUT | `/api/v1/students/{student_id}/` | Update Student |
| DELETE | `/api/v1/students/{student_id}/` | Delete Student |
| GET | `/api/v1/students/{student_id}/enrollment/` | Get Student Enrollment |

### Subjects (13)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/subject-preferred-rooms/` | List Subject Preferred Rooms |
| POST | `/api/v1/subject-preferred-rooms/` | Create Subject Preferred Room |
| DELETE | `/api/v1/subject-preferred-rooms/{link_id}/` | Delete Subject Preferred Room |
| GET | `/api/v1/subjects/` | List Subjects |
| POST | `/api/v1/subjects/` | Create Subject |
| GET | `/api/v1/subjects/{subject_id}/` | Get Subject |
| PUT | `/api/v1/subjects/{subject_id}/` | Update Subject |
| DELETE | `/api/v1/subjects/{subject_id}/` | Delete Subject |
| GET | `/api/v1/subjects/{subject_id}/departments/` | Get Subject Departments |
| GET | `/api/v1/subjects/{subject_id}/levels/` | Get Subject Levels |
| POST | `/api/v1/subjects/{subject_id}/levels/{level_id}/` | Assign Subject To Level |
| DELETE | `/api/v1/subjects/{subject_id}/levels/{level_id}/` | Remove Subject From Level |
| GET | `/api/v1/subjects/{subject_id}/prerequisites/` | Get Subject Prerequisites |

### Surveys (11)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/surveys/` | List Surveys |
| POST | `/api/v1/surveys/` | Create Survey |
| GET | `/api/v1/surveys/response-counts/` | Get Survey Response Counts |
| PATCH | `/api/v1/surveys/{survey_id}/` | Update Survey |
| DELETE | `/api/v1/surveys/{survey_id}/` | Delete Survey |
| GET | `/api/v1/surveys/{survey_id}/questions/` | List Survey Questions |
| POST | `/api/v1/surveys/{survey_id}/questions/` | Add Survey Question |
| PUT | `/api/v1/surveys/{survey_id}/questions/{qid}/` | Update Survey Question |
| DELETE | `/api/v1/surveys/{survey_id}/questions/{qid}/` | Delete Survey Question |
| GET | `/api/v1/surveys/{survey_id}/results/` | Get Survey Results |
| POST | `/api/v1/surveys/{survey_id}/submit/` | Submit Survey Response |

### Teachers (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/teachers/` | List Teachers |
| POST | `/api/v1/teachers/` | Create Teacher Assignment |
| GET | `/api/v1/teachers/dashboard/` | Get Teacher Dashboard |
| PUT | `/api/v1/teachers/{assignment_id}/` | Update Teacher Assignment |
| DELETE | `/api/v1/teachers/{assignment_id}/` | Delete Teacher Assignment |
| GET | `/api/v1/teachers/{teacher_id}/schedule/` | Get Teacher Schedule |

### Teaching Units (UE) (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/teaching-units/` | List Teaching Units |
| POST | `/api/v1/teaching-units/` | Create Teaching Unit |
| GET | `/api/v1/teaching-units/validation-rules/` | Get Validation Rules |
| PUT | `/api/v1/teaching-units/validation-rules/` | Update Validation Rules |
| PATCH | `/api/v1/teaching-units/{unit_id}/` | Update Teaching Unit |

### Tenants (31)

| Méthode | Chemin | Résumé |
|---|---|---|
| POST | `/api/v1/tenants/` | Create Tenant |
| GET | `/api/v1/tenants/` | List Tenants |
| GET | `/api/v1/tenants/INFOS/` | Get Tenant Infos |
| GET | `/api/v1/tenants/by-domain/{domain}/` | Get Tenant By Domain |
| POST | `/api/v1/tenants/create-with-admin/` | Create Tenant With Admin |
| GET | `/api/v1/tenants/men-guinea/` | Get Men Guinea Settings |
| PATCH | `/api/v1/tenants/men-guinea/` | Update Men Guinea Settings |
| GET | `/api/v1/tenants/men-guinea/rapport/` | Get Men Guinea Rapport |
| PATCH | `/api/v1/tenants/onboarding/complete/` | Complete Onboarding |
| POST | `/api/v1/tenants/onboarding/levels/` | Setup Tenant Levels |
| POST | `/api/v1/tenants/onboarding/subjects/` | Setup Tenant Subjects |
| GET | `/api/v1/tenants/public/` | List Public Tenants |
| GET | `/api/v1/tenants/public/facets/` | Public Directory Facets |
| GET | `/api/v1/tenants/public/{slug}/` | Get Public Tenant By Slug |
| GET | `/api/v1/tenants/security-settings/` | Get Security Settings |
| PATCH | `/api/v1/tenants/security-settings/` | Update Security Settings |
| GET | `/api/v1/tenants/settings/` | Get Tenant Settings |
| PATCH | `/api/v1/tenants/settings/` | Update Tenant Settings |
| GET | `/api/v1/tenants/settings/academic-rules/` | Get Academic Rules |
| PUT | `/api/v1/tenants/settings/academic-rules/` | Update Academic Rules |
| GET | `/api/v1/tenants/slug/{slug}/` | Get Tenant By Slug |
| GET | `/api/v1/tenants/slug/{slug}/academic-years/current/` | Get Public Tenant Current Year |
| GET | `/api/v1/tenants/slug/{slug}/levels/` | Get Public Tenant Levels |
| GET | `/api/v1/tenants/super-admin/stats/` | Get Super Admin Tenant Stats |
| DELETE | `/api/v1/tenants/{tenant_id}/` | Delete Tenant |
| GET | `/api/v1/tenants/{tenant_id}/` | Get Tenant |
| PATCH | `/api/v1/tenants/{tenant_id}/` | Update Tenant |
| GET | `/api/v1/tenants/{tenant_id}/admins/` | List Tenant Admins |
| POST | `/api/v1/tenants/{tenant_id}/admins/{user_id}/reset-password/` | Reset Tenant Admin Password |
| POST | `/api/v1/tenants/{tenant_id}/create-admin/` | Create Tenant Admin User |
| PATCH | `/api/v1/tenants/{tenant_id}/toggle-status/` | Toggle Tenant Status |

### Public Pages (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/tenants/public/{tenant_slug}/nav/` | List Nav Pages Public |
| GET | `/api/v1/tenants/public/{tenant_slug}/pages/` | List Published Pages Public |
| GET | `/api/v1/tenants/public/{tenant_slug}/pages/{page_slug}/` | Get Published Page Public |
| POST | `/api/v1/tenants/public/{tenant_slug}/submit-form/` | Submit Public Form |

### Terms (5)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/terms/` | List Terms |
| POST | `/api/v1/terms/` | Create Term |
| GET | `/api/v1/terms/{term_id}/` | Get Term |
| PUT | `/api/v1/terms/{term_id}/` | Update Term |
| DELETE | `/api/v1/terms/{term_id}/` | Delete Term |

### Transcripts (Relevés de notes) (1)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/transcripts/{student_id}/` | Get Student Transcript |

### Users (20)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/users/` | List Users |
| POST | `/api/v1/users/` | Create User |
| POST | `/api/v1/users/convert/` | Convert To Account |
| GET | `/api/v1/users/me/` | Read Users Me |
| GET | `/api/v1/users/pending/` | List Pending Users |
| GET | `/api/v1/users/profiles/` | List User Profiles |
| PATCH | `/api/v1/users/profiles/{user_id}/` | Update User Profile |
| GET | `/api/v1/users/roles/` | List User Roles |
| POST | `/api/v1/users/roles/` | Assign Role Direct |
| DELETE | `/api/v1/users/roles/{role_id}/` | Remove Role Direct |
| GET | `/api/v1/users/{user_id}/` | Get User |
| PATCH | `/api/v1/users/{user_id}/` | Update User |
| DELETE | `/api/v1/users/{user_id}/` | Delete User |
| POST | `/api/v1/users/{user_id}/reset-password/` | Reset User Password |
| PUT | `/api/v1/users/{user_id}/roles/` | Update User Roles |
| POST | `/api/v1/users/{user_id}/roles/` | Assign Role |
| DELETE | `/api/v1/users/{user_id}/roles/{role}` | Remove Role |
| GET | `/api/v1/users/{user_id}/sessions/` | List User Sessions |
| DELETE | `/api/v1/users/{user_id}/sessions/{session_id}/` | Revoke User Session |
| PATCH | `/api/v1/users/{user_id}/toggle-status/` | Toggle User Status |

### Webhooks (6)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/webhooks/` | List Webhooks |
| POST | `/api/v1/webhooks/` | Create Webhook |
| GET | `/api/v1/webhooks/events/` | List Available Events |
| PATCH | `/api/v1/webhooks/{webhook_id}/` | Update Webhook |
| DELETE | `/api/v1/webhooks/{webhook_id}/` | Delete Webhook |
| POST | `/api/v1/webhooks/{webhook_id}/test/` | Test Webhook |

### WhatsApp (4)

| Méthode | Chemin | Résumé |
|---|---|---|
| GET | `/api/v1/whatsapp/webhook` | Whatsapp Webhook Verify |
| POST | `/api/v1/whatsapp/webhook` | Whatsapp Webhook Receive |
| GET | `/api/v1/whatsapp/webhook/` | Whatsapp Webhook Verify |
| POST | `/api/v1/whatsapp/webhook/` | Whatsapp Webhook Receive |

## Regénérer

```bash
# depuis une copie de backend/ à jour, dans une image contenant les dépendances de l'API,
# sans réseau (--network none) et avec des valeurs factices pour la configuration :
DEBUG=true python -c 'import json; from app.main import app; print(json.dumps(app.openapi()))' > openapi.json
```
