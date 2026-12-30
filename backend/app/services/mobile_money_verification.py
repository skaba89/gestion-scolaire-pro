"""Vérification chez l'opérateur d'une initiation restée sans confirmation (#676, étape 2).

Appelée quand une nouvelle demande, ou un déblocage par l'établissement, vise une
facture bloquée ; et chaque heure pour les établissements dont
``settings.onlinePaymentReconciliation`` vaut exactement ``true`` (désactivé par
défaut, à activer après la recette en sandbox).

- payé : crédit par le même code que les webhooks (un seul crédit possible) ;
- refusé ou expiré chez l'opérateur : l'initiation est close, la facture libre ;
- en attente, opérateur muet, réponse inconnue, transaction introuvable : rien ne
  change, la facture reste bloquée.

Le paiement reste PENDING dans tous les cas non payés : une confirmation tardive
demeure rapprochable. Aucun verrou SQL n'est tenu pendant l'appel. PayTech n'est
pas vérifiable : seul l'établissement peut décider.
"""
import logging
import time
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import platform_db_session, worker_db_session
from app.models.payment_initiation import ACTIVE_STATUSES, PaymentInitiation
from app.services import mobile_money_initiation as mmi
from app.services.payment_gateways import GatewayCheck, GatewayUnavailable, get_gateway

logger = logging.getLogger(__name__)

CHECKABLE = ("cinetpay", "wave", "orange_money")

CONFIRMED = "confirmed"      # payé et crédité
CLOSED = "closed"            # sans débit : facture libre
REVIEW = "manual_review"     # encaissé par l'opérateur, mais non imputable
PENDING = "pending"          # en cours chez l'opérateur
UNAVAILABLE = "unavailable"  # état inconnu

MAX_AGE = timedelta(days=7)
MAX_PER_TENANT = 50
MAX_CONSECUTIVE_FAILURES = 3
TIME_BUDGET_SECONDS = 50     # s'ajoute à la relance CinetPay, sous job_timeout (300 s)

# Encaissement déjà signalé comme non imputé : à traiter par l'établissement.
FLAGGED_SQL = """EXISTS (
    SELECT 1 FROM payment_webhook_events e
     WHERE e.tenant_id = pi.tenant_id AND e.transaction_id = pi.transaction_id
       AND e.outcome = 'rejected' AND e.reason LIKE 'paiement encaissé non imputé%')"""


def _ask(gateway, provider: str, reference: str, amount: float, gateway_ref: str) -> GatewayCheck:
    if provider == "wave":
        return gateway.close_or_check(reference, gateway_ref)
    if provider == "orange_money":
        return gateway.check_transaction(reference, amount, gateway_ref)
    return gateway.check_transaction(reference)


def verify_initiation(db: Session, *, tenant_id: str, initiation_id: str) -> str:
    """Interroge l'opérateur et applique sa réponse. À appeler sans écriture en
    attente : la transaction en cours est fermée avant l'appel HTTP."""
    from app.api.v1.endpoints.operational.parents import _settle_gateway_payment, _tenant_gateway_settings

    query = db.query(PaymentInitiation).filter(
        PaymentInitiation.id == initiation_id, PaymentInitiation.tenant_id == tenant_id)
    row = query.populate_existing().first()
    if row is None or row.status not in ACTIVE_STATUSES:
        return CLOSED
    if row.provider not in CHECKABLE or not mmi.is_to_verify(row):
        return UNAVAILABLE
    flagged = db.execute(text(f"SELECT 1 FROM payment_initiations pi WHERE pi.id = :id AND {FLAGGED_SQL}"),
                         {"id": str(row.id)}).first()
    if flagged:
        return REVIEW
    gateway = get_gateway(row.provider, _tenant_gateway_settings(db, tenant_id))
    if gateway is None:
        return UNAVAILABLE
    provider, reference, amount = row.provider, row.transaction_id, float(row.amount)
    currency, invoice_id, gateway_ref = row.currency, str(row.invoice_id), row.gateway_ref or ""
    db.rollback()

    try:
        check = _ask(gateway, provider, reference, amount, gateway_ref)
    except GatewayUnavailable as exc:
        logger.warning("Payment initiation %s not verifiable now: %s", reference, exc)
        return UNAVAILABLE

    if check.status == "COMPLETED":
        alerts = BackgroundTasks()
        if check.currency is None and provider == "orange_money":
            # Orange confirme la commande au montant demandé, sans rappeler la devise.
            received = currency.upper()
        else:
            received = check.currency or "?"
        result = _settle_gateway_payment(
            db, alerts, gateway=provider, tenant_id=tenant_id, transaction_id=reference,
            amount=check.amount, currency=received)
        # Exécutées ici : FastAPI les abandonnerait si la requête finit en erreur.
        for task in alerts.tasks:
            task.func(*task.args, **task.kwargs)
        if result["status"] == "ok":
            return CONFIRMED
        # Une notification concurrente a pu créditer entre-temps.
        settled = db.execute(text("SELECT status FROM payments WHERE reference = :ref AND tenant_id = :tid"),
                             {"ref": reference, "tid": tenant_id}).scalar()
        return CONFIRMED if str(settled or "").upper() == "COMPLETED" else REVIEW

    if check.status == "FAILED":
        mmi.lock_invoice(db, tenant_id, invoice_id)
        row = query.populate_existing().with_for_update().one()
        if row.status in ACTIVE_STATUSES:
            row.status = "EXPIRED"
            row.error = "close : l'opérateur indique qu'aucun paiement n'a abouti"
            row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
            logger.info("Payment initiation %s closed by operator answer", reference)
        db.commit()
        return CLOSED
    return PENDING


def verify_blocked_invoice(db: Session, *, tenant_id: str, invoice_id: str) -> str | None:
    """Vérifie l'initiation ancienne qui bloque la facture, s'il y en a une."""
    row = mmi.active_initiation(db, tenant_id, invoice_id)
    if row is None or not mmi.is_to_verify(row):
        return None
    return verify_initiation(db, tenant_id=tenant_id, initiation_id=str(row.id))


# ─── Passe horaire (option par établissement) ─────────────────────────────────

def enabled_tenants() -> list[str]:
    from app.models.tenant import Tenant

    with platform_db_session() as db:
        rows = db.query(Tenant.id, Tenant.settings).all()
    return [str(tid) for tid, conf in rows
            if isinstance(conf, dict) and conf.get("onlinePaymentReconciliation") is True]


def _candidates(tenant_id: str) -> list[str]:
    cutoff = mmi.verification_cutoff()
    with worker_db_session(tenant_id) as db:
        return [str(value) for value in db.execute(text(f"""
            SELECT pi.id FROM payment_initiations pi
             WHERE pi.tenant_id = :tid AND pi.status IN ('RESERVED', 'INITIATED', 'UNCERTAIN')
               AND pi.provider IN ('cinetpay', 'wave', 'orange_money')
               AND pi.created_at < :cutoff AND pi.created_at >= :oldest AND NOT {FLAGGED_SQL}
               AND EXISTS (SELECT 1 FROM payments p WHERE p.id = pi.payment_id AND p.status = 'PENDING')
             ORDER BY random() LIMIT :limit
        """), {"tid": tenant_id, "cutoff": cutoff, "oldest": cutoff - MAX_AGE, "limit": MAX_PER_TENANT}).scalars()]


def verify_tenants(tenants: list[str]) -> dict:
    summary = {CONFIRMED: 0, CLOSED: 0, REVIEW: 0, PENDING: 0, UNAVAILABLE: 0, "errors": 0}
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    for tenant_id in tenants:
        failures = 0
        try:
            candidates = _candidates(tenant_id)
        except Exception as exc:
            logger.error("Initiation check: tenant %s skipped (%s)", tenant_id, type(exc).__name__)
            summary["errors"] += 1
            continue
        for initiation_id in candidates:
            if time.monotonic() > deadline:
                logger.warning("Initiation check: time budget reached, rest left for the next run")
                return summary
            try:
                with worker_db_session(tenant_id) as db:
                    outcome = verify_initiation(db, tenant_id=tenant_id, initiation_id=initiation_id)
            except Exception as exc:
                summary["errors"] += 1
                logger.error("Initiation check: %s failed (%s)", initiation_id, type(exc).__name__)
                continue
            summary[outcome] += 1
            failures = failures + 1 if outcome == UNAVAILABLE else 0
            if failures >= MAX_CONSECUTIVE_FAILURES:
                break
    return summary
