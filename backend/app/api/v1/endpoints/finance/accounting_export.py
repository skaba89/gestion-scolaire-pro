"""Export comptable : préparer un lot, l'approuver à deux, le télécharger.

``payments:write`` partout : ``payments:read`` est aussi le droit des parents. Les comptes limités à un
cycle sont refusés (registre ``cycle_routes``, refus par défaut) : ils ne voient qu'une partie de la caisse.
"""
import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings as app_settings
from app.core.database import get_db
from app.core.security import require_permission
from app.core.tenant_resolution import resolve_current_tenant_id
from app.models.accounting_batch import AccountingBatch
from app.models.tenant import Tenant
from app.models.user import User
from app.services import accounting_export as export
from app.utils.audit import log_audit

router = APIRouter()
EXCLUDED_SHOWN = 20

Account = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{2,12}$")]
Journal = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{1,8}$")]


class ExportSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    journal: Journal
    credit_account: Account
    accounts: Dict[Literal[export.METHODS], Account]


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date


def _tenant_id(request: Request, current_user: dict, db: Session) -> str:
    tenant_id = resolve_current_tenant_id(request, current_user, db)
    if not tenant_id:
        raise HTTPException(status_code=400, detail="Tenant ID required")
    return str(tenant_id)


def _require_enabled() -> None:
    if not app_settings.ACCOUNTING_EXPORT_ENABLED:
        raise HTTPException(status_code=404, detail="L'export comptable n'est pas activé.")


def _tenant(db: Session, tenant_id: str) -> Tenant:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).populate_existing().first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="Établissement introuvable.")
    return tenant


def _refuse(db: Session, error: export.ExportError):
    db.rollback()
    raise HTTPException(status_code=error.status_code, detail=error.message)


def _batch(db: Session, tenant_id: str, batch_id: uuid.UUID) -> AccountingBatch:
    batch = db.query(AccountingBatch).filter(
        AccountingBatch.id == batch_id, AccountingBatch.tenant_id == tenant_id).populate_existing().first()
    if batch is None:
        raise HTTPException(status_code=404, detail="Lot introuvable.")
    return batch


def _utc(value: Optional[datetime]) -> Optional[str]:
    return f"{value.replace(tzinfo=None, microsecond=0).isoformat()}Z" if value else None


def _payload(batch: AccountingBatch, user_id, names: dict) -> dict:
    return {
        "id": str(batch.id), "number": batch.number, "day": batch.day.isoformat(), "status": batch.status,
        "groups": batch.groups, "sha256": batch.sha256, "created_at": _utc(batch.created_at),
        "created_by": names.get(str(batch.created_by_user_id)),
        "decided_by": names.get(str(batch.decided_by_user_id)),
        "decided_at": _utc(batch.decided_at),
        "first_downloaded_at": _utc(batch.first_downloaded_at),
        "can_approve": batch.status == "PREPARED" and str(batch.created_by_user_id) != str(user_id),
    }


def _names(db: Session, tenant_id: str, batches) -> dict:
    ids = {i for b in batches for i in (b.created_by_user_id, b.decided_by_user_id) if i}
    rows = db.query(User.id, User.first_name, User.last_name).filter(
        User.tenant_id == tenant_id, User.id.in_(ids)).all() if ids else []
    return {str(i): " ".join(filter(None, (first, last))) for i, first, last in rows}


@router.get("/")
def read_export(
    request: Request,
    day: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """État de l'export : réglages, mouvements en attente jusqu'à ``day``, paiements écartés, anomalies."""
    if not app_settings.ACCOUNTING_EXPORT_ENABLED:
        return {"enabled": False}
    tenant_id = _tenant_id(request, current_user, db)
    config = export.configuration(_tenant(db, tenant_id).settings)
    answer = {"enabled": True, "settings": config or None, "pending": [], "excluded": [], "excluded_count": 0,
              "mismatches": 0}
    if not config:
        return answer
    lines, excluded = export.movements(
        db, tenant_id, date.fromisoformat(config["start_date"]), day or date.today())
    return {**answer, "pending": export.group(lines), "excluded": excluded[:EXCLUDED_SHOWN],
            "excluded_count": len(excluded), "mismatches": export.mismatches(db, tenant_id)}


@router.put("/settings/", dependencies=[Depends(_require_enabled)])
def update_settings(
    request: Request,
    body: ExportSettings,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Comptes et date de départ. La date est figée dès le premier lot : la changer créerait un trou."""
    tenant_id = _tenant_id(request, current_user, db)
    export.lock(db, tenant_id)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).populate_existing().with_for_update().first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="Établissement introuvable.")
    before = export.configuration(tenant.settings)
    value = body.model_dump(mode="json")
    if before and before["start_date"] != value["start_date"] and db.query(AccountingBatch.id).filter(
            AccountingBatch.tenant_id == tenant_id).first():
        raise HTTPException(status_code=409, detail="La date de départ ne peut plus changer après un premier lot.")
    tenant.settings = {**(tenant.settings or {}), export.SETTINGS_KEY: value}
    flag_modified(tenant, "settings")
    log_audit(db, user_id=current_user.get("id"), tenant_id=tenant_id, action="UPDATE_ACCOUNTING_EXPORT",
              resource_type="TENANT", resource_id=tenant_id, details={"from": before or None, "to": value})
    db.commit()
    return value


@router.get("/batches/", dependencies=[Depends(_require_enabled)])
def list_batches(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    tenant_id = _tenant_id(request, current_user, db)
    query = db.query(AccountingBatch).filter(AccountingBatch.tenant_id == tenant_id)
    batches = query.order_by(AccountingBatch.created_at.desc(), AccountingBatch.id).offset(skip).limit(limit).all()
    names = _names(db, tenant_id, batches)
    return {"items": [_payload(b, current_user.get("id"), names) for b in batches], "total": query.count()}


@router.post("/batches/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(_require_enabled)])
def prepare_batch(
    request: Request,
    body: BatchRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Prépare un lot. Un double clic ne crée pas de doublon : le second ne trouve plus rien à exporter."""
    if body.day > date.today():
        raise HTTPException(status_code=422, detail="Le jour ne peut pas être dans le futur.")
    tenant_id, user_id = _tenant_id(request, current_user, db), current_user.get("id")
    export.lock(db, tenant_id)
    try:
        batch = export.prepare(db, tenant_id, _tenant(db, tenant_id).settings, body.day, user_id)
    except export.ExportError as error:
        _refuse(db, error)
    return _saved(db, tenant_id, user_id, batch, "PREPARE_ACCOUNTING_BATCH")


def _saved(db: Session, tenant_id: str, user_id, batch: AccountingBatch, action: str) -> dict:
    log_audit(db, user_id=user_id, tenant_id=tenant_id, action=action, resource_type="ACCOUNTING_BATCH",
              resource_id=str(batch.id), details={"number": batch.number, "sha256": batch.sha256})
    answer = _payload(batch, user_id, _names(db, tenant_id, [batch]))
    db.commit()
    return answer


@router.post("/batches/{batch_id}/{decision}/", dependencies=[Depends(_require_enabled)])
def decide_batch(
    request: Request,
    batch_id: uuid.UUID,
    decision: Literal["approve", "cancel"],
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    tenant_id, user_id = _tenant_id(request, current_user, db), current_user.get("id")
    export.lock(db, tenant_id)
    batch = _batch(db, tenant_id, batch_id)
    new_status = "APPROVED" if decision == "approve" else "CANCELLED"
    try:
        export.decide(db, batch, new_status, user_id)
    except export.ExportError as error:
        _refuse(db, error)
    return _saved(db, tenant_id, user_id, batch, f"{decision.upper()}_ACCOUNTING_BATCH")


@router.get("/batches/{batch_id}/file/", dependencies=[Depends(_require_enabled)])
def download_batch(
    request: Request,
    batch_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_permission("payments:write")),
):
    """Fichier d'un lot approuvé, toujours identique à celui qui a été approuvé."""
    tenant_id = _tenant_id(request, current_user, db)
    batch = _batch(db, tenant_id, batch_id)
    if batch.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Le lot doit être approuvé avant le téléchargement.")
    content, name = batch.content, f"{batch.number}.csv"
    if batch.first_downloaded_at is None:
        batch.first_downloaded_at = datetime.now(timezone.utc).replace(tzinfo=None)
    _saved(db, tenant_id, current_user.get("id"), batch, "DOWNLOAD_ACCOUNTING_BATCH")
    return Response(content, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
