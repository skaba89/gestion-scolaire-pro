"""Analytics / KPI endpoints"""
from typing import Optional, List, Dict, Any
from datetime import date, datetime, timedelta, timezone
import logging
from uuid import UUID
import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, case, and_, text

from app.core.cycle_scope import class_scope_and, is_cycle_restricted, scoped_class_ids, student_scope_and
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_refs import ensure_refs_in_tenant
from app.core.tenant_resolution import resolve_current_tenant_id
from app.services.dashboard_home import admin_home

router = APIRouter()

# Même règle partout, celle de l'accueil (services/dashboard_home.py) : une facture annulée ou en brouillon
# n'est ni un produit ni une dette, et un versement partiel est bien de l'argent encaissé.
ISSUED_SQL = "status NOT IN ('CANCELLED', 'DRAFT')"
REMAINING_SQL = (
    "CASE WHEN total_amount > COALESCE(paid_amount, 0) THEN total_amount - COALESCE(paid_amount, 0) ELSE 0 END")
logger = logging.getLogger(__name__)


# ─── helpers ─────────────────────────────────────────────────────────────────

def _checked_period(start_date: Optional[date], end_date: Optional[date]) -> None:
    """Période inversée = erreur de saisie (422), jamais des indicateurs à zéro (FINAL99 V2)."""
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="La date de début doit précéder la date de fin.")


def _resolve_academic_year(db: Session, tenant_id: str, ay_id: Optional[str]) -> Optional[str]:
    if not ay_id or ay_id == "current":
        sql = text("SELECT id FROM academic_years WHERE tenant_id = :tenant_id AND is_current = true LIMIT 1")
        row = db.execute(sql, {"tenant_id": tenant_id}).fetchone()
        return str(row.id) if row else None
    return ay_id


def _teacher_count_sql(db: Session, tenant_id: str, user: dict, *, tag: str):
    """Requête « nombre d'enseignants ». Compte non restreint : rôles TEACHER de l'établissement
    (inchangé). Compte restreint (B2e) : enseignants affectés à une classe du périmètre
    (``teacher_assignments.classroom_id``) — jamais l'effectif enseignant de tout l'établissement."""
    if not is_cycle_restricted(user):
        return text("""
            SELECT COUNT(*) AS total
            FROM user_roles
            WHERE tenant_id = :tenant_id AND role = 'TEACHER'
        """)
    cls_scope, cls_binds = class_scope_and(db, tenant_id, user, "ta.classroom_id", tag=tag)
    return text(f"""
        SELECT COUNT(DISTINCT ta.user_id) AS total
        FROM teacher_assignments ta
        WHERE ta.tenant_id = :tenant_id{cls_scope}
    """).bindparams(*cls_binds)


def _indicator_unavailable(name: str, exc: Exception) -> HTTPException:
    """ANALYTICS-ZERO-01 : un indicateur qui n'a pas pu être calculé répond 503 « indisponible ».

    Auparavant chaque route renvoyait des zéros (ou des listes vides) sur toute erreur, ce qui
    était indiscernable d'un établissement réellement vide ; l'export ministériel écrivait même le
    texte de l'erreur (SQL compris) dans le fichier. L'erreur est journalisée côté serveur, le
    client reçoit un message générique sans détail technique."""
    logger.error("Indicateur %s indisponible (%s)", name, type(exc).__name__, exc_info=exc)
    return HTTPException(status_code=503, detail="Indicateur indisponible : réessayez plus tard.")


# ─── Financial KPIs ──────────────────────────────────────────────────────────

@router.get("/financial-kpis/")
def get_financial_kpis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    start_date: Optional[date] = Query(None, description="Date ISO incluse, ex. 2025-01-01"),
    end_date: Optional[date] = Query(None, description="Date ISO incluse, ex. 2025-12-31"),
):
    """
    Financial KPIs: total revenue, paid revenue, pending revenue, collection rate.
    """
    _checked_period(start_date, end_date)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2d), résolu HORS du try : une erreur de périmètre ne doit jamais
    # être convertie en « zéro » par le repli ci-dessous. Agrégats calculés sur les seuls élèves du périmètre.
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="akpi")
    class_scope_sql, class_scope_binds = student_scope_and(db, tenant_id, current_user, "i.student_id", tag="akpc")
    scope_classes = scoped_class_ids(db, tenant_id, current_user)
    try:
        # Build dynamic date filter fragments
        date_conditions = ""
        params: dict = {"tenant_id": tenant_id}

        if start_date:
            date_conditions += " AND created_at >= :start_date"
            params["start_date"] = start_date
        if end_date:
            # created_at est un horodatage : jour de fin inclus en entier (« <= date » s'arrêtait à minuit).
            date_conditions += " AND created_at < :end_date"
            params["end_date"] = end_date + timedelta(days=1)

        sql = text(f"""
            SELECT
                COALESCE(SUM(total_amount), 0) AS total_revenue,
                COALESCE(SUM(paid_amount), 0)  AS paid_revenue,
                COALESCE(SUM({REMAINING_SQL}), 0) AS pending_revenue
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL} {date_conditions}{scope_sql}
        """).bindparams(*scope_binds)

        row = db.execute(sql, params).fetchone()
        
        total_revenue = float(row.total_revenue or 0) if row else 0.0
        paid_revenue = float(row.paid_revenue or 0) if row else 0.0
        pending_revenue = float(row.pending_revenue or 0) if row else 0.0
        collection_rate = (paid_revenue / total_revenue * 100) if total_revenue > 0 else 0.0

        # Outstanding by class
        # Compte restreint : seules les classes du périmètre sont ventilées (un élève du périmètre
        # peut avoir une inscription passée dans une classe d'un autre cycle).
        class_filter = " AND ce.class_id IN :akp_classes" if scope_classes is not None else ""
        # FIN-KPI-01 : une facture n'est ventilée que dans la classe de l'inscription ACTIVE de
        # l'année en cours (toute inscription ACTIVE s'il n'y a pas d'année en cours — même règle
        # que le périmètre par cycle) ; montant = reste à payer ; factures annulées et brouillons exclus.
        # Auparavant : une ligne par inscription passée (double comptage) et total facturé.
        class_sql = text(f"""
            SELECT
                c.id   AS class_id,
                c.name AS class_name,
                COALESCE(SUM(i.total_amount - COALESCE(i.paid_amount, 0)), 0) AS outstanding_amount
            FROM invoices i
            JOIN students s ON s.id = i.student_id
            JOIN enrollments ce ON ce.student_id = s.id AND ce.tenant_id = i.tenant_id
                AND UPPER(ce.status) = 'ACTIVE'
                AND (
                    ce.academic_year_id IN (SELECT ay.id FROM academic_years ay
                                            WHERE ay.tenant_id = i.tenant_id AND ay.is_current = TRUE)
                    OR NOT EXISTS (SELECT 1 FROM academic_years ay
                                   WHERE ay.tenant_id = i.tenant_id AND ay.is_current = TRUE)
                )
            JOIN classes c ON c.id = ce.class_id
            WHERE i.tenant_id = :tenant_id AND i.status NOT IN ('PAID', 'CANCELLED', 'DRAFT')
              AND i.total_amount > COALESCE(i.paid_amount, 0){class_scope_sql}{class_filter}
            GROUP BY c.id, c.name
            ORDER BY outstanding_amount DESC
            LIMIT 10
        """).bindparams(*class_scope_binds)
        if scope_classes is not None:
            from sqlalchemy import bindparam
            from app.models.base import GUID

            class_sql = class_sql.bindparams(bindparam("akp_classes", scope_classes or [], type_=GUID(), expanding=True))
        class_rows = db.execute(class_sql, {"tenant_id": tenant_id}).fetchall()
        outstanding_by_class = [
            {"class_id": str(r.class_id), "class_name": r.class_name, "outstanding_amount": float(r.outstanding_amount)}
            for r in class_rows
        ]

        return {
            "totalRevenue": total_revenue,
            "paidRevenue": paid_revenue,
            "pendingRevenue": pending_revenue,
            "collectionRate": round(collection_rate, 2),
            "outstandingByClass": outstanding_by_class,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_financial_kpis", exc) from exc


@router.get("/revenue-trend/")
def get_revenue_trend(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    months: int = Query(6, ge=1, le=24),
):
    """Revenue trend by month over the last N months."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2d), résolu hors du try (voir get_financial_kpis).
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="atrd")
    try:
        start_date = (datetime.now(timezone.utc) - timedelta(days=months * 30)).strftime("%Y-%m-%d")

        sql = text(f"""
            SELECT
                TO_CHAR(created_at, 'YYYY-MM') AS period,
                COALESCE(SUM(total_amount), 0) AS revenue,
                COALESCE(SUM(paid_amount), 0) AS paid,
                COALESCE(SUM({REMAINING_SQL}), 0) AS pending
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL} AND created_at >= :start_date{scope_sql}
            GROUP BY period
            ORDER BY period ASC
        """).bindparams(*scope_binds)
        rows = db.execute(sql, {"tenant_id": tenant_id, "start_date": start_date}).fetchall()
        return [
            {
                "period": r.period,
                "month": r.period, # Alias for frontend
                "revenue": float(r.revenue or 0),
                "amount": float(r.revenue or 0),  # Alias for Recharts in DecisionDashboard
                "paid": float(r.paid or 0),
                "pending": float(r.pending or 0),
            }
            for r in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_revenue_trend", exc) from exc


# ─── Academic KPIs ───────────────────────────────────────────────────────────

@router.get("/academic-kpis/")
def get_academic_kpis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    academic_year_id: Optional[str] = None,
):
    """Academic KPIs: success rate, average grade, students at risk."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    grade_scope, grade_binds = student_scope_and(db, tenant_id, current_user, "grades.student_id", tag="aakg")
    enr_scope, enr_binds = student_scope_and(db, tenant_id, current_user, "enrollments.student_id", tag="aake")
    try:
        ay_id = _resolve_academic_year(db, tenant_id, academic_year_id)
        ay_filter = ""
        params: dict = {"tenant_id": tenant_id}
        if ay_id:
            ay_filter = " AND academic_year_id = :academic_year_id"
            params["academic_year_id"] = ay_id

        sql = text(f"""
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN score >= (max_score / 2.0) THEN 1 ELSE 0 END), 0) AS passing,
                COALESCE(AVG(score * 20.0 / NULLIF(max_score, 0)), 0) AS avg_grade
            FROM grades
            WHERE tenant_id = :tenant_id {ay_filter}{grade_scope}
        """).bindparams(*grade_binds)
        row = db.execute(sql, params).fetchone()

        total_graded = int(row.total or 0) if row else 0
        passing_grades = int(row.passing or 0) if row else 0

        # passingStudents / failingStudents comptent des ÉLÈVES (P1 FINAL99 V2 : ils comptaient des
        # notes, d'où « 1 931 admis sur 170 élèves ») : moyenne des notes ramenées sur 20 de chaque
        # élève noté, admis à partir de 10. Même base que averageGrade (non pondérée).
        students_sql = text(f"""
            SELECT
                COUNT(*) FILTER (WHERE avg20 >= 10) AS passing,
                COUNT(*) FILTER (WHERE avg20 < 10) AS failing
            FROM (
                SELECT student_id, AVG(score * 20.0 / NULLIF(max_score, 0)) AS avg20
                FROM grades
                WHERE tenant_id = :tenant_id {ay_filter}{grade_scope}
                GROUP BY student_id
            ) per_student
        """).bindparams(*grade_binds)
        students_row = db.execute(students_sql, params).fetchone()
        passing = int(students_row.passing or 0) if students_row else 0
        failing = int(students_row.failing or 0) if students_row else 0
        avg_grade = round(float(row.avg_grade or 0), 2) if row else 0.0
        # Taux sur les notes (définition inchangée, décision métier D-KPI-01 en attente).
        success_rate = round((passing_grades / total_graded * 100) if total_graded > 0 else 0.0, 2)

        # totalStudents = étudiants réellement INSCRITS (et non le nombre de
        # lignes de notes — un étudiant avec 5 notes comptait pour 5).
        # Le taux de réussite et la moyenne restent calculés sur les notes.
        enrolled_sql = text(f"""
            SELECT COUNT(DISTINCT student_id) FROM enrollments
            WHERE tenant_id = :tenant_id AND LOWER(status) = 'active' {ay_filter}{enr_scope}
        """).bindparams(*enr_binds)
        enrolled = int(db.execute(enrolled_sql, params).scalar() or 0)

        return {
            "overallSuccessRate": success_rate,
            "totalStudents": enrolled,
            "passingStudents": passing,
            "failingStudents": failing,
            "averageGrade": avg_grade,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_academic_kpis", exc) from exc


@router.get("/academic-stats/")
def get_academic_stats(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    academic_year_id: Optional[str] = None,
):
    """Success rate by class and by subject."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    subj_scope, subj_binds = student_scope_and(db, tenant_id, current_user, "g.student_id", tag="aass")
    cls_g_scope, cls_g_binds = student_scope_and(db, tenant_id, current_user, "g.student_id", tag="aacg")
    cls_scope, cls_binds = class_scope_and(db, tenant_id, current_user, "c.id", tag="aacc")
    enr_scope, enr_binds = student_scope_and(db, tenant_id, current_user, "enrollments.student_id", tag="aahl")
    try:
        ay_id = _resolve_academic_year(db, tenant_id, academic_year_id)

        params: dict = {"tenant_id": tenant_id}
        ay_filter = " AND g.academic_year_id = :academic_year_id" if ay_id else ""
        if ay_id:
            params["academic_year_id"] = ay_id

        by_subject_sql = text(f"""
            SELECT
                s.id   AS subject_id,
                s.name AS subject_name,
                COUNT(g.id) AS total,
                SUM(CASE WHEN g.score >= (g.max_score / 2.0) THEN 1 ELSE 0 END) AS passing,
                AVG(g.score * 20.0 / NULLIF(g.max_score, 0)) AS avg_grade
            FROM grades g
            JOIN subjects s ON s.id = g.subject_id
            WHERE g.tenant_id = :tenant_id {ay_filter}{subj_scope}
            GROUP BY s.id, s.name
            ORDER BY subject_name
        """).bindparams(*subj_binds)

        by_class_sql = text(f"""
            SELECT
                c.id   AS class_id,
                c.name AS class_name,
                COUNT(g.id) AS total,
                SUM(CASE WHEN g.score >= (g.max_score / 2.0) THEN 1 ELSE 0 END) AS passing,
                AVG(g.score * 20.0 / NULLIF(g.max_score, 0)) AS avg_grade
            FROM grades g
            -- ACADEMIC-STATS-01 : une note compte dans UNE classe, celle où l'élève était inscrit
            -- l'année de la note (inscription non transférée) ; note sans année : inscription
            -- ACTIVE de l'année en cours (règle Q1). Auparavant : jointure sur toutes les
            -- inscriptions, la note comptait aussi dans les anciennes classes de l'élève.
            JOIN enrollments ce ON ce.student_id = g.student_id AND ce.tenant_id = g.tenant_id
                AND (
                    (g.academic_year_id IS NOT NULL AND ce.academic_year_id = g.academic_year_id
                     AND UPPER(ce.status) <> 'TRANSFERRED')
                    OR (g.academic_year_id IS NULL AND UPPER(ce.status) = 'ACTIVE' AND (
                        ce.academic_year_id IN (SELECT ay.id FROM academic_years ay
                                                WHERE ay.tenant_id = g.tenant_id AND ay.is_current = TRUE)
                        OR NOT EXISTS (SELECT 1 FROM academic_years ay
                                       WHERE ay.tenant_id = g.tenant_id AND ay.is_current = TRUE)))
                )
            JOIN classes c ON c.id = ce.class_id
            WHERE g.tenant_id = :tenant_id {ay_filter}{cls_g_scope}{cls_scope}
            GROUP BY c.id, c.name
            ORDER BY class_name
        """).bindparams(*cls_g_binds, *cls_binds)

        # Effectif réel par niveau : inscriptions actives, même définition que « totalStudents »
        # de /academic-kpis/ (``total_students`` de byClass compte des notes, pas des élèves).
        headcount_sql = text(f"""
            SELECT l.name AS level_name, COUNT(DISTINCT enrollments.student_id) AS students
            FROM enrollments
            LEFT JOIN classes c ON c.id = enrollments.class_id
            LEFT JOIN levels l ON l.id = c.level_id
            WHERE enrollments.tenant_id = :tenant_id AND LOWER(enrollments.status) = 'active'
                {" AND enrollments.academic_year_id = :academic_year_id" if ay_id else ""}{enr_scope}
            GROUP BY l.name
            ORDER BY l.name
        """).bindparams(*enr_binds)
        headcount_rows = db.execute(headcount_sql, params).fetchall()

        subject_rows = db.execute(by_subject_sql, params).fetchall()
        class_rows = db.execute(by_class_sql, params).fetchall()

        return {
            "bySubject": [
                {
                    "subject_id": str(r.subject_id),
                    "subject_name": r.subject_name,
                    "name": r.subject_name, # Alias
                    "success_rate": round((r.passing / r.total * 100) if r.total else 0.0, 2),
                    "rate": round((r.passing / r.total * 100) if r.total else 0.0, 2), # Alias
                    # NOTE: l'alias SQL est avg_grade — r.average_grade levait
                    # AttributeError, avalée par le except → bySubject/byClass
                    # renvoyaient toujours [] (graphiques dashboard vides).
                    "average_grade": round(float(r.avg_grade or 0.0), 2),
                }
                for r in subject_rows
            ],
            "byClass": [
                {
                    "class_id": str(r.class_id),
                    "class_name": r.class_name,
                    "name": r.class_name, # Alias for DecisionDashboard
                    "success_rate": round((r.passing / r.total * 100) if r.total else 0.0, 2),
                    "rate": round((r.passing / r.total * 100) if r.total else 0.0, 2), # Alias for DecisionDashboard
                    "total_students": int(r.total),
                    "average_grade": round(float(r.avg_grade), 2) if r.avg_grade is not None else None,
                }
                for r in class_rows
            ],
            "headcountByLevel": [
                {"level_name": r.level_name, "students": int(r.students)} for r in headcount_rows
            ],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_academic_stats", exc) from exc


@router.get("/students-at-risk/")
def get_students_at_risk(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    academic_year_id: Optional[str] = None,
):
    """Return students with average grade below passing threshold."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    risk_scope, risk_binds = student_scope_and(db, tenant_id, current_user, "g.student_id", tag="asar")
    try:
        ay_id = _resolve_academic_year(db, tenant_id, academic_year_id)
        
        params: dict = {"tenant_id": tenant_id}
        ay_filter = " AND academic_year_id = :academic_year_id" if ay_id else ""
        if ay_id:
            params["academic_year_id"] = ay_id

        sql = text(f"""
            SELECT
                s.id         AS student_id,
                s.first_name,
                s.last_name,
                AVG(g.score) AS avg_grade,
                COUNT(g.id)  AS grade_count,
                CASE
                    WHEN AVG(g.score / NULLIF(g.max_score, 0)) < 0.4  THEN 'critical'
                    WHEN AVG(g.score / NULLIF(g.max_score, 0)) < 0.5 THEN 'high'
                    WHEN AVG(g.score / NULLIF(g.max_score, 0)) < 0.6 THEN 'moderate'
                    ELSE 'low'
                END AS risk_level
            FROM grades g
            JOIN students s ON s.id = g.student_id
            WHERE g.tenant_id = :tenant_id {ay_filter}{risk_scope}
            GROUP BY s.id, s.first_name, s.last_name
            HAVING AVG(g.score / NULLIF(g.max_score, 0)) < 0.6
            ORDER BY avg_grade ASC
            LIMIT 50
        """).bindparams(*risk_binds)
        rows = db.execute(sql, params).fetchall()

        data = [
            {
                "student_id": str(r.student_id),
                "first_name": r.first_name,
                "last_name": r.last_name,
                "avg_grade": round(float(r.avg_grade or 0), 2),
                "grade_count": int(r.grade_count),
                "risk_level": r.risk_level,
            }
            for r in rows
        ]

        # Aggregate counts
        counts = {"critical": 0, "high": 0, "moderate": 0, "low": 0}
        for d in data:
            counts[d["risk_level"]] = counts.get(d["risk_level"], 0) + 1

        return {"students": data, "summary": {"total": len(data), **counts}}
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_students_at_risk", exc) from exc


# ─── Operational KPIs ────────────────────────────────────────────────────────

@router.get("/operational-kpis/")
def get_operational_kpis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    academic_year_id: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
):
    """Operational KPIs: attendance rates, dropout rate, teacher workload."""
    _checked_period(start_date, end_date)
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    params: dict = {"tenant_id": tenant_id}
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    att_scope, att_binds = student_scope_and(db, tenant_id, current_user, "attendance.student_id", tag="aoka")
    enr_scope, enr_binds = student_scope_and(db, tenant_id, current_user, "enrollments.student_id", tag="aoke")
    hours_scope, hours_binds = class_scope_and(db, tenant_id, current_user, "twh.class_id", tag="aokh")
    try:
        # Build optional filters
        att_filter = ""
        hours_filter = ""
        if start_date:
            att_filter += " AND date >= :start_date"
            hours_filter += " AND twh.work_date >= :start_date"
            params["start_date"] = start_date
        if end_date:
            att_filter += " AND date <= :end_date"
            hours_filter += " AND twh.work_date <= :end_date"
            params["end_date"] = end_date

        ay_id = _resolve_academic_year(db, tenant_id, academic_year_id)
        
        ay_filter = ""
        if ay_id:
            ay_filter = " AND academic_year_id = :academic_year_id"
            params["academic_year_id"] = ay_id

        # Student attendance
        att_sql = text(f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'PRESENT' THEN 1 ELSE 0 END) AS present
            FROM attendance
            WHERE tenant_id = :tenant_id {att_filter}{att_scope}
        """).bindparams(*att_binds)
        att = db.execute(att_sql, params).fetchone()
        # Aucune présence saisie sur la période : null (« aucune donnée »), jamais 0 % (faux zéro).
        student_att_rate = round(att.present / att.total * 100, 2) if (att and att.total) else None

        # Dropout rate via enrollments
        enroll_sql = text(f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'DROPPED' THEN 1 ELSE 0 END) AS dropped
            FROM enrollments
            WHERE tenant_id = :tenant_id {ay_filter}{enr_scope}
        """).bindparams(*enr_binds)
        enroll = db.execute(enroll_sql, params).fetchone()
        total_enrollments = int(enroll.total or 0) if enroll else 0
        dropout_count = int(enroll.dropped or 0) if enroll else 0
        dropout_rate = round((dropout_count / total_enrollments * 100) if total_enrollments > 0 else 0.0, 2)

        # ANALYTICS-MOCK-01 : heures réellement saisies dans teacher_work_hours (la table existe ;
        # l'ancien code renvoyait 0 en la croyant absente). Compte restreint : heures des classes
        # de son périmètre uniquement.
        hours_sql = text(f"""
            SELECT COALESCE(SUM(twh.hours_worked), 0) AS total
            FROM teacher_work_hours twh
            WHERE twh.tenant_id = :tenant_id {hours_filter}{hours_scope}
        """).bindparams(*hours_binds)
        total_teacher_hours = float(db.execute(hours_sql, params).scalar() or 0)

        return {
            "studentAttendanceRate": student_att_rate,
            # Aucune donnée de présence des enseignants n'existe : null (« non mesuré »), jamais 0 %.
            "teacherAttendanceRate": None,
            "totalEnrollments": total_enrollments,
            "dropoutRate": dropout_rate,
            "dropoutCount": dropout_count,
            "totalTeacherHours": total_teacher_hours,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_operational_kpis", exc) from exc


@router.get("/debt-aging/")
def get_debt_aging(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """Debt aging: breakdown of overdue invoices by age bucket."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2d), résolu hors du try (voir get_financial_kpis).
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="adbt")
    try:
        sql = text(f"""
            SELECT
                CASE
                    WHEN due_date >= CURRENT_DATE THEN 'current'
                    WHEN due_date >= CURRENT_DATE - INTERVAL '30 days' THEN '1_30'
                    WHEN due_date >= CURRENT_DATE - INTERVAL '60 days' THEN '31_60'
                    WHEN due_date >= CURRENT_DATE - INTERVAL '90 days' THEN '61_90'
                    ELSE 'over_90'
                END AS bucket,
                COUNT(*) AS count,
                COALESCE(SUM({REMAINING_SQL}), 0) AS amount
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL} AND {REMAINING_SQL} > 0{scope_sql}
            GROUP BY bucket
            ORDER BY bucket
        """).bindparams(*scope_binds)
        rows = db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [
            {"bucket": r.bucket, "count": int(r.count), "amount": float(r.amount or 0)}
            for r in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_debt_aging", exc) from exc


@router.get("/revenue-by-category/")
def get_revenue_by_category(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """Revenue breakdown by category/type."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2d), résolu hors du try (voir get_financial_kpis).
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="acat")
    try:
        sql = text(f"""
            SELECT
                'Scolarité' AS category,
                COALESCE(SUM(total_amount), 0) AS total,
                COALESCE(SUM(paid_amount), 0) AS paid
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL}{scope_sql}
        """).bindparams(*scope_binds)
        rows = db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        return [
            {"category": r.category, "total": float(r.total or 0), "paid": float(r.paid or 0)}
            for r in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_revenue_by_category", exc) from exc

@router.get("/attendance-trend/")
def get_attendance_trend(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    period: str = Query("month", description="week, month, or year")
):
    """Attendance trend over time."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    att_scope, att_binds = student_scope_and(db, tenant_id, current_user, "attendance.student_id", tag="aatr")
    try:
        if period == "week":
            days = 7
        elif period == "year":
            days = 365
        else:
            days = 30
            
        start_date = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

        sql = text(f"""
            SELECT 
                TO_CHAR(date, 'YYYY-MM-DD') AS day,
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'PRESENT' THEN 1 ELSE 0 END) AS present,
                SUM(CASE WHEN status = 'ABSENT' THEN 1 ELSE 0 END) AS absent
            FROM attendance
            WHERE tenant_id = :tenant_id AND date >= :start_date{att_scope}
            GROUP BY day
            ORDER BY day ASC
        """).bindparams(*att_binds)
        rows = db.execute(sql, {"tenant_id": tenant_id, "start_date": start_date}).fetchall()
        
        return [
            {
                "date": r.day,
                "taux": int((r.present / r.total * 100)) if (r and r.total) else 0,
                "présents": int(r.present or 0),
                "absents": int(r.absent or 0)
            }
            for r in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_attendance_trend", exc) from exc

@router.get("/grades-distribution/")
def get_grades_distribution(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """Grades distribution across standard buckets."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    grade_scope, grade_binds = student_scope_and(db, tenant_id, current_user, "grades.student_id", tag="agrd")
    try:
        sql = text(f"""
            SELECT 
                score, 
                max_score 
            FROM grades 
            WHERE tenant_id = :tenant_id AND score IS NOT NULL{grade_scope}
        """).bindparams(*grade_binds)
        rows = db.execute(sql, {"tenant_id": tenant_id}).fetchall()
        
        distribution = {"0-5": 0, "5-10": 0, "10-12": 0, "12-14": 0, "14-16": 0, "16-20": 0}
        for r in rows:
            max_s = float(r.max_score) if r.max_score else 20.0
            normalized = (float(r.score) / max_s) * 20.0
            if normalized < 5: distribution["0-5"] += 1
            elif normalized < 10: distribution["5-10"] += 1
            elif normalized < 12: distribution["10-12"] += 1
            elif normalized < 14: distribution["12-14"] += 1
            elif normalized < 16: distribution["14-16"] += 1
            else: distribution["16-20"] += 1

        return [
            {"range": k, "count": v} for k, v in distribution.items()
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_grades_distribution", exc) from exc

@router.get("/dashboard-kpis/")
def get_dashboard_kpis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """
    Global dashboard KPIs for admins: students, teachers, classrooms, revenue, attendance.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e), résolu HORS du try : une erreur de périmètre n'est jamais convertie
    # en indicateur vide. Compte non restreint : fragments vides, requêtes inchangées.
    stu_scope, stu_binds = student_scope_and(db, tenant_id, current_user, "students.id", tag="adks")
    cls_scope, cls_binds = class_scope_and(db, tenant_id, current_user, "classes.id", tag="adkc")
    inv_scope, inv_binds = student_scope_and(db, tenant_id, current_user, "invoices.student_id", tag="adki")
    att_scope, att_binds = student_scope_and(db, tenant_id, current_user, "attendance.student_id", tag="adka")
    grade_scope, grade_binds = student_scope_and(db, tenant_id, current_user, "grades.student_id", tag="adkg")
    teacher_sql = _teacher_count_sql(db, tenant_id, current_user, tag="adkt")
    try:
        # 1. Counts: Students, Teachers, Classrooms
        count_sql = text(f"""
            SELECT
                (SELECT COUNT(*) FROM students WHERE tenant_id = :tenant_id AND status = 'ACTIVE'{stu_scope}) AS total_students,
                (SELECT COUNT(*) FROM classes WHERE tenant_id = :tenant_id{cls_scope}) AS total_classrooms
        """).bindparams(*stu_binds, *cls_binds)
        counts = db.execute(count_sql, {"tenant_id": tenant_id}).fetchone()
        teachers = db.execute(teacher_sql, {"tenant_id": tenant_id}).fetchone()

        # 2. Revenue (Current Month)
        revenue_sql = text(f"""
            SELECT
                COALESCE(SUM(total_amount), 0) AS total,
                COALESCE(SUM(paid_amount), 0) AS paid
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL}{inv_scope}
        """).bindparams(*inv_binds)
        rev = db.execute(revenue_sql, {"tenant_id": tenant_id}).fetchone()
        total_revenue = float(rev.total or 0) if rev else 0.0
        collected_revenue = float(rev.paid or 0) if rev else 0.0
        collection_rate = (collected_revenue / total_revenue * 100) if total_revenue > 0 else 0.0

        # 3. Attendance Rate (Last 30 days)
        att_sql = text(f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'PRESENT' THEN 1 ELSE 0 END) AS present
            FROM attendance
            WHERE tenant_id = :tenant_id AND date >= CURRENT_DATE - INTERVAL '30 days'{att_scope}
        """).bindparams(*att_binds)
        att = db.execute(att_sql, {"tenant_id": tenant_id}).fetchone()
        attendance_rate = (att.present / att.total * 100) if (att and att.total) else 0.0

        # 4. Average Grade
        grade_sql = text(f"""
            SELECT AVG(score / max_score * 20) as avg_grade
            FROM grades
            WHERE tenant_id = :tenant_id{grade_scope}
        """).bindparams(*grade_binds)
        grade_row = db.execute(grade_sql, {"tenant_id": tenant_id}).fetchone()
        avg_grade = float(grade_row.avg_grade or 0) if (grade_row and grade_row.avg_grade) else 0.0

        return {
            "totalStudents": int(counts.total_students or 0) if counts else 0,
            "teacherCount": int(teachers.total or 0) if teachers else 0,
            "classroomCount": int(counts.total_classrooms or 0) if counts else 0,
            "totalRevenue": total_revenue,
            "collectedRevenue": collected_revenue,
            "pendingRevenue": max(0, total_revenue - collected_revenue),
            "collectionRate": round(collection_rate, 2),
            "attendanceRate": round(attendance_rate, 2),
            "avgGrade": round(avg_grade, 1),
        }
    except HTTPException:
        raise
    except Exception as exc:
        # ANALYTICS-ZERO-01 : l'ancien repli renvoyait des zéros marqués « degraded » qu'aucun
        # écran ne lisait (le tableau de bord affichait 0 élève) : 503 explicite désormais.
        raise _indicator_unavailable("get_dashboard_kpis", exc) from exc

@router.get("/home/")
def get_admin_home(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """Accueil de l'administration : à traiter aujourd'hui, encaissements, classes à surveiller."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre résolu HORS du try (voir get_financial_kpis) : jamais converti en indicateur vide.
    scoped_class_ids(db, tenant_id, current_user)
    try:
        return admin_home(db, tenant_id=tenant_id, user=current_user)
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_admin_home", exc) from exc


@router.get("/ministry-kpis/")
def get_ministry_kpis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """
    Ministry Reporting KPIs: demographics, academic averages, financial health.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        # 1. Effectifs par genre
        gender_sql = text("""
            SELECT 
                COUNT(*) FILTER (WHERE gender = 'MALE') as male,
                COUNT(*) FILTER (WHERE gender = 'FEMALE') as female,
                COUNT(*) as total
            FROM students 
            WHERE tenant_id = :tenant_id AND status = 'ACTIVE'
        """)
        gender_row = db.execute(gender_sql, {"tenant_id": tenant_id}).fetchone()

        # 2. Moyenne générale (tous temps)
        grade_sql = text("""
            SELECT AVG(score / max_score * 20) as avg_grade
            FROM grades
            WHERE tenant_id = :tenant_id
        """)
        grade_row = db.execute(grade_sql, {"tenant_id": tenant_id}).fetchone()

        # 3. Taux d'assiduité (30 derniers jours)
        att_sql = text("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'PRESENT' THEN 1 ELSE 0 END) AS present
            FROM attendance
            WHERE tenant_id = :tenant_id AND date >= CURRENT_DATE - INTERVAL '30 days'
        """)
        att = db.execute(att_sql, {"tenant_id": tenant_id}).fetchone()
        attendance_rate = (att.present / att.total * 100) if (att and att.total) else 0.0

        # 4. Finances (Total attendu vs Collecté)
        finance_sql = text(f"""
            SELECT
                COALESCE(SUM(total_amount), 0) AS expected,
                COALESCE(SUM(paid_amount), 0) AS collected
            FROM invoices
            WHERE tenant_id = :tenant_id AND {ISSUED_SQL}
        """)
        fin = db.execute(finance_sql, {"tenant_id": tenant_id}).fetchone()
        expected = float(fin.expected or 0) if fin else 0.0
        collected = float(fin.collected or 0) if fin else 0.0
        collection_rate = (collected / expected * 100) if expected > 0 else 0.0

        return {
            "total_students": int(gender_row.total or 0) if gender_row else 0,
            "students_male": int(gender_row.male or 0) if gender_row else 0,
            "students_female": int(gender_row.female or 0) if gender_row else 0,
            "attendance_rate": round(attendance_rate, 1),
            "average_grade": round(float(grade_row.avg_grade or 0), 1) if (grade_row and grade_row.avg_grade) else 0.0,
            "collection_rate": round(collection_rate, 1),
            "total_revenue_expected": expected,
            "total_revenue_collected": collected,
            "tenant_id": tenant_id
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_ministry_kpis", exc) from exc

@router.get("/ministry-stats/levels/")
def get_ministry_stats_by_level(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
):
    """
    GET /analytics/ministry-stats/levels/
    Effectifs et moyenne par niveau scolaire (pour le tableau de bord Ministère).
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    try:
        rows = db.execute(text("""
            -- 2026-11-12 (audit de recette) : COUNT(*) après la jointure sur
            -- les notes comptait des notes, pas des élèves (effectifs gonflés) ;
            -- NULL et '' formaient deux lignes « Non défini ».
            SELECT
                COALESCE(NULLIF(TRIM(s.level), ''), 'Non défini')          AS level_name,
                COUNT(DISTINCT s.id)                                        AS total,
                COUNT(DISTINCT s.id) FILTER (WHERE s.gender = 'MALE')       AS male,
                COUNT(DISTINCT s.id) FILTER (WHERE s.gender = 'FEMALE')     AS female,
                ROUND(AVG(g.score / NULLIF(g.max_score, 0) * 20)::numeric, 1) AS avg_grade
            FROM students s
            LEFT JOIN grades g ON g.student_id = s.id AND g.tenant_id = :tid
            WHERE s.tenant_id = :tid AND s.status = 'ACTIVE'
            GROUP BY 1
            ORDER BY 1
        """), {"tid": tenant_id}).mappings().all()

        return [
            {
                "level": r["level_name"] or "Non défini",
                "total": int(r["total"] or 0),
                "male": int(r["male"] or 0),
                "female": int(r["female"] or 0),
                "avg_grade": float(r["avg_grade"] or 0),
            }
            for r in rows
        ]
    except HTTPException:
        raise
    except Exception as exc:
        raise _indicator_unavailable("get_ministry_stats_by_level", exc) from exc


@router.get("/ministry-export/csv/")
def export_ministry_csv(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    academic_year: Optional[str] = Query(None),
):
    """
    GET /analytics/ministry-export/csv/
    Exports a comprehensive Ministry-format CSV report covering:
    - Section 1: KPI Summary
    - Section 2: Effectifs par niveau
    - Section 3: Assiduité par niveau (30 jours)
    - Section 4: Synthèse financière
    - Section 5: Liste nominative des élèves (pour inspection)
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    from app.utils.csv_safety import csv_safe

    # Get tenant name for header
    tenant_row = db.execute(
        text("SELECT name, settings FROM tenants WHERE id = :tid"), {"tid": tenant_id}
    ).fetchone()
    school_name = tenant_row.name if tenant_row else tenant_id
    # Devise de l'établissement : « FCFA » était écrit en dur, faux en Guinée.
    tenant_settings = tenant_row.settings if tenant_row and isinstance(tenant_row.settings, dict) else {}
    currency = csv_safe(str(tenant_settings.get("currency") or "GNF"))

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")

    # ── Header ──────────────────────────────────────────────────────────────────
    writer.writerow(["RAPPORT OFFICIEL — GESTION SCOLAIRE"])
    writer.writerow(["Établissement", csv_safe(school_name)])
    writer.writerow(["Date d'export", datetime.now().strftime("%d/%m/%Y %H:%M")])
    if academic_year:
        writer.writerow(["Année scolaire", csv_safe(academic_year)])
    writer.writerow([])

    # ── Section 1 : Indicateurs clés ────────────────────────────────────────────
    writer.writerow(["=== SECTION 1 : INDICATEURS CLÉS ==="])
    writer.writerow(["Indicateur", "Valeur"])

    try:
        kpi = db.execute(text("""
            SELECT
                COUNT(*) FILTER (WHERE status = 'ACTIVE')               AS total_students,
                COUNT(*) FILTER (WHERE gender = 'MALE' AND status = 'ACTIVE') AS male,
                COUNT(*) FILTER (WHERE gender = 'FEMALE' AND status = 'ACTIVE') AS female
            FROM students WHERE tenant_id = :tid
        """), {"tid": tenant_id}).fetchone()

        grade_row = db.execute(text(
            "SELECT ROUND(AVG(score / NULLIF(max_score,0) * 20)::numeric, 2) as avg FROM grades WHERE tenant_id = :tid"
        ), {"tid": tenant_id}).fetchone()

        att = db.execute(text("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status='PRESENT' THEN 1 ELSE 0 END) AS present
            FROM attendance WHERE tenant_id = :tid AND date >= CURRENT_DATE - 30
        """), {"tid": tenant_id}).fetchone()

        fin = db.execute(text(f"""
            SELECT COALESCE(SUM(total_amount),0) AS expected,
                   COALESCE(SUM(paid_amount),0) AS collected
            FROM invoices WHERE tenant_id = :tid AND {ISSUED_SQL}
        """), {"tid": tenant_id}).fetchone()

        writer.writerow(["Effectif total", int(kpi.total_students or 0)])
        writer.writerow(["Garçons", int(kpi.male or 0)])
        writer.writerow(["Filles", int(kpi.female or 0)])
        att_rate = round(att.present / att.total * 100, 1) if (att and att.total) else 0
        writer.writerow(["Taux d'assiduité (30j)", f"{att_rate}%"])
        writer.writerow(["Moyenne générale (/20)", float(grade_row.avg or 0) if grade_row else 0])
        expected = float(fin.expected or 0) if fin else 0
        collected = float(fin.collected or 0) if fin else 0
        col_rate = round(collected / expected * 100, 1) if expected > 0 else 0
        writer.writerow(["Taux de recouvrement", f"{col_rate}%"])
        writer.writerow([f"Montant attendu ({currency})", f"{expected:,.0f}"])
        writer.writerow([f"Montant collecté ({currency})", f"{collected:,.0f}"])
    except Exception as exc:
        raise _indicator_unavailable("export_ministry_csv", exc) from exc

    writer.writerow([])

    # ── Section 2 : Effectifs par niveau ────────────────────────────────────────
    writer.writerow(["=== SECTION 2 : EFFECTIFS PAR NIVEAU ==="])
    writer.writerow(["Niveau", "Total", "Garçons", "Filles", "Taux Filles (%)", "Moyenne (/20)"])
    try:
        level_rows = db.execute(text("""
            SELECT
                COALESCE(s.level, 'Non défini') AS niveau,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE s.gender='MALE') AS male,
                COUNT(*) FILTER (WHERE s.gender='FEMALE') AS female,
                ROUND(AVG(g.score / NULLIF(g.max_score,0) * 20)::numeric, 1) AS avg_grade
            FROM students s
            LEFT JOIN grades g ON g.student_id = s.id AND g.tenant_id = :tid
            WHERE s.tenant_id = :tid AND s.status = 'ACTIVE'
            GROUP BY s.level ORDER BY s.level
        """), {"tid": tenant_id}).mappings().all()
        for r in level_rows:
            total = int(r["total"] or 0)
            female = int(r["female"] or 0)
            girl_rate = round(female / total * 100, 1) if total > 0 else 0
            writer.writerow([
                csv_safe(r["niveau"]), total, int(r["male"] or 0), female,
                f"{girl_rate}%", float(r["avg_grade"] or 0)
            ])
    except Exception as exc:
        raise _indicator_unavailable("export_ministry_csv", exc) from exc

    writer.writerow([])

    # ── Section 3 : Assiduité par niveau (30j) ──────────────────────────────────
    writer.writerow(["=== SECTION 3 : ASSIDUITÉ PAR NIVEAU (30 derniers jours) ==="])
    writer.writerow(["Niveau", "Séances", "Présences", "Absences", "Retards", "Taux (%)"])
    try:
        att_rows = db.execute(text("""
            SELECT
                COALESCE(s.level, 'Non défini') AS niveau,
                COUNT(*) AS total,
                SUM(CASE WHEN a.status='PRESENT' THEN 1 ELSE 0 END) AS present,
                SUM(CASE WHEN a.status='ABSENT' THEN 1 ELSE 0 END) AS absent,
                SUM(CASE WHEN a.status='LATE' THEN 1 ELSE 0 END) AS late
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.tenant_id = :tid AND a.date >= CURRENT_DATE - 30
            GROUP BY s.level ORDER BY s.level
        """), {"tid": tenant_id}).mappings().all()
        for r in att_rows:
            total = int(r["total"] or 0)
            present = int(r["present"] or 0)
            rate = round(present / total * 100, 1) if total > 0 else 0
            writer.writerow([
                csv_safe(r["niveau"]), total, present,
                int(r["absent"] or 0), int(r["late"] or 0), f"{rate}%"
            ])
    except Exception as exc:
        raise _indicator_unavailable("export_ministry_csv", exc) from exc

    writer.writerow([])

    # ── Section 4 : Synthèse financière ─────────────────────────────────────────
    writer.writerow(["=== SECTION 4 : SYNTHÈSE FINANCIÈRE ==="])
    writer.writerow(["Statut facture", "Nombre", f"Montant ({currency})"])
    try:
        inv_rows = db.execute(text("""
            SELECT status, COUNT(*) AS cnt, COALESCE(SUM(total_amount),0) AS total
            FROM invoices WHERE tenant_id = :tid
            GROUP BY status ORDER BY status
        """), {"tid": tenant_id}).mappings().all()
        for r in inv_rows:
            writer.writerow([r["status"], int(r["cnt"]), f"{float(r['total']):,.0f}"])
    except Exception as exc:
        raise _indicator_unavailable("export_ministry_csv", exc) from exc

    writer.writerow([])

    # ── Section 5 : Liste nominative ────────────────────────────────────────────
    writer.writerow(["=== SECTION 5 : LISTE NOMINATIVE DES ÉLÈVES ==="])
    writer.writerow([
        "Matricule", "Nom", "Prénom", "Sexe", "Date de naissance",
        "Niveau", "Classe", "Statut"
    ])
    try:
        student_rows = db.execute(text("""
            SELECT registration_number, last_name, first_name, gender,
                   date_of_birth, level, class_name, status
            FROM students
            WHERE tenant_id = :tid AND status = 'ACTIVE'
            ORDER BY level, last_name, first_name
        """), {"tid": tenant_id}).mappings().all()
        for s in student_rows:
            dob = s["date_of_birth"].strftime("%d/%m/%Y") if s["date_of_birth"] else ""
            writer.writerow([
                csv_safe(s["registration_number"]), csv_safe(s["last_name"]), csv_safe(s["first_name"]),
                "M" if s["gender"] == "MALE" else "F",
                dob, csv_safe(s["level"]), csv_safe(s["class_name"]), s["status"] or ""
            ])
    except Exception as exc:
        raise _indicator_unavailable("export_ministry_csv", exc) from exc

    # Stream the response
    output.seek(0)
    content = output.getvalue()
    date_str = datetime.now().strftime("%Y%m%d")
    filename = f"rapport_ministere_{date_str}.csv"
    return StreamingResponse(
        iter([content.encode("utf-8-sig")]),  # ajoute le BOM attendu par Excel
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


# ANALYTICS-MOCK-01 (2026-11-23) : POST /analytics/cash-flow-forecast/ retirée. Elle renvoyait une
# projection codée en dur (5000 / 5200 / 5500…) présentée comme une prévision, et plus aucun écran
# ne l'appelle. Aucun modèle de prévision ni module de dépenses n'existe ; une route qui ne
# répondrait que 501 n'a pas sa place dans l'API (même traitement que /ai/generate/, #530).


# =============================================================================
# E-LEARNING COURSES  /analytics/elearning/courses/
# =============================================================================
from pydantic import BaseModel

class CourseCreate(BaseModel):
    title: str
    description: Optional[str] = None
    subject_id: Optional[str] = None
    level_id: Optional[str] = None
    status: str = "draft"
    is_published: bool = False
    duration_hours: Optional[float] = None


class CourseUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    subject_id: Optional[str] = None
    level_id: Optional[str] = None
    status: Optional[str] = None
    is_published: Optional[bool] = None
    duration_hours: Optional[float] = None


@router.get("/elearning/courses/")
def list_elearning_courses(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """List all e-learning courses for the tenant."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text("""
        SELECT c.id, c.tenant_id, c.title, c.description, c.subject_id, c.level_id,
               c.teacher_id, c.status, c.is_published, c.thumbnail_url,
               c.duration_hours, c.created_at, c.updated_at,
               s.name as subject_name, l.name as level_name,
               COALESCE(e.enrolled_count, 0) as enrolled_count
        FROM elearning_courses c
        LEFT JOIN subjects s ON s.id = c.subject_id AND s.tenant_id = c.tenant_id
        LEFT JOIN levels l ON l.id = c.level_id AND l.tenant_id = c.tenant_id
        LEFT JOIN (
            -- 2026-11-12 : élèves ayant terminé au moins une leçon du cours
            -- (elearning_enrollments n'est alimentée par aucune route).
            SELECT ls.course_id, COUNT(DISTINCT p.student_id) AS enrolled_count
              FROM elearning_lesson_progress p
              JOIN elearning_lessons ls ON ls.id = p.lesson_id AND ls.tenant_id = p.tenant_id
             WHERE p.tenant_id = :tid
             GROUP BY ls.course_id
        ) e ON e.course_id = c.id
        WHERE c.tenant_id = :tid
        ORDER BY c.created_at DESC
    """), {"tid": tenant_id}).mappings().all()
    return [dict(r) for r in rows]


@router.post("/elearning/courses/", status_code=201)
def create_elearning_course(
    body: CourseCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Create a new e-learning course."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    # 2026-11-11 (CRAWL-W) : matière et niveau d'un autre établissement passaient.
    ensure_refs_in_tenant(db, tenant_id, ("subjects", body.subject_id), ("levels", body.level_id))
    row = db.execute(text("""
        INSERT INTO elearning_courses
            (tenant_id, title, description, subject_id, level_id, teacher_id,
             status, is_published, duration_hours, created_at)
        VALUES
            (:tid, :title, :desc, :subject_id, :level_id, :teacher_id,
             :status, :is_published, :duration_hours, NOW())
        RETURNING id, tenant_id, title, description, subject_id, level_id,
                  teacher_id, status, is_published, duration_hours, created_at
    """), {
        "tid": tenant_id, "title": body.title, "desc": body.description,
        "subject_id": body.subject_id, "level_id": body.level_id,
        "teacher_id": str(user_id) if user_id else None,
        "status": body.status, "is_published": body.is_published,
        "duration_hours": body.duration_hours,
    }).mappings().first()
    db.commit()
    return dict(row)


@router.put("/elearning/courses/{course_id}/")
def update_elearning_course(
    course_id: UUID,
    body: CourseUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Update an e-learning course."""
    from fastapi import HTTPException
    from app.api.v1.endpoints.academic.elearning import _course, _require_course_manager
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # 2026-11-12 : un enseignant ne modifie que ses propres cours.
    _require_course_manager(current_user, _course(db, tenant_id, course_id))
    course_id = str(course_id)
    updates = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    ensure_refs_in_tenant(db, tenant_id, ("subjects", updates.get("subject_id")), ("levels", updates.get("level_id")))

    set_clauses = ", ".join(f"{k} = :{k}" for k in updates)
    updates.update({"id": course_id, "tid": tenant_id, "now": datetime.now(timezone.utc)})

    row = db.execute(text(f"""
        UPDATE elearning_courses
        SET {set_clauses}, updated_at = :now
        WHERE id = :id AND tenant_id = :tid
        RETURNING id, title, status, is_published, updated_at
    """), updates).mappings().first()

    if not row:
        raise HTTPException(status_code=404, detail="Course not found")
    db.commit()
    return dict(row)


@router.delete("/elearning/courses/{course_id}/", status_code=204)
def delete_elearning_course(
    course_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:write")),
):
    """Delete an e-learning course (its modules, lessons and progress cascade).

    2026-11-12 : un enseignant ne supprime que ses propres cours ; 404 sur un
    cours inconnu (avant : 204 silencieux) ; suppression journalisée."""
    from app.api.v1.endpoints.academic.elearning import _course, _require_course_manager
    from app.utils.audit import log_audit
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    course = _course(db, tenant_id, course_id)
    _require_course_manager(current_user, course)
    db.execute(text("DELETE FROM elearning_courses WHERE id = :id AND tenant_id = :tid"),
               {"id": str(course_id), "tid": tenant_id})
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="DELETE_ELEARNING_COURSE",
              resource_type="ELEARNING_COURSE", resource_id=str(course_id), details={"title": course["title"]})
    db.commit()
    return None


@router.get("/elearning/courses/{course_id}/modules/")
def list_course_modules(
    course_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """List modules for a specific course."""
    from fastapi import HTTPException
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    course = db.execute(
        text("SELECT id FROM elearning_courses WHERE id = :cid AND tenant_id = :tid"),
        {"cid": course_id, "tid": tenant_id},
    ).first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    rows = db.execute(text("""
        SELECT id, course_id, title, description, order_index, created_at
        FROM elearning_modules
        WHERE course_id = :cid
        ORDER BY order_index ASC
    """), {"cid": course_id}).mappings().all()
    return [dict(r) for r in rows]


@router.get("/elearning/enrollments/")
def list_course_enrollments(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("homework:read")),
):
    """Participations aux cours de l'établissement, déduites de la progression.

    2026-11-12 : lisait `elearning_enrollments`, qu'aucune route n'alimente —
    les statistiques de /admin/elearning (inscriptions, élèves actifs)
    affichaient toujours 0. Un élève « participe » à un cours dès qu'il y a
    terminé une leçon ; `enrolled_at` = première leçon terminée,
    `progress_pct` = leçons publiées terminées / leçons publiées,
    `completed_at` = dernière leçon terminée quand le cours est fini.
    `student_id` est l'identifiant de la fiche élève (students.id)."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    scope_sql, scope_binds = student_scope_and(db, tenant_id, current_user, "d.student_id", tag="elc")
    rows = db.execute(text(f"""
        WITH published AS (
            SELECT course_id, COUNT(*) AS total
              FROM elearning_lessons WHERE tenant_id = :tid AND is_published
             GROUP BY course_id
        ), done AS (
            SELECT ls.course_id, p.student_id, COUNT(*) AS done,
                   MIN(p.completed_at) AS first_done, MAX(p.completed_at) AS last_done
              FROM elearning_lesson_progress p
              JOIN elearning_lessons ls ON ls.id = p.lesson_id AND ls.tenant_id = p.tenant_id
             WHERE p.tenant_id = :tid AND ls.is_published
             GROUP BY ls.course_id, p.student_id
        )
        SELECT d.course_id, d.student_id, d.first_done AS enrolled_at,
               LEAST(100, (100 * d.done) / NULLIF(pub.total, 0)) AS progress_pct,
               CASE WHEN d.done >= pub.total THEN d.last_done END AS completed_at,
               c.title AS course_title
          FROM done d
          JOIN published pub ON pub.course_id = d.course_id
          JOIN elearning_courses c ON c.id = d.course_id AND c.tenant_id = :tid
         WHERE TRUE{scope_sql}
         ORDER BY d.first_done DESC
    """).bindparams(*scope_binds), {"tid": tenant_id}).mappings().all()
    return [{"id": f"{r['course_id']}:{r['student_id']}", **dict(r)} for r in rows]


# =============================================================================
# ACHIEVEMENT DEFINITIONS  /analytics/achievement-definitions/ (alias)
# =============================================================================

@router.get("/risk-scores/summary/")
def get_analytics_risk_summary(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    term_id: Optional[str] = None,
):
    """Tenant-wide counts of recorded risk scores, without a 100-row limit.

    The stored table has no verified academic term association: this endpoint
    intentionally does NOT claim to represent the currently selected term.
    Unknown and null-score records must never inflate the LOW count.
    """
    if term_id is not None:
        raise HTTPException(status_code=422, detail=(
            "Academic term filtering is not supported for recorded risk scores"
        ))
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Périmètre par cycle (B2e) : seuls les scores des élèves du périmètre sont comptés.
    risk_scope, risk_binds = student_scope_and(db, tenant_id, current_user, "student_risk_scores.student_id", tag="arss")
    row = db.execute(text(f"""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE risk_level = 'CRITICAL'
                AND risk_score IS NOT NULL) AS critical,
            COUNT(*) FILTER (WHERE risk_level = 'HIGH'
                AND risk_score IS NOT NULL) AS high,
            COUNT(*) FILTER (WHERE risk_level = 'MODERATE'
                AND risk_score IS NOT NULL) AS moderate,
            COUNT(*) FILTER (WHERE risk_level = 'LOW'
                AND risk_score IS NOT NULL) AS low,
            COUNT(*) FILTER (WHERE risk_score IS NULL
                OR risk_level IS NULL
                OR risk_level NOT IN ('CRITICAL', 'HIGH', 'MODERATE', 'LOW')) AS unknown
        FROM student_risk_scores
        WHERE tenant_id = :tid{risk_scope}
    """).bindparams(*risk_binds), {"tid": tenant_id}).mappings().one()
    return {
        "total": int(row["total"]),
        "critical": int(row["critical"]),
        "high": int(row["high"]),
        "moderate": int(row["moderate"]),
        "low": int(row["low"]),
        "unknown": int(row["unknown"]),
        "scope": "recorded_scores",
    }


@router.get("/risk-scores/")
def get_analytics_risk_scores(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("analytics:read")),
    student_ids: Optional[str] = Query(None),
    term_id: Optional[str] = None,
):
    """Risk scores for students — wrapper around student_risk_scores table."""
    if term_id is not None:
        raise HTTPException(status_code=422, detail=(
            "Academic term filtering is not supported for recorded risk scores"
        ))
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    params: Dict[str, Any] = {"tid": tenant_id}
    where = ["sr.tenant_id = :tid"]
    # Périmètre par cycle (B2e) : un élève hors périmètre n'apparaît pas, même demandé par identifiant.
    risk_scope, risk_binds = student_scope_and(db, tenant_id, current_user, "sr.student_id", tag="arsl")
    if risk_scope:
        where.append(risk_scope[len(" AND "):])

    if student_ids:
        ids = [s.strip() for s in student_ids.split(",") if s.strip()]
        if ids:
            where.append("sr.student_id = ANY(:ids)")
            params["ids"] = ids

    rows = db.execute(text(f"""
        SELECT sr.student_id, sr.risk_level, sr.risk_score, sr.factors AS risk_factors,
               sr.calculated_at, u.first_name, u.last_name
        FROM student_risk_scores sr
        LEFT JOIN users u ON u.id = sr.student_id
        WHERE {" AND ".join(where)}
        ORDER BY sr.risk_score DESC
        LIMIT 100
    """).bindparams(*risk_binds), params).mappings().all()
    return [dict(r) for r in rows]
