"""
Academy Guinéenne — Global Search API
====================================
Full-text search across all tenant resources: students, teachers,
payments, homework, events, and more.

Uses PostgreSQL's built-in full-text search (tsvector / plainto_tsquery)
for fast, accent-insensitive, multi-language search.

Endpoint: GET /api/v1/search/?q=<query>&types=students,teachers&limit=20
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from slowapi import Limiter
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.client_ip import get_client_ip
from app.core.cycle_scope import has_cycle_assignment, scoped_class_ids, student_scope_clause
from app.core.database import get_db
from app.core.security import get_current_user
from app.core.tenant_resolution import resolve_current_tenant_id

logger = logging.getLogger(__name__)
router = APIRouter()
# Audit finding (round 2, High): this endpoint ran every full-text search
# straight to Postgres across up to a dozen tables with no rate limit at
# all — a single authenticated user (or a leaked/replayed token) could
# hammer it as fast as the network allows. 30/minute is generous for a
# human typing in a search box (debounced client-side) while still
# bounding the worst case, same mechanism already used across this file's
# sibling endpoints (payments.py, auth.py — Limiter(key_func=get_client_ip),
# proxy-aware since 2026-08-28, see app/core/client_ip.py).
limiter = Limiter(key_func=get_client_ip)

# ─── Searchable resource types ────────────────────────────────────────────────

# Rôles autorisés à chercher parmi les élèves de l'établissement (SEARCH-STUDENTS-01).
STUDENT_SEARCH_ROLES = frozenset({
    "SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD",
    "SECRETARY", "STAFF", "ACCOUNTANT", "TEACHER",
})

RESOURCE_CONFIGS = {
    "students": {
        "table": "students",
        "label": "Élève",
        # SEARCH-STUDENTS-01 : la colonne s'appelle registration_number
        # (student_number n'existe pas : la recherche d'élèves échouait).
        "fields": ["first_name", "last_name", "registration_number", "email"],
        "display": "first_name || ' ' || last_name",
        "subtitle": "registration_number",
        "icon": "GraduationCap",
        "route_template": "/{tenant}/admin/students/{id}",
    },
    "teachers": {
        "table": "users",
        "label": "Enseignant",
        "fields": ["first_name", "last_name", "email", "username"],
        "display": "first_name || ' ' || last_name",
        "subtitle": "email",
        "icon": "BookOpen",
        "route_template": "/{tenant}/admin/teachers/{id}",
        "join_filter": """
            INNER JOIN user_roles ur ON ur.user_id = users.id
            WHERE ur.role = 'TEACHER' AND
        """,
    },
    "payments": {
        "table": "payments",
        "label": "Paiement",
        "fields": ["reference", "notes"],
        "display": "COALESCE(reference, 'Paiement #' || SUBSTRING(id::text, 1, 8))",
        "subtitle": "trim_scale(amount::numeric)::text || ' GNF'",
        "icon": "CreditCard",
        "route_template": "/{tenant}/admin/finances",
    },
    "subjects": {
        "table": "subjects",
        "label": "Matière",
        "fields": ["name", "code", "description"],
        "display": "name",
        "subtitle": "code",
        "icon": "BookMarked",
        "route_template": "/{tenant}/admin/subjects",
    },
    "levels": {
        "table": "levels",
        "label": "Niveau",
        "fields": ["name", "code"],
        "display": "name",
        "subtitle": "code",
        "icon": "Layers",
        "route_template": "/{tenant}/admin/levels",
    },
}


def _build_search_query(
    resource_type: str,
    config: dict,
    query: str,
    tenant_id: str,
    limit: int,
) -> tuple[str, dict]:
    """Build a parameterized full-text search SQL query for a resource type."""
    table = config["table"]
    display_expr = config["display"]
    subtitle_expr = config.get("subtitle", "NULL")
    label = config["label"]
    icon = config.get("icon", "Search")

    # Build the WHERE clause for full-text search using ILIKE for simplicity
    # (upgrade to tsvector for large datasets)
    ilike_conditions = " OR ".join(
        f"{table}.{field} ILIKE :query" for field in config["fields"]
        if field not in ["amount::text"]  # skip computed fields
    )

    # Handle special join for teachers
    join_clause = ""
    where_prefix = "WHERE"
    if "join_filter" in config:
        join_clause = config["join_filter"]
        where_prefix = "AND"

    sql = f"""
        SELECT
            {table}.id::text AS id,
            :resource_type AS resource_type,
            :label AS label,
            :icon AS icon,
            ({display_expr}) AS display_name,
            ({subtitle_expr}) AS subtitle,
            {table}.created_at AS created_at
        FROM {table}
        {join_clause}
        {where_prefix} {table}.tenant_id = :tenant_id
          AND ({ilike_conditions})
        ORDER BY {table}.created_at DESC
        LIMIT :limit
    """

    params = {
        "resource_type": resource_type,
        "label": label,
        "icon": icon,
        "tenant_id": tenant_id,
        "query": f"%{query}%",
        "limit": limit,
    }

    return sql, params


def _search_scoped_students(db: Session, tenant_id: str, query: str, limit: int, class_ids: list) -> list[dict]:
    """Recherche d'élèves d'un compte restreint par cycle (lot B2b).

    Requête ORM (et non le SQL brut de ``RESOURCE_CONFIGS``) : elle applique le
    périmètre avec la brique commune ``student_scope_clause``, avant la limite."""
    from sqlalchemy import or_
    from app.models.student import Student

    pattern = f"%{query}%"
    rows = (
        db.query(Student)
        .filter(
            Student.tenant_id == tenant_id,
            student_scope_clause(Student.id, class_ids, tenant_id=tenant_id),
            or_(
                Student.first_name.ilike(pattern), Student.last_name.ilike(pattern),
                Student.registration_number.ilike(pattern), Student.email.ilike(pattern),
            ),
        )
        .order_by(Student.created_at.desc())
        .limit(limit)
        .all()
    )
    config = RESOURCE_CONFIGS["students"]
    return [
        {
            "id": str(row.id),
            "resource_type": "students",
            "label": config["label"],
            "icon": config["icon"],
            "display_name": f"{row.first_name} {row.last_name}",
            "subtitle": row.registration_number,
            "created_at": str(row.created_at) if row.created_at else None,
        }
        for row in rows
    ]


@router.get("/")
@limiter.limit("30/minute")
def global_search(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100, description="Search query (min 2 characters)"),
    types: Optional[str] = Query(None, description="Comma-separated resource types. Default: all"),
    limit: int = Query(5, ge=1, le=20, description="Max results per resource type"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """Global search across all tenant resources.

    Returns grouped results by resource type (students, teachers, payments, etc.).
    Searches are tenant-isolated — users only see their own tenant's data.

    Example: GET /search/?q=jean&types=students,teachers&limit=5
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="Contexte tenant requis")

    # Sanitize query — strip wildcards to prevent injection via ILIKE
    clean_query = q.replace("%", "").replace("_", " ").strip()
    if len(clean_query) < 2:
        raise HTTPException(
            status_code=422,
            detail="La requête de recherche doit contenir au moins 2 caractères"
        )

    # Determine which resource types to search
    if types:
        requested = [t.strip() for t in types.split(",") if t.strip()]
        # Filter to valid types only
        resource_types = [t for t in requested if t in RESOURCE_CONFIGS]
        if not resource_types:
            raise HTTPException(
                status_code=422,
                detail=f"Types invalides. Types disponibles: {list(RESOURCE_CONFIGS.keys())}"
            )
    else:
        resource_types = list(RESOURCE_CONFIGS.keys())

    # SECURITY (institutional-readiness audit, 2026-09): this endpoint had
    # no role-based filtering at all — any authenticated tenant user
    # (STUDENT, PARENT, ALUMNI included) could search "payments" and get
    # back OTHER families' payment references and amounts tenant-wide.
    # PARENT does hold payments:read, but that grant is for viewing their
    # OWN children's payments via a properly scoped endpoint elsewhere —
    # this search has no per-student ownership filter, so it must not be
    # reachable by that broader role set. Restricted to the roles that
    # actually administer payments tenant-wide (payments:write holders).
    roles = set(current_user.get("roles", []))
    if "payments" in resource_types and not (roles & {"SUPER_ADMIN", "TENANT_ADMIN", "ACCOUNTANT"}):
        resource_types = [t for t in resource_types if t != "payments"]
        if not resource_types:
            raise HTTPException(status_code=403, detail="Accès refusé à ce type de ressource")

    # Périmètre par cycle (lot B2b). Compte restreint : les paiements sont
    # retirés (aucun filtrage par cycle avant le lot B2d, même pour un
    # ACCOUNTANT), les enseignants (annuaire du personnel : /teachers/ et /users/
    # sont refusés, Q6) et les élèves sont limités à ceux des cycles du compte.
    # Matières et niveaux (structure) ne contiennent aucune donnée d'élève : inchangés.
    scope_class_ids = scoped_class_ids(db, tenant_id, current_user)
    if has_cycle_assignment(current_user) and {"payments", "teachers"} & set(resource_types):
        resource_types = [t for t in resource_types if t not in ("payments", "teachers")]
        if not resource_types:
            raise HTTPException(status_code=403, detail="Accès refusé à ce type de ressource")

    # SEARCH-STUDENTS-01 : la recherche d'élèves couvre tout l'établissement ;
    # elle est réservée au personnel. Élève, parent ou ancien élève n'y ont
    # pas accès (même mécanique que les paiements : type retiré, 403 s'il
    # était le seul demandé). Les enseignants voient déjà /students/.
    if "students" in resource_types and not (roles & STUDENT_SEARCH_ROLES):
        resource_types = [t for t in resource_types if t != "students"]
        if not resource_types:
            raise HTTPException(status_code=403, detail="Accès refusé à ce type de ressource")

    results = {}
    total_count = 0

    for resource_type in resource_types:
        config = RESOURCE_CONFIGS[resource_type]
        try:
            # Un SAVEPOINT par type : l'échec d'un type (journalisé ci-dessous)
            # n'interrompt pas la transaction, ni donc les types suivants.
            with db.begin_nested():
                if resource_type == "students" and scope_class_ids is not None:
                    items = _search_scoped_students(db, tenant_id, clean_query, limit, scope_class_ids)
                else:
                    sql, params = _build_search_query(
                        resource_type, config, clean_query, tenant_id, limit
                    )
                    rows = db.execute(text(sql), params).mappings().fetchall()
                    items = [dict(row) for row in rows]

                # Convert datetime objects to strings
                for item in items:
                    if item.get("created_at"):
                        item["created_at"] = str(item["created_at"])

                results[resource_type] = {
                    "label": config["label"],
                    "icon": config.get("icon", "Search"),
                    "items": items,
                    "count": len(items),
                }
                total_count += len(items)
        except Exception as exc:
            logger.error("Search failed for %s: %s", resource_type, exc)
            results[resource_type] = {
                "label": config["label"],
                "items": [],
                "count": 0,
                "error": "Recherche indisponible",
            }

    return {
        "query": clean_query,
        "total": total_count,
        "results": results,
        "types_searched": resource_types,
    }


@router.get("/types/")
def list_searchable_types(
    current_user: dict = Depends(get_current_user),
):
    """List all searchable resource types."""
    return {
        "types": [
            {
                "key": key,
                "label": config["label"],
                "icon": config.get("icon", "Search"),
            }
            for key, config in RESOURCE_CONFIGS.items()
        ]
    }
