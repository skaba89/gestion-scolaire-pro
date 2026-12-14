#!/usr/bin/env python3
"""Jeu de données de la démonstration : six établissements guinéens ENTIÈREMENT FICTIFS.

Primaire, collège, lycée, université, centre de formation et groupe scolaire, avec classes, emplois du temps,
familles, notes, présences, factures et paiements. Les dates suivent le jour du chargement.

Base dédiée à la démonstration UNIQUEMENT. Le script refuse de continuer si :
- DEMO_SEED_ALLOW n'est pas « 1 » ;
- la base contient un établissement qui n'est pas de démonstration (identifiant hors ``demo-``), ou un compte de
  plateforme autre que celui de la démonstration ;
- le rôle de connexion est soumis à la RLS : il pourrait ne pas voir une vraie école.

Aucun message réel ne peut partir : adresses en ``.example`` (domaine réservé), numéros en +224 000.
Les mots de passe sont tirés à chaque chargement et écrits dans DEMO_CREDENTIALS_FILE (droits 600), jamais affichés.

    cd backend && DEMO_SEED_ALLOW=1 DEMO_CREDENTIALS_FILE=/chemin/comptes.json \\
        python -m scripts.seed_demo_presentation [--reset] [--today 2026-12-26]

``--reset`` efface les données de démonstration puis les recharge : à lancer avant chaque présentation.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import insert, text  # noqa: E402

PREFIX = "demo-"
PLATFORM_EMAIL = "plateforme@demo.example"
PHONE = "+224 000 00 {:02d} {:02d}"

PRIMARY = ["Français", "Mathématiques", "Sciences d'observation", "Histoire", "Géographie", "Éducation civique", "Dessin"]
MIDDLE = ["Français", "Mathématiques", "Anglais", "Physique-Chimie", "Biologie", "Histoire-Géographie", "Éducation civique"]
HIGH = ["Français", "Mathématiques", "Anglais", "Physique", "Chimie", "Biologie", "Philosophie"]
UNIVERSITY = ["Algorithmique", "Base de données", "Réseaux", "Analyse", "Anglais technique", "Gestion de projet"]
TRAINING = ["Atelier pratique", "Technologie", "Sécurité au travail", "Entrepreneuriat", "Communication"]

# (cycle, matières, élèves par classe, inscription, tranche) — montants en GNF, inventés pour la démonstration.
PARTS = {
    "primary": ("Primaire", PRIMARY, 12, 150_000, 600_000),
    "middle": ("Collège", MIDDLE, 14, 200_000, 750_000),
    "high": ("Lycée", HIGH, 14, 250_000, 900_000),
    "university": ("Université", UNIVERSITY, 16, 500_000, 2_000_000),
    "training": ("Centre de formation", TRAINING, 12, 300_000, 1_200_000),
}
# Le groupe scolaire est l'établissement principal de la présentation : le plus rempli, tous les rôles.
SCHOOLS = [
    ("demo-groupe-scolaire", "Groupe scolaire Les Flamboyants (démo)", "mixed", "Conakry", ["primary", "middle", "high"]),
    ("demo-primaire", "École primaire Les Manguiers (démo)", "primary", "Kindia", ["primary"]),
    ("demo-college", "Collège Le Fouta (démo)", "middle", "Labé", ["middle"]),
    ("demo-lycee", "Lycée Le Milo (démo)", "high", "Kankan", ["high"]),
    ("demo-universite", "Université Les Palmiers (démo)", "university", "Conakry", ["university"]),
    ("demo-formation", "Centre de formation Le Niger (démo)", "training", "Faranah", ["training"]),
]
GIRLS = ["Aïssatou", "Mariama", "Fatoumata", "Kadiatou", "Hawa", "Aminata", "Djénabou", "Fanta", "Oumou", "Binta", "Saran", "Néné"]
BOYS = ["Mamadou", "Ibrahima", "Alpha", "Ousmane", "Sékou", "Abdoulaye", "Thierno", "Lansana", "Moussa", "Boubacar", "Facinet", "Kémo"]
LAST = ["Diallo", "Camara", "Bah", "Barry", "Condé", "Sylla", "Keïta", "Touré", "Soumah", "Baldé", "Kourouma", "Traoré"]
STAFF = [("admin", "TENANT_ADMIN"), ("direction", "DIRECTOR"), ("secretariat", "SECRETARY"), ("comptable", "ACCOUNTANT")]


def refusal(db) -> str | None:
    """Raison de ne pas toucher à cette base, ou None. Contrôles en lecture seule."""
    if os.environ.get("DEMO_SEED_ALLOW") != "1":
        return "DEMO_SEED_ALLOW=1 requis (base de démonstration uniquement)."
    if db.bind.dialect.name != "postgresql":
        return "PostgreSQL requis."
    if not db.execute(text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")).scalar():
        return "ce rôle est soumis à la RLS et pourrait ne pas voir une vraie école : utiliser le rôle propriétaire."
    if db.execute(text("SELECT count(*) FROM tenants WHERE slug NOT LIKE :p"), {"p": PREFIX + "%"}).scalar():
        return "cette base contient un établissement qui n'est pas de démonstration."
    if db.execute(text("SELECT count(*) FROM users WHERE tenant_id IS NULL AND email <> :e"), {"e": PLATFORM_EMAIL}).scalar():
        return "cette base contient un compte de plateforme qui n'est pas de démonstration."
    return None


def erase(db) -> None:
    """Vide les tables d'établissement, une fois ``refusal`` passé. Le catalogue des formules reste en place."""
    tables = db.execute(text(
        "SELECT DISTINCT quote_ident(c.table_name) FROM information_schema.columns c JOIN information_schema.tables t "
        "USING (table_schema, table_name) WHERE c.table_schema = 'public' AND c.column_name = 'tenant_id' "
        "AND t.table_type = 'BASE TABLE'")).scalars().all()
    db.execute(text(f"TRUNCATE tenants, users, {', '.join(sorted(set(tables) - {'users', 'tenants'}))} CASCADE"))


class Loader:
    def __init__(self, db, today: date):
        from app.core.config import settings

        self.db, self.today, self.mfa = db, today, settings.ENFORCE_MFA
        self.rng = random.Random(2026)  # mêmes données à chaque chargement
        self.people = 0
        start = today.year if today.month >= 9 else today.year - 1
        self.start, self.end = date(start, 9, 15), date(start + 1, 6, 30)
        self.year_name = f"{start}-{start + 1}"
        days = (today - timedelta(days=n) for n in range(1, 45))
        self.school_days = [d for d in days if d.weekday() < 5 and d >= self.start][:20]

    def person(self) -> tuple[str, str, str]:
        """Prénom, sexe, numéro non attribuable."""
        self.people += 1
        girl = self.rng.random() < 0.5
        return (self.rng.choice(GIRLS if girl else BOYS), "FEMALE" if girl else "MALE",
                PHONE.format(self.people // 100 % 100, self.people % 100))

    def user(self, tenant, role, first, last, phone=None, email=None, credentials=None, label=None):
        """Compte du personnel ou d'une famille. Sans ``credentials``, il n'a pas de mot de passe : connexion impossible."""
        from app.core.security import PRIVILEGED_ROLES, get_password_hash
        from app.models.user import User
        from app.models.user_role import UserRole

        slug = tenant.slug if tenant else "plateforme"
        email = email or f"compte{self.people:05d}.{slug}@demo.example"
        user = User(tenant_id=tenant.id if tenant else None, email=email, username=email, first_name=first, last_name=last,
                    phone=phone, is_active=True, is_verified=True, must_change_password=False, is_superuser=role == "SUPER_ADMIN")
        self.db.add(user)
        self.db.flush()
        self.db.add(UserRole(tenant_id=user.tenant_id, user_id=user.id, role=role))
        if credentials is not None:
            password = f"Demo-{secrets.token_urlsafe(9)}!7a"
            user.password_hash = get_password_hash(password)
            entry = {"role": role, "nom": f"{first} {last}", "email": email, "mot_de_passe": password}
            if self.mfa and role in PRIVILEGED_ROLES:
                import pyotp

                secret = pyotp.random_base32()
                user.mfa_enabled = True
                self.db.flush()
                self.db.execute(text("INSERT INTO mfa_totp_secrets (id, user_id, secret, verified, created_at) "
                                     "VALUES (gen_random_uuid(), :u, :s, TRUE, now())"), {"u": user.id, "s": secret})
                entry["cle_double_authentification"] = secret
            credentials[label] = entry
        return user

    def school(self, slug, name, kind, city, parts) -> dict:
        from app.core.guinea_presets import guinea_levels_for_type
        from app.models.academic_year import AcademicYear
        from app.models.associations import class_subjects, subject_levels
        from app.models.campus import Campus
        from app.models.classroom import Classroom
        from app.models.education_cycle import EducationCycle
        from app.models.level import Level
        from app.models.room import Room
        from app.models.subject import Subject
        from app.models.tenant import Tenant
        from app.models.term import Term
        from app.services.education_modules import initialize_new_tenant

        db, main = self.db, slug == SCHOOLS[0][0]
        credentials: dict = {}
        tenant = Tenant(name=name, slug=slug, type=kind, country="GN", currency="GNF", city=city, region=city, is_active=True,
                        email=f"contact.{slug}@demo.example", phone=PHONE.format(0, 0), director_name="Direction (démo)",
                        subscription_plan="enterprise", subscription_status="active", settings={"onboarding_completed": True})
        db.add(tenant)
        db.flush()
        staff = {label: self.user(tenant, role, self.person()[0], self.rng.choice(LAST), email=f"{label}.{slug}@demo.example",
                                  credentials=credentials, label=label) for label, role in STAFF}
        sole_cycle = initialize_new_tenant(db, tenant, str(staff["admin"].id))

        campus = Campus(tenant_id=tenant.id, name="Campus principal", is_main=True)
        year = AcademicYear(tenant_id=tenant.id, name=self.year_name, code=self.year_name, start_date=self.start,
                            end_date=self.end, is_current=True)
        db.add_all([campus, year])
        db.flush()
        y = self.start.year
        bounds = ([("Semestre 1", self.start, date(y + 1, 1, 31)), ("Semestre 2", date(y + 1, 2, 1), self.end)]
                  if kind == "university" else
                  [("1er trimestre", self.start, date(y, 12, 31)), ("2e trimestre", date(y + 1, 1, 1), date(y + 1, 3, 31)),
                   ("3e trimestre", date(y + 1, 4, 1), self.end)])
        terms = [Term(tenant_id=tenant.id, academic_year_id=year.id, name=n, start_date=a, end_date=b, sequence_number=i,
                      is_active=a <= self.today <= b) for i, (n, a, b) in enumerate(bounds, 1)]
        db.add_all(terms)
        db.flush()
        term = next((t for t in terms if t.is_active), terms[0])

        classes = []  # (classe, partie, [(matière, enseignant)])
        order = 0
        for position, part in enumerate(parts, 1):
            label, subject_names, _, _, _ = PARTS[part]
            cycle = sole_cycle
            if cycle is None:
                cycle = EducationCycle(tenant_id=tenant.id, code=part.upper(), name=label, institution_type=part,
                                       period_type="TRIMESTER", order_index=position)
                db.add(cycle)
                db.flush()
            taught = []
            for index, subject_name in enumerate(subject_names):
                subject = Subject(tenant_id=tenant.id, name=subject_name if len(parts) == 1 else f"{subject_name} ({label})",
                                  code=f"{part[:3]}-{index + 1:02d}".upper(), coefficient=3.0 if index < 2 else 1.0,
                                  ects=5 if part == "university" else 0)
                db.add(subject)
                first, _, phone = self.person()
                login = {"email": f"enseignant.{slug}@demo.example", "credentials": credentials,
                         "label": "enseignant"} if position == 1 and index == 1 else {}
                taught.append((subject, self.user(tenant, "TEACHER", first, self.rng.choice(LAST), phone, **login)))
            db.flush()
            for level_name in guinea_levels_for_type(part):
                order += 1
                level = Level(tenant_id=tenant.id, name=level_name, code=level_name[:10].upper(), order_index=order, cycle_id=cycle.id)
                room = Room(tenant_id=tenant.id, name=f"Salle {order:02d}", capacity=40, campus_id=campus.id)
                db.add_all([level, room])
                db.flush()
                group = Classroom(tenant_id=tenant.id, name=f"{level_name} A", capacity=40, level_id=level.id,
                                  campus_id=campus.id, academic_year_id=year.id, main_room_id=room.id)
                db.add(group)
                db.flush()
                db.execute(insert(subject_levels), [{"tenant_id": tenant.id, "subject_id": s.id, "level_id": level.id} for s, _ in taught])
                db.execute(insert(class_subjects), [{"tenant_id": tenant.id, "class_id": group.id, "subject_id": s.id,
                                                     "academic_year_id": year.id, "coefficient": s.coefficient} for s, _ in taught])
                db.execute(text("INSERT INTO teacher_assignments (id, tenant_id, user_id, subject_id, classroom_id, academic_year_id) "
                                "VALUES (gen_random_uuid(), :t, :u, :s, :c, :y)"),
                           [{"t": tenant.id, "u": u.id, "s": s.id, "c": group.id, "y": year.id} for s, u in taught])
                classes.append((group, part, taught))
        self.timetable(tenant, classes)
        pupils = self.families(tenant, year, classes, credentials)
        self.results(tenant, year, term, pupils)
        self.finance(tenant, pupils)
        self.life(tenant, year, staff, classes, admissions=4 if main else 2)
        db.flush()
        return {"etablissement": name, "slug": slug, "type": kind, "comptes": credentials}

    def timetable(self, tenant, classes):
        """Quatre cours par jour. Le décalage par classe évite qu'un enseignant ait deux classes à la même heure."""
        from app.models.schedule import ScheduleSlot

        rows, position = [], {}
        for group, part, taught in classes:
            shift = position[part] = position.get(part, -1) + 1
            for day in range(1, 6):
                for hour in range(4):
                    subject, teacher = taught[((day - 1) * 4 + hour + shift) % len(taught)]
                    rows.append({"tenant_id": tenant.id, "class_id": group.id, "subject_id": subject.id, "teacher_id": teacher.id,
                                 "day_of_week": day, "start_time": time(8 + hour), "end_time": time(9 + hour),
                                 "room_id": group.main_room_id})
        self.db.execute(insert(ScheduleSlot), rows)

    def families(self, tenant, year, classes, credentials):
        """Élèves et parents. La première famille réunit des enfants de classes différentes : compte parent de la démonstration."""
        from app.models.enrollment import Enrollment
        from app.models.parent_student import ParentStudent
        from app.models.student import Gender, Student

        db, pupils = self.db, []
        seats = [(group, part, taught) for group, part, taught in classes for _ in range(PARTS[part][2])]
        # Un enfant par classe à tour de rôle : les fratries se répartissent entre les classes.
        seats.sort(key=lambda seat: (self.rng.random()))
        first_family = [next(s for s in seats if s[0] is classes[i][0]) for i in (0, len(classes) // 2)]
        for seat in first_family:
            seats.remove(seat)
        seats = first_family + seats
        number = 0
        while seats:
            size = 2 if number == 0 else min(len(seats), self.rng.choice([1, 1, 1, 2, 2, 3]))
            last = self.rng.choice(LAST)
            first, gender, phone = self.person()
            demo = {"email": f"parent.{tenant.slug}@demo.example", "credentials": credentials, "label": "parent"} if number == 0 else {}
            parent = self.user(tenant, "PARENT", first, last, phone, **demo)
            for _ in range(size):
                group, part, taught = seats.pop(0)
                number += 1
                child, sex, _ = self.person()
                age = {"primary": 8, "middle": 13, "high": 16, "university": 20, "training": 19}[part]
                student = Student(tenant_id=tenant.id, registration_number=f"DEMO-{tenant.slug[5:8].upper()}-{number:04d}",
                                  first_name=child, last_name=last, gender=Gender(sex), city=tenant.city,
                                  date_of_birth=date(self.start.year - age, self.rng.randint(1, 12), self.rng.randint(1, 28)),
                                  level=group.name[:-2], class_name=group.name, academic_year=year.name,
                                  parent_name=f"{first} {last}", parent_phone=phone, parent_email=parent.email)
                if number == 1:
                    account = self.user(tenant, "STUDENT", child, last, email=f"eleve.{tenant.slug}@demo.example",
                                        credentials=credentials, label="eleve")
                    student.user_id, student.email = account.id, account.email
                db.add(student)
                db.flush()
                db.add_all([Enrollment(tenant_id=tenant.id, student_id=student.id, class_id=group.id, academic_year_id=year.id,
                                       enrollment_date=self.start, status="ACTIVE"),
                            ParentStudent(tenant_id=tenant.id, parent_id=parent.id, student_id=student.id, is_primary=True,
                                          relation_type="MOTHER" if gender == "FEMALE" else "FATHER")])
                pupils.append((student, group, part, taught))
        return pupils

    def results(self, tenant, year, term, pupils):
        from app.models.assessment import Assessment
        from app.models.attendance import Attendance
        from app.models.grade import Grade

        db, rng, grades, presences, exams = self.db, self.rng, [], [], {}
        past = max((self.today - self.start).days, 2)
        for student, group, _, taught in pupils:
            if group.id not in exams:
                exams[group.id] = []
                for subject, _ in taught:
                    for title, kind, weight, share in (("Devoir surveillé", "QUIZ", 1.0, 0.4), ("Composition", "EXAM", 2.0, 0.85)):
                        day = max(self.start + timedelta(days=int(past * share)), term.start_date)
                        exam = Assessment(tenant_id=tenant.id, name=f"{title} — {subject.name}", max_score=20.0, weight=weight,
                                          date=datetime.combine(day, time(8)), assessment_type=kind, subject_id=subject.id,
                                          academic_year_id=year.id, term_id=term.id, class_id=group.id)
                        db.add(exam)
                        exams[group.id].append((exam, subject))
                db.flush()
            strength = rng.gauss(12.5, 2.5)
            for exam, subject in exams[group.id]:
                score = min(20.0, max(2.0, round((strength + rng.gauss(0, 2)) * 4) / 4))
                grades.append({"tenant_id": tenant.id, "student_id": student.id, "assessment_id": exam.id, "subject_id": subject.id,
                               "academic_year_id": year.id, "score": score, "max_score": 20.0, "coefficient": exam.weight})
            careless = rng.random() < 0.08
            for day in self.school_days:
                status = rng.choices(["PRESENT", "ABSENT", "LATE", "EXCUSED"], [70, 20, 8, 2] if careless else [95, 2, 2, 1])[0]
                presences.append({"tenant_id": tenant.id, "student_id": student.id, "classroom_id": group.id, "date": day,
                                  "status": status, "reason": "Rendez-vous médical" if status == "EXCUSED" else None})
        db.execute(insert(Grade), grades)
        if presences:
            db.execute(insert(Attendance), presences)

    def finance(self, tenant, pupils):
        """Inscription et trois tranches. Les versements soldent les factures dans l'ordre : aucun solde incohérent."""
        from app.models.payment import Invoice, InvoiceStatus, Payment, PaymentMethod, PaymentStatus

        db, rng, y = self.db, self.rng, self.start.year
        short, receipts, count, fees = str(tenant.id).replace("-", "")[:6], {}, 0, set()
        for rank, (student, _, part, _) in enumerate(pupils):
            _, _, _, entry, share = PARTS[part]
            lines = [("Frais d'inscription", entry, date(y, 9, 30)), ("1re tranche", share, date(y, 10, 31)),
                     ("2e tranche", share, date(y, 12, 10)), ("3e tranche", share, date(y + 1, 2, 28))]
            fees |= {(f"{label} — {PARTS[part][0]}", amount) for label, amount, _ in lines}
            # Famille de la démonstration : la 2e tranche n'est réglée qu'à moitié, à encaisser en direct.
            habit = "moitié" if rank < 2 else rng.choices(["à jour", "moitié", "retard"], [70, 18, 12])[0]
            for label, amount, due in lines:
                count += 1
                if due > self.today or (habit == "retard" and label != "Frais d'inscription"):
                    paid = 0
                elif habit == "moitié" and label == "2e tranche":
                    paid = amount // 2
                else:
                    paid = amount
                issued = min(max(self.start, due - timedelta(days=30)), max(self.today, self.start))
                status = InvoiceStatus.PAID if paid == amount else InvoiceStatus.PARTIAL if paid else InvoiceStatus.PENDING
                invoice = Invoice(tenant_id=tenant.id, student_id=student.id, invoice_number=f"FAC-{y}-{count:05d}-{short}",
                                  issue_date=issued, due_date=due, subtotal=amount, total_amount=amount, paid_amount=paid,
                                  created_at=datetime.combine(issued, time(8)), currency="GNF", status=status, description=f"{label} {self.year_name}",
                                  items=[{"description": label, "quantity": 1, "unit_price": amount, "amount": amount}])
                db.add(invoice)
                if not paid:
                    continue
                db.flush()
                day = min(due - timedelta(days=rng.randint(0, 12)), self.today)
                receipts[day.year] = receipts.get(day.year, 0) + 1
                method = rng.choices([PaymentMethod.CASH, PaymentMethod.MOBILE_MONEY, PaymentMethod.BANK_TRANSFER], [55, 35, 10])[0]
                db.add(Payment(tenant_id=tenant.id, student_id=student.id, invoice_id=invoice.id, amount=paid, currency="GNF",
                               payment_date=day, created_at=datetime.combine(day, time(10)), payment_method=method, status=PaymentStatus.COMPLETED,
                               reference=f"REC-{day.year}-{receipts[day.year]:05d}-{short}", notes="Paiement fictif (démonstration)"))
        # Le prochain reçu émis pendant la démonstration continue la même numérotation.
        if receipts:  # aucun avant la rentrée
            db.execute(text("INSERT INTO payment_reference_counters (id, tenant_id, year, last_value, updated_at) "
                            "VALUES (gen_random_uuid(), :t, :y, :n, now())"),
                       [{"t": tenant.id, "y": year, "n": n} for year, n in receipts.items()])
        db.execute(text("INSERT INTO fees (id, tenant_id, name, amount) VALUES (gen_random_uuid(), :t, :n, :a)"),
                   [{"t": tenant.id, "n": n, "a": a} for n, a in sorted(fees)])

    def life(self, tenant, year, staff, classes, admissions):
        """Devoirs, annonces, agenda et candidatures à traiter en direct."""
        from app.models.admission import AdmissionApplication, AdmissionStatus
        from app.models.school_event import SchoolEvent

        db = self.db
        db.execute(text("INSERT INTO homework (id, tenant_id, teacher_id, subject_id, classroom_id, title, description, due_date, status) "
                        "VALUES (gen_random_uuid(), :t, :u, :s, :c, :n, 'Exercices 1 à 5, à rendre sur feuille.', :d, 'PUBLISHED')"),
                   [{"t": tenant.id, "u": teacher.id, "s": subject.id, "c": group.id, "n": f"{subject.name} : exercices",
                     "d": self.today + timedelta(days=5 + i)} for group, _, taught in classes for i, (subject, teacher) in enumerate(taught[:2])])
        for title, content, roles in (
            ("Réunion parents-enseignants", "La réunion se tiendra dans la grande salle. Votre présence est importante.", ["PARENT", "TEACHER"]),
            ("Rappel des horaires", "Les cours commencent à 8 h. Merci d'arriver dix minutes avant.", ["STUDENT", "PARENT"]),
        ):
            db.execute(text("INSERT INTO announcements (id, tenant_id, author_id, title, content, target_roles, pinned, published_at) "
                            "VALUES (gen_random_uuid(), :t, :a, :n, :c, CAST(:r AS jsonb), false, now())"),
                       {"t": tenant.id, "a": staff["direction"].id, "n": title, "c": content, "r": json.dumps(roles)})
        for title, kind, ahead in (("Réunion parents-enseignants", "MEETING", 10), ("Journée culturelle", "CULTURAL", 24)):
            day = datetime.combine(self.today + timedelta(days=ahead), time(9))
            db.add(SchoolEvent(tenant_id=tenant.id, title=title, start_date=day, end_date=day + timedelta(hours=3),
                               location="Grande salle", event_type=kind))
        for i in range(admissions):
            first, gender, phone = self.person()
            last = self.rng.choice(LAST)
            group = classes[i % len(classes)][0]
            db.add(AdmissionApplication(
                tenant_id=tenant.id, academic_year_id=year.id, level_id=group.level_id, student_first_name=first, student_last_name=last,
                student_gender=gender, student_date_of_birth=datetime(self.start.year - 10, 3, 12), parent_first_name="Famille",
                parent_last_name=last, parent_email=f"candidature{i + 1}.{tenant.slug}@demo.example", parent_phone=phone,
                status=AdmissionStatus.SUBMITTED, submitted_at=datetime.combine(self.today, time(8))))


def load(db, today: date) -> dict:
    """Charge tout dans la transaction en cours, sans la valider."""
    loader, platform = Loader(db, today), {}
    loader.user(None, "SUPER_ADMIN", "Équipe", "Plateforme", email=PLATFORM_EMAIL, credentials=platform, label="plateforme")
    return {"avertissement": "Données fictives. Ne pas publier ce fichier.", "date_de_reference": today.isoformat(),
            "plateforme": platform["plateforme"], "etablissements": [loader.school(*school) for school in SCHOOLS]}


def _write_private(path: Path, content: dict) -> None:
    path.unlink(missing_ok=True)  # un ancien fichier aux droits plus larges ne doit pas être réutilisé
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        json.dump(content, handle, indent=2, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Charge les données fictives de la démonstration.")
    parser.add_argument("--reset", action="store_true", help="effacer les données de démonstration avant de recharger")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(), help="date de référence (AAAA-MM-JJ)")
    args = parser.parse_args(argv)
    out = os.environ.get("DEMO_CREDENTIALS_FILE", "").strip()
    if not out:
        print("DEMO_CREDENTIALS_FILE manquant.", file=sys.stderr)
        return 2

    from app.core.database import SessionLocal, engine

    engine.echo = False  # en DEBUG, le journal SQL écrirait les clés de double authentification
    with SessionLocal() as db:
        if reason := refusal(db):
            print(f"Refus : {reason}", file=sys.stderr)
            return 2
        if args.reset:
            erase(db)
        elif db.execute(text("SELECT count(*) FROM tenants")).scalar():
            print("Refus : démonstration déjà chargée. Utiliser --reset pour repartir de zéro.", file=sys.stderr)
            return 2
        credentials = load(db, args.today)
        _write_private(Path(out), credentials)
        db.commit()
        counts = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar()
                  for t in ("tenants", "classes", "students", "grades", "attendance", "invoices", "payments")}
    print("Démonstration prête : " + ", ".join(f"{n} {t}" for t, n in counts.items()) + f". Comptes dans {out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
