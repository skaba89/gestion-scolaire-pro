from decimal import Decimal
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status, Request
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Optional, Any
from pydantic import BaseModel
from uuid import UUID

from app.utils.money import Money, to_cents
from app.core.database import get_db
from app.core.security import get_current_user, require_permission
from app.core.tenant_refs import ensure_in_tenant
from app.core.tenant_resolution import resolve_current_tenant_id
from app.utils.audit import log_audit
from app.schemas.types import UUIDStr

logger = logging.getLogger(__name__)
router = APIRouter()

# --- Schemas ---

class InventoryItemCreate(BaseModel):
    category_id: Optional[str] = None
    name: str
    unit_price: Money = 0.0
    stock_quantity: int = 0

class InventoryItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    unit_price: Optional[Money] = None
    stock_quantity: Optional[int] = None
    category_id: Optional[str] = None

class AdjustmentBody(BaseModel):
    item_id: UUIDStr
    quantity: int
    type: str # IN | OUT | ADJUST
    notes: Optional[str] = None

class OrderCreateBody(BaseModel):
    student_id: Optional[str] = None
    total_amount: float
    payment_method: str
    status: str = "COMPLETED"
    notes: Optional[str] = None
    items: List[dict]

# --- Endpoints ---

@router.get("/categories/")
def list_categories(request: Request, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:read"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    try:
        return db.execute(text("SELECT * FROM inventory_categories WHERE tenant_id = :tid ORDER BY name"), {"tid": tenant_id}).mappings().all()
    except Exception as e:
        logger.error("list_categories failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/categories/")
def create_category(request: Request, name: str, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        res = db.execute(text("INSERT INTO inventory_categories (tenant_id, name) VALUES (:tid, :name) RETURNING *"), {"tid": tenant_id, "name": name}).mappings().first()
        db.commit()
        return res
    except Exception as e:
        db.rollback()
        logger.error("create_category failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/items/")
def list_items(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("inventory:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    try:
        rows = db.execute(text("""
            SELECT i.*, c.name as category_name
            FROM inventory_items i
            LEFT JOIN inventory_categories c ON c.id = i.category_id
            WHERE i.tenant_id = :tid
            ORDER BY i.name, i.id
            LIMIT :limit OFFSET :offset
        """), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).fetchall()
        return [{**dict(r._mapping), "category": {"id": r.category_id, "name": r.category_name}} for r in rows]
    except Exception as e:
        logger.error("list_items failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/items/")
def create_item(request: Request, item: InventoryItemCreate, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    # 2026-11-11 (CRAWL-W) : catégorie d'un autre établissement acceptée.
    ensure_in_tenant(db, tenant_id, "inventory_categories", item.category_id)
    try:
        res = db.execute(text("""
            INSERT INTO inventory_items (tenant_id, category_id, name, unit_price, stock_quantity)
            VALUES (:tid, :cid, :name, :price, :qty) RETURNING *
        """), {
            "tid": tenant_id, "cid": item.category_id, "name": item.name, 
            "price": item.unit_price, "qty": item.stock_quantity
        }).mappings().first()
        db.commit()
        return res
    except Exception as e:
        db.rollback()
        logger.error("create_item failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.patch("/items/{item_id}/")
def update_item(request: Request, item_id: str, item: InventoryItemUpdate, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    ensure_in_tenant(db, tenant_id, "inventory_categories", item.category_id)
    try:
        # SECURITY: Only allow whitelisted column names in dynamic UPDATE to prevent SQL injection
        ALLOWED_INVENTORY_COLUMNS = {"name", "description", "unit_price", "stock_quantity", "category_id"}
        updates = item.model_dump(exclude_unset=True)
        cols = []
        params = {"tid": tenant_id, "iid": item_id}
        for k, v in updates.items():
            # SECURITY: Filter keys against whitelist (defense in depth)
            if k in ALLOWED_INVENTORY_COLUMNS:
                cols.append(f"{k} = :{k}")
                params[k] = v
        if not cols: return {"message": "No fields to update"}
        query = f"UPDATE inventory_items SET {', '.join(cols)} WHERE id = :iid AND tenant_id = :tid RETURNING *"
        res = db.execute(text(query), params).mappings().first()
        db.commit()
        return res
    except Exception as e:
        db.rollback()
        logger.error("update_item failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.delete("/items/{item_id}/")
def delete_item(request: Request, item_id: str, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        db.execute(text("DELETE FROM inventory_items WHERE id = :iid AND tenant_id = :tid"), {"iid": item_id, "tid": tenant_id})
        db.commit()
        return {"message": "Item deleted"}
    except Exception as e:
        db.rollback()
        logger.error("delete_item failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/transactions/")
def list_transactions(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("inventory:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    try:
        # SCALABILITY: this is an append-only movement log with no purge
        # policy — without LIMIT it grows without bound as stock moves.
        return db.execute(text("""
            SELECT t.*, i.name as item_name
            FROM inventory_transactions t
            JOIN inventory_items i ON i.id = t.item_id
            WHERE t.tenant_id = :tid
            ORDER BY t.created_at DESC, t.id DESC
            LIMIT :limit OFFSET :offset
        """), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).mappings().all()
    except Exception as e:
        logger.error("list_transactions failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/adjust/")
def adjust_stock(request: Request, body: AdjustmentBody, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    try:
        # Check item
        item = db.execute(text("SELECT stock_quantity FROM inventory_items WHERE id = :iid AND tenant_id = :tid"), {"iid": body.item_id, "tid": tenant_id}).mappings().first()
        if not item: raise HTTPException(status_code=404, detail="Item not found")
        
        new_qty = item["stock_quantity"]
        if body.type == "IN": new_qty += body.quantity
        elif body.type == "OUT": new_qty -= body.quantity
        elif body.type == "ADJUST": new_qty = body.quantity

        # BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): no
        # floor check at all — an OUT larger than current stock, or a
        # negative ADJUST, silently drove stock_quantity negative,
        # corrupting the inventory dashboard and any reorder logic.
        if new_qty < 0:
            raise HTTPException(status_code=400, detail=f"Stock insuffisant : quantité résultante négative ({new_qty})")

        db.execute(text("UPDATE inventory_items SET stock_quantity = :qty WHERE id = :iid AND tenant_id = :tid"), {"qty": new_qty, "iid": body.item_id, "tid": tenant_id})
        db.commit()
        return {"stock_quantity": new_qty}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("adjust_stock failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.get("/orders/")
def list_orders(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    # SECURITY FIX (institutional-readiness audit, 2026-09): list_categories/
    # list_items/list_transactions/list_orders had NO permission check at
    # all (get_current_user only), while every write on the same resources
    # (create_item/update_item/delete_item/adjust_stock/create_order)
    # requires inventory:write — any authenticated tenant user could read
    # the full stock catalogue, movement log, and (list_orders) every
    # student's purchase history (name + registration number + amount),
    # tenant-wide, with no ownership scoping. inventory:read is held by
    # TENANT_ADMIN/DIRECTOR/STAFF/ACCOUNTANT/SECRETARY (see
    # ROLE_PERMISSIONS) — no narrow role (STUDENT/PARENT/TEACHER/ALUMNI)
    # holds it, so this closes the gap with no legitimate workflow
    # depending on the old open access.
    current_user: dict = Depends(require_permission("inventory:read")),
):
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        return []
    try:
        rows = db.execute(text("""
            SELECT o.*, s.first_name, s.last_name, s.registration_number
            FROM orders o
            LEFT JOIN students s ON s.id = o.student_id
            WHERE o.tenant_id = :tid
            ORDER BY o.created_at DESC, o.id DESC
            LIMIT :limit OFFSET :offset
        """), {"tid": tenant_id, "limit": page_size, "offset": (page - 1) * page_size}).fetchall()
        return [{**dict(r._mapping), "student": {"id": r.student_id, "first_name": r.first_name, "last_name": r.last_name, "registration_number": r.registration_number}} for r in rows]
    except Exception as e:
        logger.error("list_orders failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")

@router.post("/orders/")
def create_order(request: Request, body: OrderCreateBody, db: Session = Depends(get_db), current_user: dict = Depends(require_permission("inventory:write"))):
    """BUSINESS-RULE FIX (institutional-readiness audit, 2026-09): two
    bugs. (a) stock_quantity was decremented with no prior check that
    enough stock existed, driving it negative on any oversell — same
    class of gap as adjust_stock() above. (b) total_amount and each
    item's unit_price/total_price were client-supplied and stored
    verbatim, never checked against the item's real inventory price — a
    cashier could submit any total regardless of what the items actually
    cost. Both fixed by re-fetching each item's real price/stock from
    inventory_items and recomputing the order total server-side; the
    client's unit_price/total_price/total_amount are now ignored for any
    line tied to a real item_id.
    """
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    if not tenant_id:
        raise HTTPException(status_code=403, detail="No tenant context")
    # 2026-11-11 (CRAWL-W) : élève d'un autre établissement accepté.
    ensure_in_tenant(db, tenant_id, "students", body.student_id)
    try:
        resolved_items = []
        computed_total = to_cents(0)
        for item in body.items:
            qty = item.get("quantity") or 0
            item_id = item.get("item_id")
            if item_id:
                inv = db.execute(text(
                    "SELECT name, unit_price, stock_quantity FROM inventory_items WHERE id = :iid AND tenant_id = :tid"
                ), {"iid": item_id, "tid": tenant_id}).mappings().first()
                if not inv:
                    raise HTTPException(status_code=404, detail=f"Article introuvable : {item_id}")
                if qty > inv["stock_quantity"]:
                    raise HTTPException(status_code=400, detail=f"Stock insuffisant pour '{inv['name']}' (demandé {qty}, disponible {inv['stock_quantity']})")
                name, price = inv["name"], to_cents(inv["unit_price"])
            else:
                name, price = item.get("item_name"), to_cents(item.get("unit_price"))
            line_total = to_cents(Decimal(str(qty)) * price)
            computed_total += line_total
            resolved_items.append({"item_id": item_id, "name": name, "qty": qty, "price": price, "total": line_total})

        order_id = db.execute(text("""
            INSERT INTO orders (tenant_id, student_id, total_amount, payment_method, status, notes)
            VALUES (:tid, :sid, :amount, :method, :status, :notes) RETURNING id
        """), {
            "tid": tenant_id, "sid": body.student_id, "amount": computed_total,
            "method": body.payment_method, "status": body.status, "notes": body.notes
        }).scalar()

        for item in resolved_items:
            db.execute(text("""
                INSERT INTO order_items (order_id, item_id, item_name, quantity, unit_price, total_price)
                VALUES (:oid, :iid, :name, :qty, :price, :total)
            """), {
                "oid": order_id, "iid": item["item_id"], "name": item["name"],
                "qty": item["qty"], "price": item["price"], "total": item["total"],
            })
            if item["item_id"]:
                db.execute(text("UPDATE inventory_items SET stock_quantity = stock_quantity - :qty WHERE id = :iid AND tenant_id = :tid"), {"qty": item["qty"], "iid": item["item_id"], "tid": tenant_id})

        db.commit()
        return {"id": str(order_id), "message": "Order created", "total_amount": float(computed_total)}
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error("create_order failed: %s", e)
        logger.error("Operation failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="An internal error occurred.")


@router.get("/orders/{order_id}/items/")
def list_order_items(
    request: Request,
    order_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("inventory:read")),
):
    """Lignes d'une commande (reçu de l'historique). Route appelée par la
    page Historique des commandes mais absente jusqu'ici (404) : le reçu
    s'affichait toujours sans article."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    owner = db.execute(text("SELECT 1 FROM orders WHERE id = :oid AND tenant_id = :tid"),
                       {"oid": str(order_id), "tid": tenant_id}).first()
    if not owner:
        raise HTTPException(status_code=404, detail="Commande introuvable")
    rows = db.execute(text("""
        SELECT id, order_id, item_id, item_name, quantity, unit_price, total_price, created_at
        FROM order_items WHERE order_id = :oid ORDER BY created_at, item_name
    """), {"oid": str(order_id)}).mappings().all()
    return [{k: (str(v) if k in ("id", "order_id", "item_id") and v is not None else v) for k, v in r.items()} for r in rows]


@router.post("/orders/{order_id}/cancel/")
def cancel_order(
    request: Request,
    order_id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("inventory:write")),
):
    """Annule une vente : statut CANCELLED, articles remis en stock, trace
    d'audit. Pas de suppression physique : une vente encaissée reste une
    trace financière (même règle que l'annulation des paiements). La page
    proposait une corbeille sans action et `DELETE /inventory/orders/{id}/`
    n'existait pas."""
    tenant_id = str(resolve_current_tenant_id(request, current_user, db))
    order = db.execute(text(
        "SELECT id, status, total_amount FROM orders WHERE id = :oid AND tenant_id = :tid FOR UPDATE"
    ), {"oid": str(order_id), "tid": tenant_id}).mappings().first()
    if not order:
        raise HTTPException(status_code=404, detail="Commande introuvable")
    if (order["status"] or "").upper() == "CANCELLED":
        raise HTTPException(status_code=409, detail="Cette vente est déjà annulée")
    lines = db.execute(text(
        "SELECT item_id, quantity FROM order_items WHERE order_id = :oid AND item_id IS NOT NULL"
    ), {"oid": str(order_id)}).mappings().all()
    for line in lines:
        db.execute(text(
            "UPDATE inventory_items SET stock_quantity = stock_quantity + :qty WHERE id = :iid AND tenant_id = :tid"
        ), {"qty": line["quantity"], "iid": str(line["item_id"]), "tid": tenant_id})
    db.execute(text(
        "UPDATE orders SET status = 'CANCELLED', updated_at = now() WHERE id = :oid AND tenant_id = :tid"
    ), {"oid": str(order_id), "tid": tenant_id})
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id,
              action="CANCEL_ORDER", resource_type="ORDER", resource_id=str(order_id),
              details={"previous_status": order["status"], "total_amount": float(order["total_amount"] or 0),
                       "restocked_lines": len(lines)})
    db.commit()
    return {"id": str(order_id), "status": "CANCELLED", "restocked_lines": len(lines)}
