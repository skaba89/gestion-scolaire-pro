from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime, timezone

from app.core.database import get_db
from app.core.security import require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.schemas.audit import AuditLog
import logging
import uuid

logger = logging.getLogger(__name__)

router = APIRouter()


def _naive_utc(value: datetime) -> datetime:
    """created_at est stocké en UTC sans fuseau."""
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _like(value: str) -> str:
    """Échappe les jokers de LIKE."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/", response_model=List[AuditLog])
def list_audit_logs(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    user_id: Optional[str] = None,
    action: Optional[str] = None,
    action_prefix: Optional[str] = Query(None, max_length=50, description="CREATE : CREATE et CREATE_*"),
    resource_type: Optional[str] = None,
    severity: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    search: Optional[str] = Query(None, max_length=100, description="Action, type, nom ou e-mail de l'auteur"),
):
    """Journal de l'établissement. Le total filtré est dans l'en-tête X-Total-Count."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    where_clauses = ["a.tenant_id = :tenant_id"]
    params: Dict[str, Any] = {"tenant_id": tenant_id}

    if user_id:
        where_clauses.append("a.user_id = :user_id")
        params["user_id"] = user_id
    if action:
        where_clauses.append("a.action = :action")
        params["action"] = action
    if action_prefix:
        where_clauses.append("(a.action = :prefix OR a.action LIKE :prefix_like ESCAPE '\\')")
        params["prefix"] = action_prefix
        params["prefix_like"] = _like(action_prefix + "_") + "%"
    if resource_type:
        where_clauses.append("a.resource_type = :resource_type")
        params["resource_type"] = resource_type
    if severity:
        where_clauses.append("a.severity = :severity")
        params["severity"] = severity.upper()
    if start_date:
        where_clauses.append("a.created_at >= :start_date")
        params["start_date"] = _naive_utc(start_date)
    if end_date:
        where_clauses.append("a.created_at <= :end_date")
        params["end_date"] = _naive_utc(end_date)
    if search and search.strip():
        where_clauses.append("""(
            LOWER(a.action) LIKE :search ESCAPE '\\' OR LOWER(a.resource_type) LIKE :search ESCAPE '\\'
            OR a.user_id IN (
                SELECT CAST(s.id AS VARCHAR(36)) FROM users s
                WHERE s.tenant_id = :tenant_id
                  AND LOWER(COALESCE(s.first_name, '') || ' ' || COALESCE(s.last_name, '') || ' ' || s.email)
                      LIKE :search ESCAPE '\\'
            )
        )""")
        params["search"] = f"%{_like(search.strip().lower())}%"

    where_sql = " AND ".join(where_clauses)
    total = db.execute(text(f"SELECT COUNT(*) FROM audit_logs a WHERE {where_sql}"), params).scalar() or 0
    response.headers["X-Total-Count"] = str(total)

    # Auteur joint après la pagination, et seulement s'il appartient à l'établissement : un compte
    # supprimé ou de la plateforme garde son user_id, sans nom.
    rows = db.execute(text(f"""
        SELECT l.*, u.email AS user_email,
               COALESCE(NULLIF(TRIM(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '')), ''),
                        CASE WHEN l.user_id LIKE 'kiosk:%' THEN 'Borne de pointage'
                             WHEN l.user_id LIKE 'system:%' THEN 'Traitement automatique'
                             WHEN l.user_id = 'public' THEN 'Formulaire public' END) AS user_name
        FROM (
            SELECT a.id, a.tenant_id, a.user_id, a.action, COALESCE(a.severity, 'INFO') AS severity,
                   a.resource_type, a.resource_id, a.details, a.ip_address, a.user_agent, a.created_at
            FROM audit_logs a
            WHERE {where_sql}
            ORDER BY a.created_at DESC, a.id
            LIMIT :limit OFFSET :offset
        ) l
        LEFT JOIN users u ON CAST(u.id AS VARCHAR(36)) = l.user_id AND u.tenant_id = l.tenant_id
        ORDER BY l.created_at DESC, l.id
    """), {**params, "limit": page_size, "offset": (page - 1) * page_size}).mappings().all()
    return rows


# ─── Audit log creation (POST /audit/ and POST /audit/log) ────────────────────

# Entrées envoyées par le navigateur : toujours préfixées CLIENT_ en base, pour
# qu'un compte ayant audit:write ne puisse pas fabriquer une entrée qui se
# confond avec celles du serveur (« LOGIN », « UPDATE_SETTINGS »…).
CLIENT_ACTION_PREFIX = "CLIENT_"
_MAX_DETAILS_BYTES = 10_000


class AuditLogCreate(BaseModel):
    action: str = Field(..., pattern=r"^[A-Z][A-Z0-9_]{1,40}$")
    severity: Optional[str] = Field("INFO", pattern=r"^(INFO|WARNING|ERROR|CRITICAL)$")
    # Colonne NOT NULL : sans valeur par défaut, une entrée sans type tombait en 500.
    resource_type: str = Field("CLIENT", max_length=50)
    resource_id: Optional[str] = Field(None, max_length=255)
    details: Optional[Dict[str, Any]] = None

    @field_validator("details")
    @classmethod
    def _bound_details(cls, v):
        import json

        if v is not None and len(json.dumps(v, default=str)) > _MAX_DETAILS_BYTES:
            raise ValueError("details trop volumineux (10 Ko max).")
        return v


def _insert_client_audit_log(body: AuditLogCreate, request: Request, db: Session, current_user: dict) -> dict:
    import json

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    action = body.action if body.action.startswith(CLIENT_ACTION_PREFIX) else f"{CLIENT_ACTION_PREFIX}{body.action}"
    row = db.execute(text("""
        INSERT INTO audit_logs (id, tenant_id, user_id, action, severity, resource_type, resource_id, details, ip_address, user_agent, created_at, updated_at)
        VALUES (:id, :tenant_id, :user_id, :action, :severity, :resource_type, :resource_id, :details, :ip_address, :user_agent, NOW(), NOW())
        RETURNING id, tenant_id, user_id, action, COALESCE(severity, 'INFO') as severity, resource_type, resource_id, details, ip_address, user_agent, created_at
    """), {
        # audit_logs.id n'a pas de valeur par défaut en base : sans lui, chaque
        # appel échouait en 500 (NotNullViolation) depuis l'origine.
        "id": str(uuid.uuid4()),
        "tenant_id": tenant_id,
        "user_id": current_user.get("id"),
        "action": action[:50],
        "severity": body.severity or "INFO",
        "resource_type": body.resource_type,
        "resource_id": body.resource_id,
        "details": json.dumps(body.details) if body.details else None,
        "ip_address": None,
        "user_agent": None,
    }).mappings().first()
    db.commit()
    return dict(row)


@router.post("/", status_code=201)
def create_audit_log(
    body: AuditLogCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Create a new audit log entry. POST /audit/"""
    return _insert_client_audit_log(body, request, db, current_user)


# =============================================================================
# DATA QUALITY endpoints  GET/POST /audit/data-quality/
# =============================================================================

class DataQualityResolve(BaseModel):
    is_resolved: bool
    resolved_at: Optional[str] = None


@router.get("/data-quality/")
def list_data_quality_anomalies(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:read")),
    is_resolved: Optional[bool] = Query(None),
    ordering: str = Query("-detected_at"),
    category: Optional[str] = None,
):
    """List data quality anomalies for the current tenant."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    where = ["tenant_id = :tenant_id"]
    params: Dict[str, Any] = {"tenant_id": tenant_id}

    if is_resolved is not None:
        where.append("is_resolved = :is_resolved")
        params["is_resolved"] = is_resolved
    if category:
        where.append("category = :category")
        params["category"] = category

    # Safe ordering (whitelist)
    order_col = "detected_at"
    order_dir = "DESC"
    if ordering and ordering.lstrip("-") in ("detected_at", "severity", "category", "title", "affected_count"):
        order_col = ordering.lstrip("-")
        order_dir = "ASC" if not ordering.startswith("-") else "DESC"

    sql = text(f"""
        SELECT id, tenant_id, category, severity, title, description,
               resource_type, resource_id, affected_count,
               is_resolved, resolved_by, resolved_at, detected_at, updated_at
        FROM data_quality_anomalies
        WHERE {" AND ".join(where)}
        ORDER BY {order_col} {order_dir}
        LIMIT 200
    """)
    rows = db.execute(sql, params).mappings().all()
    return [dict(r) for r in rows]


@router.post("/data-quality/run-checks/", status_code=200)
def run_data_quality_checks(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Run automated data quality checks and persist any new anomalies found."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    now = datetime.now(timezone.utc)
    issues_found = []

    checks = [
        {
            "category": "students",
            "severity": "high",
            "title": "Élèves sans classe assignée",
            "description": "Des élèves sont inscrits mais n'ont pas de classe assignée pour l'année en cours.",
            "sql": """
                SELECT COUNT(*) as cnt FROM students s
                LEFT JOIN enrollments e ON e.student_id = s.id
                WHERE s.tenant_id = :tid AND e.id IS NULL AND s.status = 'active'
            """,
            "resource_type": "students",
        },
        {
            "category": "finance",
            "severity": "medium",
            "title": "Factures sans montant",
            "description": "Des factures ont un montant total de zéro ou nul.",
            "sql": """
                SELECT COUNT(*) as cnt FROM invoices
                WHERE tenant_id = :tid AND (total_amount IS NULL OR total_amount = 0)
                  AND status != 'cancelled'
            """,
            "resource_type": "invoices",
        },
        {
            "category": "academic",
            "severity": "low",
            "title": "Classes sans enseignant assigné",
            "description": "Des classes n'ont aucun enseignant assigné dans l'emploi du temps.",
            "sql": """
                SELECT COUNT(*) as cnt FROM classrooms c
                LEFT JOIN teacher_assignments ta ON ta.classroom_id = c.id
                WHERE c.tenant_id = :tid AND ta.id IS NULL
            """,
            "resource_type": "classrooms",
        },
    ]

    for check in checks:
        try:
            row = db.execute(text(check["sql"]), {"tid": tenant_id}).mappings().first()
            count = int(row["cnt"]) if row else 0
            if count > 0:
                # Check if anomaly already exists (unresolved)
                existing = db.execute(text("""
                    SELECT id FROM data_quality_anomalies
                    WHERE tenant_id = :tid AND title = :title AND is_resolved = FALSE
                """), {"tid": tenant_id, "title": check["title"]}).mappings().first()

                if not existing:
                    db.execute(text("""
                        INSERT INTO data_quality_anomalies
                        (tenant_id, category, severity, title, description, resource_type, affected_count, detected_at)
                        VALUES (:tid, :cat, :sev, :title, :desc, :rt, :cnt, :now)
                    """), {
                        "tid": tenant_id, "cat": check["category"],
                        "sev": check["severity"], "title": check["title"],
                        "desc": check["description"], "rt": check["resource_type"],
                        "cnt": count, "now": now,
                    })
                    issues_found.append(check["title"])
        except Exception as e:
            logger.warning("Data quality check failed for '%s': %s", check["title"], e)

    db.commit()
    return {
        "status": "ok",
        "checks_run": len(checks),
        "issues_found": len(issues_found),
        "new_anomalies": issues_found,
    }


@router.patch("/data-quality/{anomaly_id}/")
def resolve_data_quality_anomaly(
    anomaly_id: str,
    body: DataQualityResolve,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Mark a data quality anomaly as resolved."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    user_id = current_user.get("id")
    now = datetime.now(timezone.utc)

    row = db.execute(text("""
        UPDATE data_quality_anomalies
        SET is_resolved = :resolved,
            resolved_by = :user_id,
            resolved_at = :resolved_at,
            updated_at = :now
        WHERE id = :id AND tenant_id = :tid
        RETURNING id, is_resolved, resolved_at, updated_at
    """), {
        "resolved": body.is_resolved,
        "user_id": user_id,
        "resolved_at": body.resolved_at or now.isoformat(),
        "now": now,
        "id": anomaly_id,
        "tid": tenant_id,
    }).mappings().first()

    if not row:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Anomaly not found")

    db.commit()
    return dict(row)


@router.post("/log", status_code=201)
def create_audit_log_alias(
    body: AuditLogCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("audit:write")),
):
    """Create a new audit log entry. POST /audit/log — alias for POST /audit/"""
    return _insert_client_audit_log(body, request, db, current_user)
