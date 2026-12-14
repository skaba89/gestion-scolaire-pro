"""Données d'accueil : « ce qu'il faut traiter aujourd'hui » pour l'administration et l'enseignant.

Les indicateurs sont bornés au périmètre du compte (cycles, département) par les mêmes briques que
les autres routes ``/analytics`` ; ceux de l'enseignant à ses classes et à ses matières. Aucune
valeur n'est inventée : une donnée qui ne peut pas être mesurée vaut ``None``, jamais 0.

« Aujourd'hui » et l'heure sont ceux du serveur (UTC, heure de la Guinée). Le jour de la semaine
suit l'emploi du temps : 1 = lundi … 7 = dimanche.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.cycle_scope import class_scope_and, student_scope_and

# Une classe est « à surveiller », un élève « à suivre », sous ces seuils.
MIN_ATTENDANCE_RATE = 85
PASSING_AVERAGE = 10
MAX_ABSENCES = 3
WINDOW_DAYS = 30
OVERDUE_DAYS = 30
LIST_LIMIT = 5

# Inscription retenue : ACTIVE de l'année en cours, ou toute inscription ACTIVE s'il n'y a pas
# d'année en cours (même règle que le périmètre par cycle).
_MEMBERS = """
    SELECT DISTINCT e.class_id, e.student_id
    FROM enrollments e
    WHERE e.tenant_id = :tenant_id AND e.class_id IS NOT NULL AND UPPER(e.status) = 'ACTIVE'
      AND (e.academic_year_id IN (SELECT ay.id FROM academic_years ay
                                  WHERE ay.tenant_id = :tenant_id AND ay.is_current = TRUE)
           OR NOT EXISTS (SELECT 1 FROM academic_years ay
                          WHERE ay.tenant_id = :tenant_id AND ay.is_current = TRUE))
"""

# Notes de l'année en cours (ou toutes s'il n'y a pas d'année en cours, ou si la note n'en porte pas).
_CURRENT_GRADE = """
    g.max_score > 0
    AND (g.academic_year_id IS NULL
         OR g.academic_year_id IN (SELECT ay.id FROM academic_years ay
                                   WHERE ay.tenant_id = :tenant_id AND ay.is_current = TRUE)
         OR NOT EXISTS (SELECT 1 FROM academic_years ay
                        WHERE ay.tenant_id = :tenant_id AND ay.is_current = TRUE))
"""

# Couples classe/matière de l'enseignant : affectation OU créneau (règle de ``teacher_scope``).
_TAUGHT = """
    SELECT classroom_id AS class_id, subject_id FROM teacher_assignments
    WHERE tenant_id = :tenant_id AND user_id = :teacher_id AND classroom_id IS NOT NULL
    UNION
    SELECT class_id, subject_id FROM schedule
    WHERE tenant_id = :tenant_id AND teacher_id = :teacher_id
"""


def _clock(now: Optional[datetime]) -> dict:
    now = now or datetime.now(timezone.utc)
    return {
        "today": now.date(), "now": now.time().replace(tzinfo=None), "weekday": now.isoweekday(),
        "since": now.date() - timedelta(days=WINDOW_DAYS),
    }


def _rate(part, total) -> Optional[float]:
    return round(float(part or 0) / total * 100, 1) if total else None


def admin_home(db: Session, *, tenant_id: str, user: dict, now: Optional[datetime] = None) -> dict:
    clock = _clock(now)
    base = {"tenant_id": tenant_id}
    inv_scope, inv_binds = student_scope_and(db, tenant_id, user, "i.student_id", tag="hmi")
    pay_scope, pay_binds = student_scope_and(db, tenant_id, user, "p.student_id", tag="hmp")
    att_scope, att_binds = student_scope_and(db, tenant_id, user, "a.student_id", tag="hma")
    cls_scope, cls_binds = class_scope_and(db, tenant_id, user, "c.id", tag="hmc")

    finance = db.execute(text(f"""
        SELECT COALESCE(SUM(i.total_amount), 0) AS invoiced,
               COALESCE(SUM(i.paid_amount), 0) AS collected,
               COALESCE(SUM(GREATEST(i.total_amount - COALESCE(i.paid_amount, 0), 0)), 0) AS outstanding,
               COUNT(*) FILTER (WHERE i.due_date < :overdue_before
                                  AND i.total_amount > COALESCE(i.paid_amount, 0)) AS overdue_count,
               COALESCE(SUM(i.total_amount - COALESCE(i.paid_amount, 0))
                        FILTER (WHERE i.due_date < :overdue_before
                                  AND i.total_amount > COALESCE(i.paid_amount, 0)), 0) AS overdue_amount
        FROM invoices i
        WHERE i.tenant_id = :tenant_id AND i.status NOT IN ('CANCELLED', 'DRAFT'){inv_scope}
    """).bindparams(*inv_binds), {
        **base, "overdue_before": clock["today"] - timedelta(days=OVERDUE_DAYS),
    }).one()

    # Quatre derniers mois, mois sans encaissement compris.
    months = db.execute(text(f"""
        SELECT TO_CHAR(m.month, 'YYYY-MM') AS month, COALESCE(SUM(p.amount), 0) AS amount
        FROM generate_series(DATE_TRUNC('month', CAST(:today AS date)) - INTERVAL '3 months',
                             DATE_TRUNC('month', CAST(:today AS date)), INTERVAL '1 month') AS m(month)
        LEFT JOIN payments p ON p.tenant_id = :tenant_id AND p.status = 'COMPLETED'
             AND p.payment_date >= m.month AND p.payment_date < m.month + INTERVAL '1 month'{pay_scope}
        GROUP BY m.month ORDER BY m.month
    """).bindparams(*pay_binds), {**base, "today": clock["today"]}).all()

    presence = db.execute(text(f"""
        SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE a.status = 'PRESENT') AS present
        FROM attendance a WHERE a.tenant_id = :tenant_id AND a.date = :today{att_scope}
    """).bindparams(*att_binds), {**base, "today": clock["today"]}).one()

    # Classes ayant eu un cours aujourd'hui, avec des élèves, et sans aucun appel enregistré. Un
    # appel sans classe (ancienne saisie) compte pour la classe où l'élève est inscrit.
    has_schedule = db.execute(text(
        "SELECT EXISTS (SELECT 1 FROM schedule WHERE tenant_id = :tenant_id)"), base).scalar()
    without_roll_call = db.execute(text(f"""
        WITH members AS ({_MEMBERS})
        SELECT c.id, c.name
        FROM classes c
        WHERE c.tenant_id = :tenant_id{cls_scope}
          AND EXISTS (SELECT 1 FROM schedule sh WHERE sh.tenant_id = :tenant_id AND sh.class_id = c.id
                      AND sh.day_of_week = :weekday AND sh.start_time <= :now)
          AND EXISTS (SELECT 1 FROM members m WHERE m.class_id = c.id)
          AND NOT EXISTS (SELECT 1 FROM attendance a
                          WHERE a.tenant_id = :tenant_id AND a.date = :today
                            AND (a.classroom_id = c.id OR (a.classroom_id IS NULL AND EXISTS (
                                 SELECT 1 FROM members m WHERE m.class_id = c.id AND m.student_id = a.student_id))))
        ORDER BY c.name
    """).bindparams(*cls_binds), {
        **base, "weekday": clock["weekday"], "now": clock["now"], "today": clock["today"],
    }).all() if has_schedule else None

    watched = db.execute(text(f"""
        WITH members AS ({_MEMBERS}),
        headcount AS (SELECT class_id, COUNT(*) AS students FROM members GROUP BY class_id),
        att AS (
            SELECT m.class_id, 100.0 * COUNT(*) FILTER (WHERE a.status = 'PRESENT') / COUNT(*) AS rate
            FROM members m
            JOIN attendance a ON a.student_id = m.student_id AND a.tenant_id = :tenant_id
                 AND a.date BETWEEN :since AND :today
            GROUP BY m.class_id),
        gr AS (
            SELECT m.class_id, AVG(g.score * 20.0 / g.max_score) AS average
            FROM members m
            JOIN grades g ON g.student_id = m.student_id AND g.tenant_id = :tenant_id AND {_CURRENT_GRADE}
            GROUP BY m.class_id)
        SELECT c.id, c.name, h.students, att.rate, gr.average
        FROM classes c
        JOIN headcount h ON h.class_id = c.id
        LEFT JOIN att ON att.class_id = c.id
        LEFT JOIN gr ON gr.class_id = c.id
        WHERE c.tenant_id = :tenant_id{cls_scope}
          AND (att.rate < :min_rate OR gr.average < :passing)
        ORDER BY att.rate ASC NULLS LAST, gr.average ASC NULLS LAST, c.name
        LIMIT :limit
    """).bindparams(*cls_binds), {
        **base, "since": clock["since"], "today": clock["today"],
        "min_rate": MIN_ATTENDANCE_RATE, "passing": PASSING_AVERAGE, "limit": LIST_LIMIT,
    }).all()

    return {
        "finance": {
            "invoiced": float(finance.invoiced), "collected": float(finance.collected),
            "outstanding": float(finance.outstanding),
            "overdueCount": finance.overdue_count, "overdueAmount": float(finance.overdue_amount),
            "overdueDays": OVERDUE_DAYS,
            "collectedByMonth": [{"month": row.month, "amount": float(row.amount)} for row in months],
        },
        "attendanceToday": _rate(presence.present, presence.total),
        "classesWithoutRollCall": None if without_roll_call is None else [
            {"id": str(row.id), "name": row.name} for row in without_roll_call],
        "classesToWatch": [{
            "id": str(row.id), "name": row.name, "students": row.students,
            "attendanceRate": None if row.rate is None else round(float(row.rate), 1),
            "average": None if row.average is None else round(float(row.average), 1),
        } for row in watched],
    }


def teacher_home(db: Session, *, tenant_id: str, teacher_id: str, now: Optional[datetime] = None) -> dict:
    """Cours du jour, copies à noter et élèves à suivre, pour les seules classes de l'enseignant."""
    clock = _clock(now)
    base = {"tenant_id": tenant_id, "teacher_id": teacher_id}

    lessons = db.execute(text("""
        SELECT sh.id, sh.class_id, sh.start_time, sh.end_time, s.name AS subject_name,
               c.name AS class_name, r.name AS room_name,
               EXISTS (SELECT 1 FROM attendance a
                       WHERE a.tenant_id = :tenant_id AND a.date = :today AND a.classroom_id = sh.class_id
                         AND (a.subject_id IS NULL OR a.subject_id = sh.subject_id)) AS roll_call_done
        FROM schedule sh
        JOIN classes c ON c.id = sh.class_id AND c.tenant_id = sh.tenant_id
        LEFT JOIN subjects s ON s.id = sh.subject_id AND s.tenant_id = sh.tenant_id
        LEFT JOIN rooms r ON r.id = sh.room_id AND r.tenant_id = sh.tenant_id
        WHERE sh.tenant_id = :tenant_id AND sh.teacher_id = :teacher_id AND sh.day_of_week = :weekday
        ORDER BY sh.start_time, c.name
    """), {**base, "today": clock["today"], "weekday": clock["weekday"]}).all()

    # Une évaluation sans classe n'a pas d'effectif attendu : elle n'est pas listée.
    grading = db.execute(text(f"""
        WITH members AS ({_MEMBERS}), taught AS ({_TAUGHT})
        SELECT a.id, a.name, c.name AS class_name, COUNT(m.student_id) AS expected,
               COUNT(m.student_id) FILTER (WHERE EXISTS (
                   SELECT 1 FROM grades g WHERE g.tenant_id = :tenant_id AND g.assessment_id = a.id
                     AND g.student_id = m.student_id)) AS graded
        FROM assessments a
        JOIN classes c ON c.id = a.class_id AND c.tenant_id = a.tenant_id
        JOIN members m ON m.class_id = a.class_id
        WHERE a.tenant_id = :tenant_id AND a.date < CAST(:today AS date) + 1
          AND (c.academic_year_id IS NULL OR a.academic_year_id IS NULL OR a.academic_year_id = c.academic_year_id)
          AND EXISTS (SELECT 1 FROM taught t WHERE t.class_id = a.class_id
                      AND (t.subject_id IS NULL OR t.subject_id = a.subject_id))
        GROUP BY a.id, a.name, a.date, c.name
        HAVING COUNT(m.student_id) > COUNT(m.student_id) FILTER (WHERE EXISTS (
                   SELECT 1 FROM grades g WHERE g.tenant_id = :tenant_id AND g.assessment_id = a.id
                     AND g.student_id = m.student_id))
        ORDER BY a.date, a.name
        LIMIT :limit
    """), {**base, "today": clock["today"], "limit": LIST_LIMIT}).all()

    # Moyenne limitée aux matières de l'enseignant dans la classe.
    follow = db.execute(text(f"""
        WITH members AS ({_MEMBERS}), taught AS ({_TAUGHT}),
        mine AS (SELECT DISTINCT m.student_id FROM members m JOIN taught t ON t.class_id = m.class_id),
        absences AS (
            SELECT a.student_id, COUNT(*) AS total FROM attendance a JOIN mine ON mine.student_id = a.student_id
            WHERE a.tenant_id = :tenant_id AND a.status = 'ABSENT' AND a.date BETWEEN :since AND :today
            GROUP BY a.student_id),
        averages AS (
            SELECT g.student_id, AVG(g.score * 20.0 / g.max_score) AS average
            FROM grades g
            LEFT JOIN assessments a ON a.id = g.assessment_id AND a.tenant_id = g.tenant_id
            WHERE g.tenant_id = :tenant_id AND {_CURRENT_GRADE}
              AND EXISTS (SELECT 1 FROM members m JOIN taught t ON t.class_id = m.class_id
                          WHERE m.student_id = g.student_id
                            AND (t.subject_id IS NULL OR t.subject_id = COALESCE(a.subject_id, g.subject_id)))
            GROUP BY g.student_id)
        SELECT s.id, s.first_name, s.last_name, COALESCE(absences.total, 0) AS absences, averages.average
        FROM mine
        JOIN students s ON s.id = mine.student_id AND s.tenant_id = :tenant_id
        LEFT JOIN absences ON absences.student_id = s.id
        LEFT JOIN averages ON averages.student_id = s.id
        WHERE absences.total >= :max_absences OR averages.average < :passing
        ORDER BY COALESCE(absences.total, 0) DESC, averages.average ASC NULLS LAST, s.last_name, s.first_name
        LIMIT :limit
    """), {
        **base, "since": clock["since"], "today": clock["today"], "max_absences": MAX_ABSENCES,
        "passing": PASSING_AVERAGE, "limit": LIST_LIMIT,
    }).all()

    def lesson_status(row) -> str:
        if row.roll_call_done:
            return "done"
        return "upcoming" if row.start_time > clock["now"] else "to_call"

    return {
        "lessonsToday": [{
            "id": str(row.id), "class_id": str(row.class_id),
            "start_time": row.start_time.strftime("%H:%M"), "end_time": row.end_time.strftime("%H:%M"),
            "subject": row.subject_name, "class_name": row.class_name, "room": row.room_name,
            "roll_call": lesson_status(row),
        } for row in lessons],
        "assessmentsToGrade": [{
            "id": str(row.id), "name": row.name, "class_name": row.class_name,
            "graded": row.graded, "expected": row.expected,
        } for row in grading],
        "studentsToFollow": [{
            "id": str(row.id), "first_name": row.first_name, "last_name": row.last_name,
            "absences": row.absences,
            "average": None if row.average is None else round(float(row.average), 1),
        } for row in follow],
    }
