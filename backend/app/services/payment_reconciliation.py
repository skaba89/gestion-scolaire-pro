"""Relecture chez CinetPay des paiements restés PENDING (PAY-RECON-01, LOT-05).

Rattrape une notification jamais arrivée. Désactivée par défaut : seul un
établissement dont `settings.cinetPayReconciliation` vaut exactement `true` est
traité, après la recette en sandbox. PayTech n'est pas couvert.

Le crédit passe par le même code que le webhook (verrou, montant, devise, solde) :
un paiement n'est crédité qu'une fois, quel que soit le premier arrivé.
"""
import logging
import time
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from sqlalchemy import text

from app.core.config import settings
from app.core.database import platform_db_session, worker_db_session
from app.services.payment_gateways import CinetPayGateway, GatewayUnavailable

logger = logging.getLogger(__name__)

MIN_AGE = timedelta(minutes=15)   # laisse la notification arriver
MAX_AGE = timedelta(days=7)       # au-delà : traitement humain
MAX_PER_TENANT = 50
MAX_CONSECUTIVE_FAILURES = 3
TIME_BUDGET_SECONDS = 200         # sous job_timeout (300 s)
REVIEW_REASON = "paiement encaissé non imputé"

# Références générées par CinetPayGateway.initiate(). Un paiement déjà signalé
# pour traitement manuel n'est plus relu : il a pu être saisi à la main depuis.
# Ordre aléatoire : des paiements abandonnés ne bloquent pas les suivants.
_CANDIDATES_SQL = text("""
    SELECT p.reference FROM payments p
     WHERE p.tenant_id = :tid AND p.status = 'PENDING' AND p.payment_method = 'MOBILE_MONEY'
       AND p.reference LIKE 'CP-%' AND p.created_at <= :newest AND p.created_at >= :oldest
       AND NOT EXISTS (
           SELECT 1 FROM payment_webhook_events e
            WHERE e.tenant_id = p.tenant_id AND e.transaction_id = p.reference
              AND e.outcome = 'rejected' AND e.reason LIKE :reviewed)
     ORDER BY random() LIMIT :limit
""")

# Même ordre de verrouillage que le webhook (paiement puis facture).
_LOCK_PAYMENT_SQL = (
    "SELECT invoice_id, created_at FROM payments WHERE reference = :ref AND tenant_id = :tid AND status = 'PENDING'"
)
_LOCK_INVOICE_SQL = "SELECT id FROM invoices WHERE id = :iid AND tenant_id = :tid"
_MANUAL_PAYMENT_SQL = text("""
    SELECT 1 FROM payments
     WHERE tenant_id = :tid AND invoice_id = :iid AND status = 'COMPLETED' AND created_at >= :since
       AND COALESCE(reference, '') NOT LIKE :cinetpay AND COALESCE(reference, '') NOT LIKE :paytech
     LIMIT 1
""")


def enabled_tenants() -> list[tuple[str, dict]]:
    from app.models.tenant import Tenant

    with platform_db_session() as db:
        rows = db.query(Tenant.id, Tenant.settings).all()
    return [
        (str(tid), conf) for tid, conf in rows
        if isinstance(conf, dict) and conf.get("cinetPayReconciliation") is True
        and conf.get("cinetPayApiKey") and conf.get("cinetPaySiteId")
    ]


def _candidates(tenant_id: str) -> list[str]:
    now = datetime.now(timezone.utc)
    with worker_db_session(tenant_id) as db:
        return list(db.execute(_CANDIDATES_SQL, {
            "tid": tenant_id, "newest": now - MIN_AGE, "oldest": now - MAX_AGE,
            "reviewed": f"{REVIEW_REASON}%", "limit": MAX_PER_TENANT,
        }).scalars())


def _settle(tenant_id: str, reference: str, check, alerts: BackgroundTasks) -> str:
    from app.api.v1.endpoints.operational.parents import _log_webhook_event, _settle_gateway_payment

    lock = "" if settings.is_sqlite else " FOR UPDATE"
    with worker_db_session(tenant_id) as db:
        payment = db.execute(text(_LOCK_PAYMENT_SQL + lock), {"ref": reference, "tid": tenant_id}).first()
        if payment is None:
            return "already_settled"
        # Facture verrouillée : aucun encaissement manuel ne peut s'intercaler
        # entre ce contrôle et le crédit.
        db.execute(text(_LOCK_INVOICE_SQL + lock), {"iid": str(payment.invoice_id), "tid": tenant_id})
        manual = db.execute(_MANUAL_PAYMENT_SQL, {
            "tid": tenant_id, "iid": str(payment.invoice_id), "since": payment.created_at,
            "cinetpay": "CP-" + "_" * 16, "paytech": "PT-" + "_" * 16,
        }).first()
        if manual:
            # Peut-être ce même paiement, saisi par le personnel : ne jamais le compter deux fois.
            db.rollback()
            _log_webhook_event(
                db, tenant_id=tenant_id, gateway="cinetpay", transaction_id=reference, outcome="rejected",
                reason=f"{REVIEW_REASON} : un encaissement a été saisi sur la facture depuis, "
                       "vérification manuelle requise", background_tasks=alerts,
            )
            return "manual_review"
        result = _settle_gateway_payment(
            db, alerts, gateway="cinetpay", tenant_id=tenant_id, transaction_id=reference,
            amount=check.amount, currency=check.currency or "?",
        )
        return "confirmed" if result["status"] == "ok" else "manual_review"


def reconcile_tenants(tenants: list[tuple[str, dict]], alerts: BackgroundTasks) -> dict:
    """Une passe. Aucune connexion n'est gardée pendant les appels à l'opérateur."""
    summary = {"checked": 0, "confirmed": 0, "already_settled": 0, "manual_review": 0,
               "pending": 0, "failed": 0, "unavailable": 0, "errors": 0}
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    for tenant_id, conf in tenants:
        failures = 0
        try:
            references = _candidates(tenant_id)
            gateway = CinetPayGateway(api_key=conf["cinetPayApiKey"], site_id=conf["cinetPaySiteId"])
        except Exception as exc:
            logger.error("Reconciliation: tenant %s skipped (%s)", tenant_id, type(exc).__name__)
            summary["errors"] += 1
            continue
        for reference in references:
            if time.monotonic() > deadline:
                logger.warning("Reconciliation: time budget reached, rest left for the next run")
                return summary
            try:
                check = gateway.check_transaction(reference)
                summary["checked"] += 1
                failures = 0
                # Un refus n'est pas écrit : le paiement reste PENDING, comme au webhook.
                outcome = (_settle(tenant_id, reference, check, alerts) if check.status == "COMPLETED"
                           else check.status.lower())
                summary[outcome] += 1
            except GatewayUnavailable as exc:
                summary["unavailable"] += 1
                failures += 1
                logger.warning("Reconciliation: check unavailable for %s: %s", reference, exc)
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    break
            except Exception as exc:
                summary["errors"] += 1
                logger.error("Reconciliation: %s failed (%s)", reference, type(exc).__name__)
    return summary
