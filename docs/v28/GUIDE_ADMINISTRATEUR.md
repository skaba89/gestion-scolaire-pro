# Guide administrateur d'établissement

> V28 du 2026-12-16. Les écrans cités sont ceux de `src/routes/AdminRoutes.tsx`, sous `/<établissement>/admin/…`. Les parcours marqués ✔ ont été joués pendant la démonstration V27, sur données fictives.

## 1. Premier accès ✔

1. Ouvrez le lien d'activation reçu par e-mail. Il mène à `/reset-password?token=…`.
2. Choisissez votre mot de passe.
3. Connectez-vous. La visite guidée s'ouvre.
4. Activez la double authentification depuis **Profil**, puis **Sécurité**. Elle peut être rendue obligatoire.

## 2. Mettre en place l'année ✔

1. **Années scolaires** (`academic-years`) : vérifiez l'année en cours, créée automatiquement à la création de l'établissement.
2. **Périodes** (`terms`) : créez les trimestres, ou les semestres pour le supérieur. *Attention : la liste des périodes mélange aujourd'hui les années ; choisissez la bonne année.*
3. **Niveaux** (`levels`), **Matières** (`subjects`) puis **Classes** (`classrooms`). Les niveaux du profil sont créés d'office.

## 3. Personnes

- **Élèves** (`students`) ✔ : créez la fiche. *Attention : si un champ obligatoire d'un autre onglet manque, le formulaire ne le signale pas encore.*
- **Inscriptions** (`enrollments`) ✔ : affectez l'élève à une classe pour l'année.
- **Enseignants** (`teachers`) ✔ : prénom et nom sont obligatoires. Un correctif du 16-12 (#811) rend le formulaire utilisable.
- **Utilisateurs** (`users`) : créez les comptes du secrétariat, de la comptabilité, de la direction, etc. Les droits dépendent du rôle.
- **Import** (`data-import`) : import en masse.

## 4. Vie de l'établissement

- **Emploi du temps** (`schedule`) ✔ en consultation.
- **Présences en direct** (`live-attendance`) : suivez l'appel des enseignants.
- **Bulletins** (`report-cards`) ✔ : générez les bulletins en PDF par classe et par période.
- **Annonces** (`announcements`) ✔ : visez une classe, un niveau ou un rôle. *En démonstration, aucun message réel n'est envoyé.*

## 5. Finances

La comptabilité fait l'essentiel : voir [GUIDE_COMPTABLE.md](GUIDE_COMPTABLE.md). L'administrateur suit les **Finances** (`finances`) et l'**abonnement** (`billing`).

## 6. Réglages et contrôle

- **Paramètres** (`settings`) : identité, logo et modules. Un module désactivé disparaît des menus, et le serveur refuse ses requêtes (403).
- **Journal d'audit** (`audit-logs`) : qui a fait quoi, et quand.
- **RGPD** (`rgpd`) : demandes d'export et d'effacement.
- **Qualité des données** (`data-quality`) : contrôles de cohérence.

## 7. En cas de problème

- Un écran indique « Cette page nécessite une connexion » : vous êtes hors ligne. Seul l'appel fonctionne sans réseau.
- Téléphone de double authentification perdu : contactez le support `[À COMPLÉTER]`.
