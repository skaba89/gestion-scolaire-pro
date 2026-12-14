"""Compte famille : soldes de tous les enfants liés à un parent (retard calculé, voir debt_reminders)."""
from typing import Dict, List, Optional

from sqlalchemy import text

from app.services.debt_reminders import (
    NEXT_DUE_JOIN_SQL, OPEN_INVOICE_SQL, OVERDUE_AMOUNT_SQL, REMAINING_SQL, SCHEDULE_JOIN_SQL,
)

SEARCH_LIMIT = 20


def family_account(db, tenant_id, parent_id, *, scope_sql: str = "", scope_binds=()) -> Optional[dict]:
    """Factures ouvertes de chaque enfant, de la plus ancienne échéance à la plus récente. ``None`` si
    aucun enfant lié n'est visible. ``scope_sql`` porte sur ``s.id`` (périmètre par cycle)."""
    rows = db.execute(text(f"""
        SELECT s.id AS student_id, s.first_name, s.last_name, s.registration_number, o.*
        FROM (SELECT DISTINCT student_id FROM parent_students
              WHERE tenant_id = :tenant_id AND parent_id = :parent_id) link
        JOIN students s ON s.id = link.student_id AND s.tenant_id = :tenant_id
        LEFT JOIN LATERAL (
            SELECT i.id AS invoice_id, i.invoice_number, COALESCE(i.currency, 'GNF') AS currency,
                   i.total_amount, COALESCE(i.paid_amount, 0) AS paid_amount,
                   {REMAINING_SQL} AS remaining, {OVERDUE_AMOUNT_SQL} AS overdue,
                   COALESCE(LEAST(next.due_date, CASE WHEN i.total_amount > sch.scheduled THEN i.due_date END),
                            i.due_date) AS due_date
            FROM invoices i{SCHEDULE_JOIN_SQL}{NEXT_DUE_JOIN_SQL}
            WHERE i.student_id = s.id AND i.tenant_id = :tenant_id AND {OPEN_INVOICE_SQL} AND {REMAINING_SQL} > 0
        ) o ON TRUE
        WHERE TRUE{scope_sql}
        ORDER BY s.first_name, s.last_name, s.id, o.due_date, o.invoice_number
    """).bindparams(*scope_binds), {"tenant_id": str(tenant_id), "parent_id": str(parent_id)}).mappings().all()
    if not rows:
        return None

    children: Dict[str, dict] = {}
    totals: Dict[str, dict] = {}
    for row in rows:
        child = children.setdefault(str(row["student_id"]), {
            "student_id": str(row["student_id"]),
            "name": f"{row['first_name'] or ''} {row['last_name'] or ''}".strip(),
            "registration_number": row["registration_number"], "invoices": [],
        })
        if row["invoice_id"] is None:
            continue
        invoice = {
            "id": str(row["invoice_id"]), "invoice_number": row["invoice_number"], "currency": row["currency"],
            "total_amount": float(row["total_amount"]), "paid_amount": float(row["paid_amount"]),
            "remaining": float(row["remaining"]), "overdue": float(row["overdue"]),
            "due_date": row["due_date"].isoformat() if row["due_date"] else None,
        }
        child["invoices"].append(invoice)
        total = totals.setdefault(row["currency"], {"currency": row["currency"], "remaining": 0.0, "overdue": 0.0})
        total["remaining"] += invoice["remaining"]
        total["overdue"] += invoice["overdue"]
    return {"parent_id": str(parent_id), "children": list(children.values()), "totals": list(totals.values())}


def search_families(db, tenant_id, query: str, *, scope_sql: str = "", scope_binds=()) -> List[dict]:
    """Parents dont le nom, ou le nom ou matricule d'un enfant visible, contient ``query``."""
    escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = db.execute(text(f"""
        SELECT u.id, u.first_name, u.last_name,
               array_agg(DISTINCT TRIM(CONCAT(s.first_name, ' ', s.last_name))
                         || COALESCE(' (' || s.registration_number || ')', '')) AS children
        FROM parent_students link
        JOIN users u ON u.id = link.parent_id AND u.tenant_id = :tenant_id
        JOIN students s ON s.id = link.student_id AND s.tenant_id = :tenant_id
        WHERE link.tenant_id = :tenant_id{scope_sql}
        GROUP BY u.id, u.first_name, u.last_name
        HAVING CONCAT(u.first_name, ' ', u.last_name) ILIKE :query
            OR bool_or(CONCAT(s.first_name, ' ', s.last_name, ' ', s.registration_number) ILIKE :query)
        ORDER BY u.last_name, u.first_name, u.id
        LIMIT {SEARCH_LIMIT}
    """).bindparams(*scope_binds), {"tenant_id": str(tenant_id), "query": f"%{escaped}%"}).mappings().all()
    return [{"parent_id": str(r["id"]), "name": f"{r['first_name'] or ''} {r['last_name'] or ''}".strip(),
             "children": list(r["children"])} for r in rows]
