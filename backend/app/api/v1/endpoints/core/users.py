"""Users endpoints — full CRUD + role management"""
from typing import Literal, Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from uuid import UUID
import math

from app.core.database import get_db, reset_tenant_context, switch_tenant_context
from app.core.tenant_resolution import find_user_by_email_in_any_tenant
from app.core.security import get_current_user, require_permission, ROLE_PERMISSIONS
from app.core.config import settings
from app.utils.audit import log_audit
from app.models import Student, User, UserRole
from app.services import capacity
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


# ─── Schemas (inline for simplicity) ─────────────────────────────────────────

class UserOut(BaseModel):
    id: str
    email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: bool
    roles: List[str] = []
    avatar_url: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


class UserCreate(BaseModel):
    email: EmailStr
    first_name: str = Field(min_length=1, max_length=255)
    last_name: str = Field(min_length=1, max_length=255)
    password: Optional[str] = None
    roles: List[str] = Field(min_length=1)


class UserUpdate(BaseModel):
    first_name: Optional[str] = Field(default=None, max_length=255)
    last_name: Optional[str] = Field(default=None, max_length=255)
    email: Optional[EmailStr] = None
    is_active: Optional[bool] = None
    avatar_url: Optional[str] = Field(default=None, max_length=500)


class RoleUpdateRequest(BaseModel):
    roles: List[str]


class ToggleStatusRequest(BaseModel):
    is_active: bool


def _user_params(sql):
    """Bind UUIDs consistently on PostgreSQL and SQLite (hex storage)."""
    return text(sql).bindparams(
        bindparam("user_id", type_=User.id.type),
        bindparam("tenant_id", type_=User.tenant_id.type),
    )


# ─── Routes ──────────────────────────────────────────────────────────────────

@router.get("/me/")
def read_users_me(
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user)
):
    """Return the currently authenticated user's profile with full context from DB."""
    user_id = current_user.get("id")

    # SECURITY (restricted-DB-role auth fix, docs/POSTGRES_APP_ROLE.md):
    # /users/me/ is in TenantMiddleware's own public_paths list ("resolves
    # its own tenant, not via RLS context from this middleware") - meaning
    # get_db()'s session here carries NO tenant context at all. The raw SQL
    # below queries `users`/`user_roles` by user_id with no tenant filter,
    # trusting RLS alone for correctness - under a role that actually
    # enforces it (NOSUPERUSER NOBYPASSRLS), a tenant-scoped user's own row
    # was invisible to their own profile lookup, silently falling back to
    # JWT-only data (tenant: null) instead of a real error. get_current_user()
    # has already resolved this user's real tenant_id; use it here.
    if not settings.is_sqlite:
        tenant_id = current_user.get("tenant_id")
        if tenant_id:
            switch_tenant_context(db, tenant_id)
        else:
            reset_tenant_context(db)

    # 1. Fetch user data from DB (lenient on tenant_id for first login)
    # NOTE: must_change_password may not exist yet (pending Alembic migration).
    # Try full query first; fall back to query without that column.
    try:
        sql_user = text("""
            SELECT 
                CAST(u.id AS VARCHAR) AS id, u.email, u.first_name, u.last_name, 
                u.is_active, u.avatar_url, u.created_at, u.tenant_id,
                t.slug as tenant_slug, t.name as tenant_name,
                t.settings as tenant_settings, t.type as tenant_type,
                u.mfa_enabled,
                COALESCE(u.must_change_password, false) as must_change_password
            FROM users u
            LEFT JOIN tenants t ON t.id = u.tenant_id
            WHERE u.id = :user_id
        """)
        row = db.execute(sql_user, {"user_id": user_id}).fetchone()
    except Exception:
        logger.warning("must_change_password column missing, using fallback query for /users/me/")
        sql_user = text("""
            SELECT 
                CAST(u.id AS VARCHAR) AS id, u.email, u.first_name, u.last_name, 
                u.is_active, u.avatar_url, u.created_at, u.tenant_id,
                t.slug as tenant_slug, t.name as tenant_name,
                t.settings as tenant_settings, t.type as tenant_type,
                u.mfa_enabled,
                false as must_change_password
            FROM users u
            LEFT JOIN tenants t ON t.id = u.tenant_id
            WHERE u.id = :user_id
        """)
        row = db.execute(sql_user, {"user_id": user_id}).fetchone()
    
    # 2. Fetch roles from user_roles table
    sql_roles = text("SELECT role FROM user_roles WHERE user_id = :user_id")
    role_rows = db.execute(sql_roles, {"user_id": user_id}).fetchall()
    db_roles = [r.role for r in role_rows]
    
    # 3. Consolidate roles (Token + DB)
    all_roles = list(set(current_user.get("roles", []) + db_roles))
    
    if not row:
        # Fallback to JWT data if user not yet in DB (e.g. first login)
        return {
            "user": {
                "id": user_id,
                "email": current_user.get("email"),
                "mfa_enabled": False,
                "must_change_password": False,
            },
            "profile": {
                "first_name": "",
                "last_name": "",
                "avatar_url": None,
                "must_change_password": False,
            },
            "roles": all_roles,
            "tenant": None
        }

    return {
        "user": {
            "id": row.id,
            "email": row.email,
            "mfa_enabled": bool(row.mfa_enabled) if row.mfa_enabled is not None else False,
            "must_change_password": bool(row.must_change_password) if row.must_change_password is not None else False,
        },
        "profile": {
            "first_name": row.first_name,
            "last_name": row.last_name,
            "avatar_url": row.avatar_url,
            "must_change_password": bool(row.must_change_password) if row.must_change_password is not None else False,
        },
        "roles": all_roles,
        "tenant": {
            "id": row.tenant_id,
            "slug": row.tenant_slug,
            "name": row.tenant_name,
            "type": row.tenant_type,
            "settings": row.tenant_settings if row.tenant_settings else {}
        } if row.tenant_id else None
    }


@router.get("/")
def list_users(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: Optional[str] = None,
    role: Optional[str] = None,
    is_active: Optional[bool] = None,
):
    """List all users for the current tenant (paginated)."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    # NOT current_user.get("tenant_id") directly — same class of bug as
    # reset_user_password(): a SUPER_ADMIN's JWT has tenant_id=NULL, and the
    # raw `u.tenant_id = :tenant_id` comparison below never matches any row
    # when the bind value is NULL, silently returning an empty page instead
    # of an error. resolve_current_tenant_id() falls back to the
    # X-Tenant-ID header for SUPER_ADMIN.
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    where_clauses = [
        "u.tenant_id = :tenant_id",
        # Defense-in-depth: a platform SUPER_ADMIN (tenant_id IS NULL) can
        # never match the clause above, but this makes the invariant
        # explicit and future-proof rather than relying solely on that
        # coincidence — an establishment's user management must never be
        # able to list/manage the platform account.
        "NOT EXISTS (SELECT 1 FROM user_roles ur_sa WHERE ur_sa.user_id = u.id AND ur_sa.role = 'SUPER_ADMIN')",
    ]
    params: dict = {"tenant_id": tenant_id}
    from app.core.cycle_scope import family_account_scope_sql, is_cycle_restricted, is_scoped_department_head
    from app.core.teacher_scope import is_scoped_teacher
    family_scoped = is_scoped_teacher(current_user) or is_scoped_department_head(current_user)
    if is_cycle_restricted(current_user) and not family_scoped:
        # Périmètre par cycle : un compte restreint ne liste que les comptes du personnel (au moins un
        # rôle autre qu'élève, parent ou ancien) — jamais les familles, qui relèvent d'autres cycles.
        where_clauses.append(
            "EXISTS (SELECT 1 FROM user_roles ur_st WHERE ur_st.user_id = u.id AND ur_st.tenant_id = u.tenant_id "
            "AND ur_st.role NOT IN ('STUDENT', 'PARENT', 'ALUMNI'))"
        )

    scope_binds: list = []
    if family_scoped:
        # Enseignant, chef de département : le personnel, plus les élèves de ses classes et leurs parents.
        scope_sql, scope_binds = family_account_scope_sql(db, tenant_id, current_user, "u")
        where_clauses.append(scope_sql)

    # Comptes par rôle sur tout le périmètre visible, avant la recherche et les filtres : la page
    # affichée (10 à 100 comptes) ne permet pas de les calculer côté interface.
    role_counts = {
        r.role: int(r.n)
        for r in db.execute(
            text(f"""
                SELECT ur.role AS role, COUNT(DISTINCT u.id) AS n
                FROM users u
                JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
                WHERE {" AND ".join(where_clauses)}
                GROUP BY ur.role
            """).bindparams(*scope_binds),
            params,
        )
    }

    if search:
        # Use LOWER() + LIKE for SQLite compatibility (ILIKE is PostgreSQL-only)
        where_clauses.append(
            "(LOWER(u.first_name) LIKE LOWER(:search) OR LOWER(u.last_name) LIKE LOWER(:search) OR LOWER(u.email) LIKE LOWER(:search))"
        )
        params["search"] = f"%{search}%"

    if is_active is not None:
        where_clauses.append("u.is_active = :is_active")
        params["is_active"] = is_active

    role_join = ""
    if role:
        role_join = "JOIN user_roles ur2 ON ur2.user_id = u.id AND ur2.tenant_id = u.tenant_id AND ur2.role = :role"
        params["role"] = role

    where_sql = " AND ".join(where_clauses)

    count_sql = text(f"""
        SELECT COUNT(DISTINCT u.id)
        FROM users u
        {role_join}
        WHERE {where_sql}
    """).bindparams(*scope_binds)
    total = db.execute(count_sql, params).scalar() or 0

    offset = (page - 1) * page_size
    params["limit"] = page_size
    params["offset"] = offset

    # Build SQL based on database type (PostgreSQL vs SQLite)
    if settings.is_sqlite:
        users_sql_raw = f"""
            SELECT
                CAST(u.id AS VARCHAR) AS id,
                u.email, u.first_name, u.last_name,
                u.is_active, u.avatar_url, u.created_at,
                COALESCE(
                    (SELECT GROUP_CONCAT(DISTINCT ur2.role)
                     FROM user_roles ur2 WHERE ur2.user_id = u.id AND ur2.tenant_id = u.tenant_id),
                    ''
                ) AS roles
            FROM users u
            LEFT JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            {role_join}
            WHERE {where_sql}
            GROUP BY u.id, u.email, u.first_name, u.last_name, u.is_active, u.avatar_url, u.created_at
            ORDER BY u.last_name ASC, u.first_name ASC, u.id ASC
            LIMIT :limit OFFSET :offset
        """
    else:
        users_sql_raw = f"""
            SELECT
                CAST(u.id AS VARCHAR) AS id,
                u.email, u.first_name, u.last_name,
                u.is_active, u.avatar_url, u.created_at,
                COALESCE(
                    ARRAY_AGG(DISTINCT ur.role) FILTER (WHERE ur.role IS NOT NULL),
                    ARRAY[]::text[]
                ) AS roles
            FROM users u
            LEFT JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            {role_join}
            WHERE {where_sql}
            GROUP BY u.id, u.email, u.first_name, u.last_name, u.is_active, u.avatar_url, u.created_at
            ORDER BY u.last_name ASC, u.first_name ASC, u.id ASC
            LIMIT :limit OFFSET :offset
        """
    users_sql = text(users_sql_raw).bindparams(*scope_binds)
    rows = db.execute(users_sql, params).fetchall()

    users = [
        {
            "id": r.id,
            "email": r.email,
            "first_name": r.first_name,
            "last_name": r.last_name,
            "is_active": r.is_active,
            "avatar_url": r.avatar_url,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "roles": (
                [role for role in r.roles.split(",") if role]
                if isinstance(r.roles, str)
                else (list(r.roles) if r.roles else [])
            ),
        }
        for r in rows
    ]

    return {
        "items": users,
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(total / page_size) if total > 0 else 1,
        "role_counts": role_counts,
    }


# ─── GET /users/roles/ ─── List all role assignments for the tenant ──────────
# MUST be defined BEFORE /{user_id}/ to prevent "roles" being matched as user_id

@router.get("/roles/")
def list_user_roles(
    request: Request,
    tenant_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    """GET /users/roles/ — list all user-role assignments for the current tenant."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    # Query tenant_id is retained for client compatibility, never trusted.
    tid = str(resolve_current_tenant_id(request, current_user, db))
    rows = db.execute(text("""
        SELECT ur.user_id, ur.role, ur.tenant_id, ur.created_at,
               u.first_name, u.last_name, u.email,
               -- Synthetic id: user_id:role (no separate PK on user_roles)
               CAST(ur.user_id AS VARCHAR) || ':' || ur.role AS id
        FROM user_roles ur
        JOIN users u ON u.id = ur.user_id
        WHERE ur.tenant_id = :tid
        ORDER BY u.last_name, u.first_name, ur.role
        LIMIT 500
    """), {"tid": tid}).mappings().all()

    return [
        {
            "id": r["id"],
            "user_id": str(r["user_id"]),
            "role": r["role"],
            "created_at": r["created_at"],
            "profile": {
                "first_name": r["first_name"],
                "last_name": r["last_name"],
                "email": r["email"],
            },
        }
        for r in rows
    ]


class AssignRoleDirectRequest(BaseModel):
    user_id: str
    role: str
    tenant_id: Optional[str] = None


@router.post("/roles/", status_code=201)
def assign_role_direct(
    body: AssignRoleDirectRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """POST /users/roles/ — assign a role to a user for the current tenant."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tid = str(resolve_current_tenant_id(request, current_user, db))
    # Neither body.tenant_id nor the role name can grant cross-tenant or
    # platform privileges. Only the verified request context selects tenant.
    if body.role not in ROLE_PERMISSIONS:
        raise HTTPException(status_code=422, detail="Unknown role")
    if body.role in {"SUPER_ADMIN", "TENANT_ADMIN"} and "SUPER_ADMIN" not in current_user.get("roles", []):
        raise HTTPException(status_code=403, detail="Only SUPER_ADMIN can assign privileged roles")
    _require_user_in_tenant(db, body.user_id, tid)
    capacity.require_role_places(db, tid, [body.role], user_id=body.user_id)
    try:
        db.execute(text("""
            INSERT INTO user_roles (id, user_id, tenant_id, role, created_at, updated_at)
            SELECT gen_random_uuid(), :user_id, :tenant_id, CAST(:role AS VARCHAR), NOW(), NOW()
            WHERE NOT EXISTS (SELECT 1 FROM user_roles
                              WHERE user_id = :user_id AND tenant_id = :tenant_id AND role = CAST(:role AS VARCHAR))
        """), {"user_id": body.user_id, "tenant_id": tid, "role": body.role})
        db.commit()
        return {
            "id": f"{body.user_id}:{body.role}",
            "user_id": body.user_id,
            "role": body.role,
            "tenant_id": tid,
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/roles/{role_id}/", status_code=204)
def remove_role_direct(
    role_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """DELETE /users/roles/{role_id}/ — remove a role assignment.
    role_id format: '{user_id}:{role}'
    """
    from app.core.tenant_resolution import resolve_current_tenant_id
    tid = str(resolve_current_tenant_id(request, current_user, db))
    if ":" not in role_id:
        raise HTTPException(status_code=400, detail="Invalid role_id format (expected user_id:role)")
    user_id, role = role_id.split(":", 1)
    _require_user_in_tenant(db, user_id, tid)
    if role in {"SUPER_ADMIN", "TENANT_ADMIN"} and "SUPER_ADMIN" not in current_user.get("roles", []):
        raise HTTPException(status_code=403, detail="Only SUPER_ADMIN can remove privileged roles")
    db.execute(text("""
        DELETE FROM user_roles WHERE user_id = :user_id AND role = :role AND tenant_id = :tid
    """), {"user_id": user_id, "role": role, "tid": tid})
    db.commit()


# ─── GET /users/profiles/ ─── List user profiles for the tenant ───────────────
# MUST be before /{user_id}/ to avoid "profiles" matching as a user_id param

@router.get("/profiles/")
def list_user_profiles(
    request: Request,
    tenant_id: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    """GET /users/profiles/ — list user profiles for a tenant (supports ?search=email)."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    # The optional query parameter is kept for backwards compatibility.
    tid = str(resolve_current_tenant_id(request, current_user, db))
    where = ["u.tenant_id = :tid"]
    params: dict = {"tid": tid}

    if search:
        where.append(
            "(LOWER(u.first_name) LIKE LOWER(:search) OR LOWER(u.last_name) LIKE LOWER(:search) OR LOWER(u.email) LIKE LOWER(:search))"
        )
        params["search"] = f"%{search}%"

    # PostgreSQL returns an array, SQLite returns comma-separated role names.
    # Use DISTINCT on SQLite to avoid duplicated assignments in the response.
    role_expr = (
        """COALESCE((
            SELECT GROUP_CONCAT(DISTINCT ur.role)
            FROM user_roles ur
            WHERE ur.user_id = u.id AND ur.tenant_id = u.tenant_id
        ), '')"""
        if settings.is_sqlite else
        """COALESCE((
            SELECT array_agg(ur.role)
            FROM user_roles ur
            WHERE ur.user_id = u.id AND ur.tenant_id = u.tenant_id
        ), ARRAY[]::text[])"""
    )
    rows = db.execute(text(f"""
        SELECT u.id, u.first_name, u.last_name, u.email, u.is_active, u.created_at,
               p.avatar_url, p.phone,
               {role_expr} AS roles
        FROM users u
        LEFT JOIN profiles p ON p.id = u.id
        WHERE {' AND '.join(where)}
        ORDER BY u.last_name, u.first_name
        LIMIT 200
    """), params).mappings().all()

    return [
        {
            "id": str(r["id"]),
            "first_name": r["first_name"],
            "last_name": r["last_name"],
            "email": r["email"],
            "is_active": r["is_active"],
            "avatar_url": r["avatar_url"],
            "phone": r["phone"],
            "roles": (
                [role for role in r["roles"].split(",") if role]
                if isinstance(r["roles"], str)
                else (list(r["roles"]) if r["roles"] else [])
            ),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


# ─── GET /users/pending/ ─── MUST be before /{user_id}/ ─────────────────────
# Moved up from the bottom of the file — FastAPI matches routes in registration
# order, so "/pending/" must come before "/{user_id}/" or "pending" is captured
# as a UUID param and causes an InvalidTextRepresentation DB error.

@router.get("/pending/")
def list_pending_users(
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1),
):
    """List students who don't have a linked user account yet (matched by email)."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # Students whose email doesn't match any user in the same tenant
    from app.core.cycle_scope import family_account_scope_sql, is_scoped_department_head, student_scope_and
    from app.core.teacher_scope import is_scoped_teacher
    student_sql, student_binds = student_scope_and(db, tenant_id, current_user, "s.id", tag="pnd")
    parent_sql, parent_binds = "", []
    if is_scoped_teacher(current_user) or is_scoped_department_head(current_user):
        parent_sql, parent_binds = family_account_scope_sql(db, tenant_id, current_user, "u")
        parent_sql = f" AND {parent_sql}"
    students_sql = text(f"""
        SELECT s.id, s.first_name, s.last_name, s.email, s.phone,
               s.registration_number, 'student' as type
        FROM students s
        WHERE s.tenant_id = :tenant_id
          AND s.user_id IS NULL
          AND (
              s.email IS NULL
              OR s.email NOT IN (
                  SELECT u.email FROM users u
                  WHERE u.tenant_id = :tenant_id AND u.email IS NOT NULL
              )
          ){student_sql}
        ORDER BY s.last_name, s.first_name
    """).bindparams(*student_binds)
    students = db.execute(students_sql, {"tenant_id": tenant_id}).fetchall()

    # Pending parent identities are inactive users with the PARENT role. Their
    # stable user ID can already be linked to children before portal activation.
    parents_sql = text(f"""
        SELECT u.id, u.first_name, u.last_name, u.email, u.phone,
               NULL AS registration_number, 'parent' AS type
        FROM users u
        JOIN user_roles ur
          ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
        WHERE u.tenant_id = :tenant_id
          AND ur.role = 'PARENT'
          AND u.is_active = false{parent_sql}
        ORDER BY u.last_name, u.first_name
    """).bindparams(*parent_binds)
    parents = db.execute(parents_sql, {"tenant_id": tenant_id}).fetchall()

    combined = [
        {
            "id": str(r.id),
            "first_name": r.first_name,
            "last_name": r.last_name,
            "email": r.email,
            "phone": r.phone,
            "registration_number": r.registration_number,
            "type": r.type
        }
        for r in (list(students) + list(parents))
    ]

    if page_size >= 100:
        return combined

    total = len(combined)
    start = (page - 1) * page_size
    end = start + page_size
    return {"items": combined[start:end], "total": total}


@router.get("/{user_id}/")
def get_user(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:read")),
):
    """Get a single user by ID."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    # Build SQL based on database type (PostgreSQL vs SQLite)
    if settings.is_sqlite:
        sql_raw = """
            SELECT
                CAST(u.id AS VARCHAR) AS id, u.email, u.first_name, u.last_name,
                u.is_active, u.avatar_url, u.created_at,
                COALESCE(
                    (SELECT GROUP_CONCAT(DISTINCT ur2.role)
                     FROM user_roles ur2 WHERE ur2.user_id = u.id AND ur2.tenant_id = u.tenant_id),
                    ''
                ) AS roles
            FROM users u
            LEFT JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            WHERE u.id = :user_id AND u.tenant_id = :tenant_id
            GROUP BY u.id, u.email, u.first_name, u.last_name, u.is_active, u.avatar_url, u.created_at
        """
    else:
        sql_raw = """
            SELECT
                CAST(u.id AS VARCHAR) AS id, u.email, u.first_name, u.last_name,
                u.is_active, u.avatar_url, u.created_at,
                COALESCE(
                    ARRAY_AGG(DISTINCT ur.role) FILTER (WHERE ur.role IS NOT NULL),
                    ARRAY[]::text[]
                ) AS roles
            FROM users u
            LEFT JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = u.tenant_id
            WHERE u.id = :user_id AND u.tenant_id = :tenant_id
            GROUP BY u.id, u.email, u.first_name, u.last_name, u.is_active, u.avatar_url, u.created_at
        """
    scope_binds: list = []
    from app.core.cycle_scope import family_account_scope_sql, is_scoped_department_head
    from app.core.teacher_scope import is_scoped_teacher
    if (is_scoped_teacher(current_user) or is_scoped_department_head(current_user)) and str(user_id) != str(current_user.get("id")):
        # Même règle que la liste ; hors de ses classes, réponse identique à un compte inexistant.
        scope_sql, scope_binds = family_account_scope_sql(db, tenant_id, current_user, "u")
        sql_raw = sql_raw.replace("u.tenant_id = :tenant_id\n            GROUP BY",
                                  f"u.tenant_id = :tenant_id AND {scope_sql}\n            GROUP BY")
    sql = text(sql_raw).bindparams(*scope_binds)
    row = db.execute(sql, {"user_id": user_id, "tenant_id": tenant_id}).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    # SQLite GROUP_CONCAT produces a comma-separated string; list("ADMIN")
    # produces individual characters rather than a list of role names.
    # PostgreSQL ARRAY_AGG instead returns an iterable of role strings.
    if isinstance(row.roles, str):
        roles_val = [role for role in row.roles.split(",") if role]
    else:
        roles_val = list(row.roles) if row.roles else []
    return {
        "id": row.id,
        "email": row.email,
        "first_name": row.first_name,
        "last_name": row.last_name,
        "is_active": row.is_active,
        "avatar_url": row.avatar_url,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "roles": roles_val,
    }


@router.patch("/{user_id}/")
def update_user(
    user_id: str,
    body: UserUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Update user profile fields (first_name, last_name, email, avatar_url, is_active)."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields to update")

    # The dedicated toggle-status route already prevents self-deactivation.
    # The generic profile PATCH must enforce the same rule, otherwise an
    # admin can accidentally disable their own account via this alternate URL.
    if updates.get("is_active") is False and str(user_id) == str(current_user.get("id")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate your own account",
        )

    # Profile PATCH cannot safely revoke authentication sessions itself.
    # All status changes must use toggle-status, which invalidates tokens and
    # registered sessions after the database update is committed.
    if "is_active" in updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Use /users/{user_id}/toggle-status/ to change account status",
        )

    # SECURITY: Whitelist allowed column names to prevent SQL injection
    ALLOWED_USER_UPDATE_FIELDS = {"first_name", "last_name", "email", "username", "avatar_url", "is_active", "phone"}
    updates = {k: v for k, v in updates.items() if k in ALLOWED_USER_UPDATE_FIELDS}

    # If email is being changed, check uniqueness
    if "email" in updates:
        existing = db.execute(
            text("SELECT id FROM users WHERE email = :email AND id != :user_id"),
            {"email": updates["email"], "user_id": user_id}
        ).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Email already in use by another user")
        # Also update username to match email
        updates["username"] = updates["email"]

    set_clauses = ", ".join([f"{k} = :{k}" for k in updates])
    updates["user_id"] = user_id
    updates["tenant_id"] = tenant_id

    sql = text(f"""
        UPDATE users SET {set_clauses}, updated_at = NOW()
        WHERE id = :user_id AND tenant_id = :tenant_id
    """)
    result = db.execute(sql, updates)

    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Log audit BEFORE commit so it's persisted
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE",
        resource_type="USER",
        resource_id=user_id,
        details=updates
    )

    db.commit()

    return {"message": "User updated successfully"}


@router.patch("/{user_id}/toggle-status/")
async def toggle_user_status(
    user_id: str,
    body: ToggleStatusRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Activate or deactivate a user account.

    SECURITY FIX (institutional-readiness audit, 2026-09): deactivating a
    user used to have zero immediate effect — get_current_user() didn't
    check is_active (now fixed, security.py) and this endpoint never called
    blacklist_all_user_tokens(), so the deactivated user's already-issued
    access token kept authenticating for up to its full lifetime
    (ACCESS_TOKEN_EXPIRE_MINUTES). Both fixes are defense-in-depth: the
    is_active check closes the gap even if this call is somehow bypassed,
    and blacklisting here cuts off access immediately instead of waiting
    for token expiry, same pattern as reset_user_password() above.
    """
    from app.api.v1.endpoints.core.auth import blacklist_all_user_tokens
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # Prevent self-deactivation
    if user_id == current_user.get("id") and not body.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate your own account"
        )

    if "SUPER_ADMIN" not in (current_user.get("roles") or []):
        privileged = db.execute(_user_params("""
            SELECT 1 FROM user_roles
            WHERE user_id = :user_id AND tenant_id = :tenant_id
              AND role IN ('SUPER_ADMIN', 'TENANT_ADMIN') LIMIT 1
        """), {"user_id": user_id, "tenant_id": tenant_id}).fetchone()
        if privileged:
            raise HTTPException(status_code=403, detail="Only SUPER_ADMIN can change privileged account status")

    sql = _user_params("""
        UPDATE users SET is_active = :is_active, updated_at = CURRENT_TIMESTAMP
        WHERE id = :user_id AND tenant_id = :tenant_id
    """)
    result = db.execute(sql, {"is_active": body.is_active, "user_id": user_id, "tenant_id": tenant_id})

    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    action = "activated" if body.is_active else "deactivated"

    # Log audit BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="TOGGLE_STATUS",
        resource_type="USER",
        resource_id=user_id,
        details={"is_active": body.is_active}
    )

    db.commit()

    if not body.is_active:
        await blacklist_all_user_tokens(user_id)

    return {"message": f"User {action} successfully"}


def _require_user_in_tenant(db: Session, user_id: str, tenant_id: str) -> None:
    """Anti-IDOR : le compte visé appartient à l'établissement courant, sinon
    404 (même réponse qu'un identifiant inexistant)."""
    try:
        UUID(str(user_id))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    found = (
        db.query(User.id)
        .filter(User.id == str(user_id), User.tenant_id == str(tenant_id))
        .first()
    )
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")


@router.get("/{user_id}/sessions/")
async def list_user_sessions(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Appareils connectés d'un compte de l'établissement (administration)."""
    from app.core.sessions import SessionStoreUnavailable, list_sessions
    from app.core.tenant_resolution import resolve_current_tenant_id

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    _require_user_in_tenant(db, user_id, tenant_id)
    try:
        sessions = await list_sessions(str(user_id))
    except SessionStoreUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La liste des sessions est momentanément indisponible. Réessayez plus tard.",
            headers={"Retry-After": "5"},
        )
    return [s.to_public_dict(current_user.get("_session_id")) for s in sessions]


@router.delete("/{user_id}/sessions/{session_id}/")
async def revoke_user_session(
    user_id: str,
    session_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Révoque une session d'un compte de l'établissement (appareil perdu,
    compte compromis). Session d'un autre compte ou inconnue → 404."""
    from app.core.sessions import SessionStoreUnavailable, revoke_session
    from app.core.tenant_resolution import resolve_current_tenant_id
    from app.utils.audit import AUTH_SESSION_REVOKED, record_auth_event

    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    _require_user_in_tenant(db, user_id, tenant_id)
    try:
        revoked = await revoke_session(str(user_id), session_id)
    except SessionStoreUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La session n'a pas pu être révoquée (registre indisponible). Réessayez plus tard.",
            headers={"Retry-After": "5"},
        )
    if not revoked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session introuvable.")
    record_auth_event(
        db, request=request, user_id=str(user_id), tenant_id=tenant_id,
        action=AUTH_SESSION_REVOKED, severity="WARNING",
        actor_user_id=current_user.get("id"),
        details={"session_id": session_id, "by": "admin"},
    )
    return {"message": "Session révoquée", "session_id": session_id}


@router.put("/{user_id}/roles/")
def update_user_roles(
    user_id: str,
    body: RoleUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Replace all roles for a user (within the current tenant)."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # SECURITY: Validate roles — prevent privilege escalation
    ALLOWED_ROLES = set(ROLE_PERMISSIONS.keys())
    PRIVILEGED_ROLES = {"SUPER_ADMIN", "TENANT_ADMIN"}
    current_roles_set = set(current_user.get("roles", []))

    for role in body.roles:
        if role not in ALLOWED_ROLES:
            raise HTTPException(status_code=422, detail=f"Unknown role: {role}")
        if role in PRIVILEGED_ROLES and "SUPER_ADMIN" not in current_roles_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only SUPER_ADMIN can assign the '{role}' role"
            )

    # Verify user exists in tenant
    check = db.execute(
        text("SELECT id FROM users WHERE id = :user_id AND tenant_id = :tenant_id"),
        {"user_id": user_id, "tenant_id": tenant_id}
    ).fetchone()
    if not check:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # A tenant admin may edit ordinary roles, but must not silently strip
    # an existing privileged role by replacing the whole role list.
    if "SUPER_ADMIN" not in current_roles_set:
        existing_privileged = db.execute(
            text("""
                SELECT role FROM user_roles
                WHERE user_id = :user_id AND tenant_id = :tenant_id
                  AND role IN ('SUPER_ADMIN', 'TENANT_ADMIN')
            """),
            {"user_id": user_id, "tenant_id": tenant_id},
        ).fetchall()
        if existing_privileged:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only SUPER_ADMIN can modify privileged role assignments",
            )

    capacity.require_role_places(db, tenant_id, body.roles, user_id=user_id)
    # Replace roles
    db.execute(
        text("DELETE FROM user_roles WHERE user_id = :user_id AND tenant_id = :tenant_id"),
        {"user_id": user_id, "tenant_id": tenant_id}
    )
    for role in body.roles:
        db.execute(
            text("""
                INSERT INTO user_roles (id, user_id, tenant_id, role, created_at, updated_at)
                SELECT gen_random_uuid(), :user_id, :tenant_id, CAST(:role AS VARCHAR), NOW(), NOW()
                WHERE NOT EXISTS (SELECT 1 FROM user_roles
                                  WHERE user_id = :user_id AND tenant_id = :tenant_id AND role = CAST(:role AS VARCHAR))
            """),
            {"user_id": user_id, "tenant_id": tenant_id, "role": role}
        )
    # Log audit BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="UPDATE_ROLES",
        resource_type="USER",
        resource_id=user_id,
        details={"roles": body.roles}
    )

    db.commit()

    return {"message": "Roles updated successfully", "roles": body.roles}


class AssignRoleRequest(BaseModel):
    role: str


@router.post("/{user_id}/roles/")
def assign_role(
    user_id: str,
    body: AssignRoleRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Assign a single role to a user."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # SECURITY: Validate role — prevent privilege escalation
    ALLOWED_ROLES = set(ROLE_PERMISSIONS.keys())
    PRIVILEGED_ROLES = {"SUPER_ADMIN", "TENANT_ADMIN"}
    current_roles_set = set(current_user.get("roles", []))

    if body.role not in ALLOWED_ROLES:
        raise HTTPException(status_code=422, detail=f"Unknown role: {body.role}")
    if body.role in PRIVILEGED_ROLES and "SUPER_ADMIN" not in current_roles_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only SUPER_ADMIN can assign the '{body.role}' role"
        )

    # Verify user exists in tenant
    check = db.execute(
        text("SELECT id FROM users WHERE id = :user_id AND tenant_id = :tenant_id"),
        {"user_id": user_id, "tenant_id": tenant_id}
    ).fetchone()
    if not check:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Check if role already assigned
    existing = db.execute(
        text("SELECT id FROM user_roles WHERE user_id = :user_id AND tenant_id = :tenant_id AND role = :role"),
        {"user_id": user_id, "tenant_id": tenant_id, "role": body.role}
    ).fetchone()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Role already assigned to this user")
    capacity.require_role_places(db, tenant_id, [body.role], user_id=user_id)

    db.execute(
        text("""
            INSERT INTO user_roles (id, user_id, tenant_id, role, created_at, updated_at)
            SELECT gen_random_uuid(), :user_id, :tenant_id, CAST(:role AS VARCHAR), NOW(), NOW()
            WHERE NOT EXISTS (SELECT 1 FROM user_roles
                              WHERE user_id = :user_id AND tenant_id = :tenant_id AND role = CAST(:role AS VARCHAR))
        """),
        {"user_id": user_id, "tenant_id": tenant_id, "role": body.role}
    )

    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="ASSIGN_ROLE",
        resource_type="USER",
        resource_id=user_id,
        details={"role": body.role}
    )

    db.commit()
    return {"message": "Role assigned successfully", "role": body.role}


@router.delete("/{user_id}/roles/{role}")
def remove_role(
    user_id: str,
    role: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Remove a single role from a user."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # Match the checks on the other role endpoints: an administrator cannot
    # remove a privileged assignment merely by using the alternate URL.
    if role in {"SUPER_ADMIN", "TENANT_ADMIN"} and "SUPER_ADMIN" not in current_user.get("roles", []):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only SUPER_ADMIN can remove privileged roles",
        )

    result = db.execute(
        text("DELETE FROM user_roles WHERE user_id = :user_id AND tenant_id = :tenant_id AND role = :role"),
        {"user_id": user_id, "tenant_id": tenant_id, "role": role}
    )

    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found for this user")

    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="REMOVE_ROLE",
        resource_type="USER",
        resource_id=user_id,
        details={"role": role}
    )

    db.commit()
    return {"message": "Role removed successfully", "role": role}


@router.delete("/{user_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:delete")),
):
    """Delete only an unused account; keep school and payroll history intact."""
    from app.core.tenant_resolution import resolve_current_tenant_id
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    if str(user_id) == str(current_user.get("id")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete your own account"
        )

    try:
        UUID(str(user_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="User not found")

    # FK writers acquire KEY SHARE: lock before inspecting roles/history so
    # an assignment or payable hour cannot slip between the check and DELETE.
    try:
        target = db.query(User).filter(
            User.id == user_id, User.tenant_id == tenant_id,
        ).with_for_update().first()
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Unable to lock account for deletion")
        raise HTTPException(status_code=503, detail="Account verification unavailable; retry later")
    if target is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="User not found")

    # Protect platform/tenant administrators from deletion by tenant-level
    # operators, even when those operators have users:delete permission.
    # The tenant-scoped lookup prevents probing roles in other institutions.
    if "SUPER_ADMIN" not in (current_user.get("roles") or []):
        privileged = db.execute(
            _user_params("""
                SELECT 1 FROM user_roles
                WHERE user_id = :user_id AND tenant_id = :tenant_id
                  AND role IN ('SUPER_ADMIN', 'TENANT_ADMIN')
                LIMIT 1
            """),
            {"user_id": user_id, "tenant_id": tenant_id},
        ).fetchone()
        if privileged:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only SUPER_ADMIN can delete privileged accounts",
            )

    # Student accounts are linked to permanent academic records. A hard
    # delete would silently clear students.user_id (ON DELETE SET NULL),
    # breaking the portal identity link despite retaining the student row.
    # Require status deactivation instead; any future erasure must be handled
    # by a dedicated retention-aware workflow.
    linked_student = db.execute(
        _user_params("""
            SELECT 1 FROM students
            WHERE user_id = :user_id AND tenant_id = :tenant_id
            LIMIT 1
        """),
        {"user_id": user_id, "tenant_id": tenant_id},
    ).fetchone()
    if linked_student:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Account is linked to a student record; deactivate instead",
        )

    # parent_students.parent_id has ON DELETE CASCADE. Deleting a guardian
    # account would silently remove parent/child relationships from the
    # permanent school record. Keep those relationships and deactivate the
    # account instead until a dedicated retention-aware workflow exists.
    linked_parent = db.execute(
        _user_params("""
            SELECT 1 FROM parent_students
            WHERE parent_id = :user_id AND tenant_id = :tenant_id
            LIMIT 1
        """),
        {"user_id": user_id, "tenant_id": tenant_id},
    ).fetchone()
    if linked_parent:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Account is linked to a parent-student relationship; deactivate instead",
        )

    # Read the live FK catalog, including operational tables absent from the
    # ORM: teacher_assignments, teacher_work_hours, announcements, homework,
    # payments, schedules, etc. Current role is deliberately irrelevant.
    # Only identity configuration may be removed with an unused account.
    from app.crud.academic import _is_referenced
    from app.models.profile import Profile
    try:
        in_use = _is_referenced(db, "users", UUID(str(user_id)), User.id.type,
                                skip=frozenset({"user_roles", "profiles"}))
    except SQLAlchemyError:
        db.rollback()
        logger.exception("Unable to verify account references")
        raise HTTPException(status_code=503, detail="Account history verification unavailable; retry later")
    if in_use:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account is linked to school or payroll history; deactivate instead")

    # NO ACTION in SQLite / some migrated schemas; remove disposable account
    # configuration explicitly, atomically with deletion and its audit entry.
    db.query(UserRole).filter(UserRole.user_id == user_id, UserRole.tenant_id == tenant_id).delete(synchronize_session=False)
    db.query(Profile).filter(Profile.id == user_id, Profile.tenant_id == tenant_id).delete(synchronize_session=False)
    result = db.execute(
        _user_params("DELETE FROM users WHERE id = :user_id AND tenant_id = :tenant_id"),
        {"user_id": user_id, "tenant_id": tenant_id}
    )

    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Log audit BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="DELETE",
        resource_type="USER",
        resource_id=user_id
    )

    db.commit()

    return None


@router.post("/{user_id}/reset-password/")
async def reset_user_password(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Invalidate the current password and email a single-use reset link."""
    import secrets
    from app.core.security import get_password_hash
    from app.api.v1.endpoints.core.auth import blacklist_all_user_tokens
    from app.core.tenant_resolution import resolve_current_tenant_id
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )

    # NOT current_user.get("tenant_id") directly — a SUPER_ADMIN's JWT has
    # tenant_id=NULL, and the lookup below used a raw `tenant_id = :tenant_id`
    # comparison, which never matches any row when the bind value is NULL
    # (SQL's `x = NULL` is always unknown/false, never true). That silently
    # 404'd on every attempt to reset a tenant admin's password as
    # SUPER_ADMIN, with no indication why. resolve_current_tenant_id() falls
    # back to the X-Tenant-ID header for SUPER_ADMIN, matching every other
    # tenant-scoped endpoint in this codebase.
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))

    # Verify user exists
    row = db.execute(
        text("""
            SELECT id, email, first_name, last_name
            FROM users
            WHERE id = :user_id AND tenant_id = :tenant_id
        """),
        {"user_id": user_id, "tenant_id": tenant_id}
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    target_email = row.email
    target_name = f"{row.first_name or ''} {row.last_name or ''}".strip() or target_email
    # Replace the old password before delivery so compromised credentials stop working.
    password_hash = get_password_hash(secrets.token_urlsafe(32))

    db.execute(
        text("""
            UPDATE users
            SET password_hash = :pw, must_change_password = true, updated_at = NOW()
            WHERE id = :user_id AND tenant_id = :tenant_id
        """),
        {"pw": password_hash, "user_id": user_id, "tenant_id": tenant_id}
    )

    # Log audit BEFORE commit
    log_audit(
        db,
        user_id=current_user.get("id"),
        tenant_id=tenant_id,
        action="RESET_PASSWORD",
        resource_type="USER",
        resource_id=user_id
    )

    delivery = None
    try:
        delivery = await deliver_password_setup_link(
            user_id=user_id,
            email=target_email,
            user_name=target_name,
            purpose="reset",
            expires_in=900,
        )
        db.commit()
    except PasswordSetupDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email could not be delivered. No account change was made.",
        ) from exc
    except Exception:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise

    await blacklist_all_user_tokens(user_id)
    return {
        "message": "Password reset link sent",
        "email_sent": True,
        "expires_in": delivery.expires_in,
    }


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """
    Create a new user account with native JWT authentication.
    1. Hash the provided password.
    2. Create the user in the local users table.
    3. Assign roles.
    """
    tenant_id = current_user.get("tenant_id")
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")

    # SECURITY: Validate roles — prevent privilege escalation
    ALLOWED_ROLES = set(ROLE_PERMISSIONS.keys())
    PRIVILEGED_ROLES = {"SUPER_ADMIN", "TENANT_ADMIN"}
    current_roles = set(current_user.get("roles", []))

    for role in body.roles:
        if role not in ALLOWED_ROLES:
            raise HTTPException(status_code=422, detail=f"Unknown role: {role}")
        if role in PRIVILEGED_ROLES and "SUPER_ADMIN" not in current_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only SUPER_ADMIN can assign the '{role}' role"
            )

    import secrets
    from app.core.security import get_password_hash
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )

    normalized_email = str(body.email).strip().lower()
    # Platform-wide check (strict RLS would only show this tenant's users).
    if find_user_by_email_in_any_tenant(db, normalized_email):
        raise HTTPException(status_code=409, detail="User with this email already exists")
    capacity.require_role_places(db, tenant_id, body.roles)

    if body.password:
        raw_password = body.password
        from app.api.v1.endpoints.core.auth import validate_password_strength
        validate_password_strength(raw_password)
    else:
        # The random value is never disclosed; the user chooses a password via email.
        raw_password = secrets.token_urlsafe(32)

    account = User(
        tenant_id=tenant_id,
        email=normalized_email,
        username=normalized_email,
        first_name=body.first_name.strip(),
        last_name=body.last_name.strip(),
        password_hash=get_password_hash(raw_password),
        is_active=True,
        is_verified=False,
        must_change_password=True,
    )
    delivery = None
    try:
        db.add(account)
        db.flush()
        for role in body.roles:
            db.add(UserRole(tenant_id=tenant_id, user_id=account.id, role=role))

        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="CREATE",
            resource_type="USER",
            resource_id=str(account.id),
            details={"email": normalized_email, "roles": body.roles},
        )
        if not body.password:
            delivery = await deliver_password_setup_link(
                user_id=str(account.id),
                email=normalized_email,
                user_name=f"{account.first_name} {account.last_name}".strip(),
                purpose="invitation",
                expires_in=86400,
            )
        db.commit()
    except PasswordSetupDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invitation email could not be delivered. No account was created.",
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise HTTPException(status_code=409, detail="User with this email already exists") from exc
    except Exception:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise

    return {
        "id": str(account.id),
        "email": normalized_email,
        "invitation_sent": bool(delivery),
        "expires_in": delivery.expires_in if delivery else None,
    }


class ConvertRequest(BaseModel):
    id: str
    email: EmailStr
    first_name: str
    last_name: str
    type: Literal["student", "parent", "teacher"]
    password: Optional[str] = None

@router.post("/convert/")
async def convert_to_account(
    body: ConvertRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("users:write")),
):
    """Convert a student or parent entry into a full user account.

    SECURITY/FUNCTIONAL FIX (institutional-readiness audit, 2026-09):
    "teacher" added — bulk-imported teacher accounts
    (POST /import/teachers/confirm/) are created with password_hash=None,
    is_active=False, must_change_password=True, same "pending" shape as an
    imported parent, but this endpoint only accepted "student"/"parent" —
    there was no activation path for them at all: /auth/reset-forced-
    password/ requires an authenticated session (impossible with no
    password), and /auth/forgot-password/ filters is_active=true, so it
    can't find them either. An imported teacher could never log in through
    any documented path. Mirrors the "parent" branch exactly.
    """
    tenant_id = current_user.get("tenant_id")
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")

    import secrets
    from app.core.security import get_password_hash
    from app.services.account_provisioning import (
        PasswordSetupDeliveryError,
        delete_password_setup_token,
        deliver_password_setup_link,
    )

    role = {"student": "STUDENT", "parent": "PARENT", "teacher": "TEACHER"}[body.type]

    # Generate password if not provided
    if body.password:
        raw_password = body.password
        from app.api.v1.endpoints.core.auth import validate_password_strength
        validate_password_strength(raw_password)
    else:
        raw_password = secrets.token_urlsafe(32)

    password_hash = get_password_hash(raw_password)
    normalized_email = str(body.email).strip().lower()

    delivery = None
    try:
        if body.type in ("parent", "teacher"):
            expected_role = "PARENT" if body.type == "parent" else "TEACHER"
            account = db.query(User).join(
                UserRole,
                (UserRole.user_id == User.id) & (UserRole.tenant_id == User.tenant_id),
            ).filter(
                User.id == body.id,
                User.tenant_id == tenant_id,
                UserRole.role == expected_role,
            ).first()
            if not account:
                raise HTTPException(status_code=404, detail=f"Pending {body.type} not found")
            if account.is_active:
                raise HTTPException(status_code=409, detail=f"{body.type.capitalize()} account is already active")

            email_owner = find_user_by_email_in_any_tenant(db, normalized_email)
            if email_owner and email_owner.id != account.id:
                raise HTTPException(status_code=409, detail="An account already exists for this email")

            account.email = normalized_email
            account.username = normalized_email
            account.first_name = body.first_name.strip()
            account.last_name = body.last_name.strip()
            account.password_hash = password_hash
            account.is_active = True
            account.must_change_password = True
        else:
            student = db.query(Student).filter(
                Student.id == body.id,
                Student.tenant_id == tenant_id,
            ).first()
            if not student:
                raise HTTPException(status_code=404, detail="Student not found")
            if student.user_id:
                raise HTTPException(status_code=409, detail="Student already has a portal account")
            if find_user_by_email_in_any_tenant(db, normalized_email):
                raise HTTPException(status_code=409, detail="An account already exists for this email")

            account = User(
                tenant_id=tenant_id,
                email=normalized_email,
                username=normalized_email,
                first_name=body.first_name.strip(),
                last_name=body.last_name.strip(),
                password_hash=password_hash,
                is_active=True,
                is_verified=False,
                must_change_password=True,
            )
            db.add(account)
            db.flush()
            db.add(UserRole(
                tenant_id=tenant_id,
                user_id=account.id,
                role="STUDENT",
            ))
            student.user_id = account.id
            student.email = normalized_email

        db.flush()
        new_user_id = str(account.id)

        # Log audit BEFORE commit
        log_audit(
            db,
            user_id=current_user.get("id"),
            tenant_id=tenant_id,
            action="CONVERT",
            resource_type="USER",
            resource_id=new_user_id,
            details={"email": normalized_email, "role": role, "source_type": body.type, "source_id": body.id}
        )

        if not body.password:
            delivery = await deliver_password_setup_link(
                user_id=new_user_id,
                email=normalized_email,
                user_name=f"{account.first_name} {account.last_name}".strip(),
                purpose="invitation",
                expires_in=86400,
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except PasswordSetupDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invitation email could not be delivered. No account was activated.",
        ) from exc
    except IntegrityError:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        raise HTTPException(status_code=409, detail="Account conversion conflicts with existing data")
    except Exception as exc:
        db.rollback()
        if delivery:
            await delete_password_setup_token(delivery.token)
        logger.error("Account conversion failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=400, detail="Account conversion failed")

    return {
        "userId": new_user_id,
        "email": normalized_email,
        "invitation_sent": bool(delivery),
        "expires_in": delivery.expires_in if delivery else None,
    }


# ─── Profile update endpoint ──────────────────────────────────────────────────

class ProfileUpdate(BaseModel):
    first_name: Optional[str] = Field(default=None, max_length=255)
    last_name: Optional[str] = Field(default=None, max_length=255)
    email: Optional[EmailStr] = None
    avatar_url: Optional[str] = Field(default=None, max_length=500)
    phone: Optional[str] = Field(default=None, max_length=50)
    bio: Optional[str] = Field(default=None, max_length=2000)


@router.patch("/profiles/{user_id}/")
def update_user_profile(
    user_id: UUID,
    body: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user),
):
    """
    PATCH /users/profiles/{id}/ — update a user's profile.
    Users can update their own profile; admins can update any profile.
    """
    tenant_id = current_user.get("tenant_id")
    auth_id = current_user.get("id")
    user_id = str(user_id)

    # Permission check: own profile or admin
    roles = current_user.get("roles", [])
    if user_id != auth_id and "TENANT_ADMIN" not in roles and "SUPER_ADMIN" not in roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only update your own profile"
        )

    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields to update")

    # SECURITY: Whitelist allowed profile fields — colonnes réelles de `users`.
    # 2026-11-11 (CRAWL-W) : `bio` (colonne inexistante) donnait une 500, et un
    # corps ne contenant que `email` (écarté) produisait un UPDATE vide (500).
    # Un champ non modifiable ici est désormais refusé explicitement.
    ALLOWED_PROFILE_FIELDS = {"first_name", "last_name", "avatar_url", "phone"}
    rejected = sorted(set(updates) - ALLOWED_PROFILE_FIELDS)
    if rejected:
        raise HTTPException(
            status_code=422,
            detail=f"Champ(s) non modifiable(s) par cette route : {', '.join(rejected)}",
        )

    set_clauses = ", ".join([f"{k} = :{k}" for k in updates])
    updates["user_id"] = user_id
    updates["tenant_id"] = tenant_id

    sql = text(f"""
        UPDATE users SET {set_clauses}, updated_at = NOW()
        WHERE id = :user_id AND tenant_id = :tenant_id
    """)
    result = db.execute(sql, updates)

    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    log_audit(
        db,
        user_id=auth_id,
        tenant_id=tenant_id,
        action="UPDATE_PROFILE",
        resource_type="USER",
        resource_id=user_id,
        details=updates
    )

    db.commit()
    return {"message": "Profile updated successfully"}
