"""Initiation Mobile Money idempotente (P0 Mobile Money, plan approuvé le 2026-12-07).

Invariants (docs/readiness/2026-12-26/P0-MOBILE-MONEY-IDEMPOTENCY-APPROVAL-PLAN.md) :

1. Au plus une initiation active (RESERVED, INITIATED, UNCERTAIN) par facture,
   garantie par l'index unique partiel ``ux_payment_initiations_active_invoice``
   et non par un contrôle applicatif seul.
2. La réservation ET le paiement PENDING portant la référence opérateur sont
   validés en base AVANT l'appel HTTP : une notification ou la relance
   (``payment_reconciliation``) peut toujours rapprocher un paiement accepté
   par l'opérateur, même si la réponse HTTP a été perdue.
3. Aucun verrou SQL n'est tenu pendant l'appel à l'opérateur.
4. Délai dépassé, coupure ou réponse illisible : UNCERTAIN, jamais FAILED ;
   aucune nouvelle initiation n'est permise tant que l'état n'est pas résolu.
   Le temps seul ne libère jamais une facture (#676) : la famille a peut-être
   été débitée. Il faut un règlement confirmé, un refus de l'opérateur
   (``mobile_money_verification``) ou une décision motivée de l'établissement (``release_initiation``).
5. Une même clé d'idempotence rejouée renvoie l'état existant ; avec un autre
   contenu, elle est refusée (409).

Le crédit de la facture reste du seul ressort du webhook signé ou de la
relance CinetPay (``_confirm_gateway_payment``), qui refuse tout dépassement
du reste à payer : une initiation libérée puis payée ne peut pas créditer
deux fois.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.payment_initiation import ACTIVE_STATUSES, PaymentInitiation
from app.services.payment_gateways import GatewayResult, PaymentGateway, new_transaction_id
from app.utils.money import to_cents

logger = logging.getLogger(__name__)

# Une réservation dont le processus a disparu (crash, redéploiement) après
# l'écriture en base : l'appel HTTP a peut-être eu lieu. Au-delà de ce délai,
# supérieur au délai HTTP de l'opérateur (15 s), elle devient UNCERTAIN.
RESERVATION_LEASE = timedelta(seconds=60)
# Délai minimal avant qu'une initiation sans confirmation (page abandonnée ou
# issue incertaine) soit à vérifier et puisse être libérée par l'établissement.
# Passé ce délai, elle reste active : l'ancienne page a pu être payée. Le
# paiement PENDING est toujours conservé : une confirmation tardive reste
# rapprochée, sans double crédit.
VERIFY_AFTER = timedelta(minutes=30)
# États annoncés à l'appelant, jamais enregistrés.
TO_VERIFY = "TO_VERIFY"
CONFIRMED = "CONFIRMED"
_TO_VERIFY_MESSAGE = (
    "Un paiement en ligne sans confirmation existe déjà pour cette facture. Ne payez pas de nouveau : "
    "l'établissement doit d'abord vérifier s'il a été débité."
)

IDEMPOTENCY_HEADERS = ("idempotency-key", "x-idempotency-key")


@dataclass
class InitiationResult:
    initiation: PaymentInitiation
    replayed: bool


def idempotency_key_from(request) -> Optional[str]:
    for header in IDEMPOTENCY_HEADERS:
        value = (request.headers.get(header) or "").strip()
        if value:
            if len(value) > 255:
                raise _http(400, "Clé d'idempotence trop longue")
            return value
    return None


def _request_hash(*, invoice_id: str, provider: str, amount: float, currency: str) -> str:
    canonical = json.dumps(
        {"invoice_id": invoice_id, "provider": provider, "amount": str(Decimal(str(amount))), "currency": currency},
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _now() -> datetime:
    # Colonnes DateTime sans fuseau, en UTC (TimestampMixin).
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _age(row: PaymentInitiation) -> timedelta:
    created = row.created_at
    if created.tzinfo is not None:
        created = created.astimezone(timezone.utc).replace(tzinfo=None)
    return _now() - created


def is_to_verify(row: PaymentInitiation) -> bool:
    return _age(row) > VERIFY_AFTER


def _http(code: int, message: str, state: Optional[str] = None,
          reference: Optional[str] = None) -> HTTPException:
    """Détail texte (affiché tel quel par le frontend) ; état et référence en en-têtes."""
    headers = {}
    if state:
        headers["X-Payment-Initiation-Status"] = state
    if reference:
        headers["X-Payment-Reference"] = reference
    return HTTPException(status_code=code, detail=message, headers=headers or None)


def _conflict(row: PaymentInitiation) -> HTTPException:
    messages = {
        "RESERVED": "Un paiement en ligne est déjà en cours d'initiation pour cette facture.",
        "INITIATED": "Un paiement en ligne est déjà ouvert pour cette facture.",
        "UNCERTAIN": ("Le résultat du précédent paiement en ligne doit être vérifié "
                      "auprès de l'opérateur. Ne payez pas de nouveau ; contactez l'établissement."),
    }
    return _http(409, messages.get(row.status, "Paiement en ligne déjà traité pour cette demande."),
                 row.status, row.transaction_id)


def _refresh_state(db: Session, row: PaymentInitiation) -> None:
    # Paiement déjà réglé (confirmé par l'opérateur) ou refusé : l'initiation
    # est close, une nouvelle demande sur la facture (reste à payer) est
    # permise. Sans cela, elle resterait « active » et une
    # seconde demande du même montant recevait l'ancien lien, déjà payé.
    if row.status in ACTIVE_STATUSES and row.payment_id is not None:
        payment_status = db.execute(text("SELECT status FROM payments WHERE id = :id"),
                                    {"id": str(row.payment_id)}).scalar()
        if payment_status is not None and str(payment_status).upper() != "PENDING":
            row.status = "EXPIRED"
            row.updated_at = _now()
            logger.info("Payment initiation %s closed: payment %s", row.transaction_id, payment_status)
            db.flush()
            return
    if row.status == "RESERVED" and _age(row) > RESERVATION_LEASE:
        row.status = "UNCERTAIN"
        row.error = "réservation interrompue avant l'enregistrement de la réponse de l'opérateur"
        row.updated_at = _now()
        logger.warning("Payment initiation %s lease expired: now UNCERTAIN", row.transaction_id)
    db.flush()


def lock_invoice(db: Session, tenant_id: str, invoice_id: str) -> None:
    if settings.is_sqlite:
        return
    db.execute(text("SELECT id FROM invoices WHERE id = :iid AND tenant_id = :tid FOR UPDATE"),
               {"iid": invoice_id, "tid": tenant_id})


def _require_outstanding(db: Session, tenant_id: str, invoice_id: str, amount: float) -> None:
    """Reste à payer relu sous le verrou de la facture : l'appelant l'a lu avant,
    et une confirmation a pu créditer la facture entre-temps."""
    inv = db.execute(text("SELECT total_amount, paid_amount FROM invoices WHERE id = :iid AND tenant_id = :tid"),
                     {"iid": invoice_id, "tid": tenant_id}).first()
    if inv is not None and to_cents(amount) > to_cents(inv[0]) - to_cents(inv[1]):
        db.commit()
        raise _http(409, "Un paiement vient d'être confirmé pour cette facture. Actualisez la page.", CONFIRMED)


def _by_key(db: Session, tenant_id: str, key: str) -> Optional[PaymentInitiation]:
    return db.query(PaymentInitiation).filter(
        PaymentInitiation.tenant_id == tenant_id, PaymentInitiation.idempotency_key == key,
    ).first()


def active_initiation(db: Session, tenant_id: str, invoice_id: str) -> Optional[PaymentInitiation]:
    return db.query(PaymentInitiation).filter(
        PaymentInitiation.tenant_id == tenant_id,
        PaymentInitiation.invoice_id == invoice_id,
        PaymentInitiation.status.in_(ACTIVE_STATUSES),
    ).first()


def _existing_answer(row: PaymentInitiation, request_hash: str) -> InitiationResult:
    """Réponse à une demande qui retrouve une initiation existante."""
    if is_to_verify(row):
        # Page ancienne : ni nouveau paiement, ni ancien lien (peut-être mort).
        raise _http(409, _TO_VERIFY_MESSAGE, TO_VERIFY, row.transaction_id)
    if row.request_hash != request_hash:
        raise _http(409, "Une autre demande de paiement en ligne (montant ou opérateur différent) "
                         "est en cours pour cette facture.", row.status)
    if row.status == "INITIATED" and row.payment_url:
        return InitiationResult(row, replayed=True)
    raise _conflict(row)


def _reserve(
    db: Session, *, tenant_id: str, user_id: Optional[str], invoice_id: str, student_id: str,
    provider: str, amount: float, currency: str, idempotency_key: Optional[str], request_hash: str,
    notes: str,
) -> InitiationResult:
    """Transaction 1 : réservation + paiement PENDING, validés avant tout HTTP."""
    lock_invoice(db, tenant_id, invoice_id)
    if idempotency_key:
        keyed = _by_key(db, tenant_id, idempotency_key)
        if keyed is not None:
            if keyed.status in ACTIVE_STATUSES:
                _refresh_state(db, keyed)
            result = _existing_answer(keyed, request_hash) if keyed.status in ACTIVE_STATUSES else None
            if result is None:
                db.commit()
                raise _http(409, "Cette demande de paiement est close ; utilisez une nouvelle clé.",
                            keyed.status, keyed.transaction_id)
            db.commit()
            return result

    active = active_initiation(db, tenant_id, invoice_id)
    if active is not None:
        _refresh_state(db, active)
        if active.status in ACTIVE_STATUSES:
            db.commit()
            return _existing_answer(active, request_hash)

    _require_outstanding(db, tenant_id, invoice_id, amount)
    transaction_id = new_transaction_id(provider)
    payment_id = str(uuid.uuid4())
    db.execute(text("""
        INSERT INTO payments
            (id, tenant_id, student_id, invoice_id, amount, currency,
             payment_method, reference, notes, status, payment_date, created_at, updated_at)
        VALUES
            (:id, :tenant_id, :student_id, :invoice_id, :amount, :currency,
             'MOBILE_MONEY', :reference, :notes, 'PENDING', CURRENT_DATE, NOW(), NOW())
    """), {
        "id": payment_id, "tenant_id": tenant_id, "student_id": student_id, "invoice_id": invoice_id,
        "amount": amount, "currency": currency, "reference": transaction_id, "notes": notes,
    })
    row = PaymentInitiation(
        id=uuid.uuid4(), tenant_id=tenant_id, invoice_id=invoice_id, payment_id=payment_id,
        provider=provider, transaction_id=transaction_id, amount=Decimal(str(amount)), currency=currency,
        status="RESERVED", idempotency_key=idempotency_key, request_hash=request_hash,
        created_by=user_id, created_at=_now(), updated_at=_now(),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Une demande concurrente a réservé la facture (ou la clé) entre-temps.
        db.rollback()
        winner = (_by_key(db, tenant_id, idempotency_key) if idempotency_key else None) \
            or active_initiation(db, tenant_id, invoice_id)
        if winner is None:
            raise _http(409, "Un paiement en ligne est déjà en cours pour cette facture.")
        return _existing_answer(winner, request_hash)
    return InitiationResult(row, replayed=False)


def _record_outcome(db: Session, row_id, payment_id, result: GatewayResult) -> PaymentInitiation:
    """Transaction 2 : état issu de la réponse (ou de l'absence de réponse)."""
    row = db.query(PaymentInitiation).filter(PaymentInitiation.id == row_id)
    if not settings.is_sqlite:
        row = row.with_for_update()
    row = row.one()
    if row.status not in ("RESERVED", "UNCERTAIN"):
        # Expirée entre-temps : on ne la ressuscite pas.
        db.commit()
        return row
    row.updated_at = _now()
    if result.success and result.payment_url:
        row.status = "INITIATED"
        row.payment_url = result.payment_url
        row.gateway_ref = result.gateway_ref
        db.execute(text("UPDATE payments SET transaction_id = :ref, updated_at = NOW() WHERE id = :id"),
                   {"ref": result.gateway_ref, "id": payment_id})
    elif result.uncertain or result.success:
        row.status = "UNCERTAIN"
        row.gateway_ref = result.gateway_ref
        row.error = (result.error or "résultat inconnu")[:500]
    else:
        # Refus explicite de l'opérateur : aucune transaction créée chez lui.
        row.status = "FAILED"
        row.error = (result.error or "refus de l'opérateur")[:500]
        db.execute(text(
            "UPDATE payments SET status = 'FAILED', updated_at = NOW() WHERE id = :id AND status = 'PENDING'"
        ), {"id": payment_id})
    db.commit()
    return row


def initiate_mobile_money(
    db: Session, *, gateway: PaymentGateway, provider: str, tenant_id: str, user_id: Optional[str],
    invoice_id: str, student_id: str, amount: float, currency: str, idempotency_key: Optional[str],
    gateway_kwargs: dict,
) -> InitiationResult:
    """Réserve, appelle l'opérateur une seule fois, enregistre l'issue.

    Lève HTTPException 409 (initiation déjà active), 502 (refus explicite) ou
    504 (issue inconnue). Retourne l'initiation INITIATED (nouvelle ou rejouée).
    """
    from app.services import mobile_money_verification as verification

    # Une ancienne initiation bloque la facture : demander son état à l'opérateur.
    if verification.verify_blocked_invoice(db, tenant_id=tenant_id, invoice_id=invoice_id) == verification.CONFIRMED:
        raise _http(409, "Le paiement précédent est confirmé. Actualisez la page avant de payer de nouveau.", CONFIRMED)

    request_hash = _request_hash(invoice_id=invoice_id, provider=provider, amount=amount, currency=currency)
    reserved = _reserve(
        db, tenant_id=tenant_id, user_id=user_id, invoice_id=invoice_id, student_id=student_id,
        provider=provider, amount=amount, currency=currency, idempotency_key=idempotency_key,
        request_hash=request_hash, notes=f"Passerelle {provider}",
    )
    if reserved.replayed:
        return reserved
    row_id, payment_id, transaction_id = reserved.initiation.id, reserved.initiation.payment_id, \
        reserved.initiation.transaction_id

    try:
        result = gateway.initiate(amount=amount, currency=currency, invoice_id=invoice_id,
                                  transaction_id=transaction_id, **gateway_kwargs)
    except Exception as exc:  # erreur imprévue : la requête a pu partir
        logger.error("Unexpected gateway error for %s: %s", transaction_id, exc, exc_info=True)
        result = GatewayResult(success=False, payment_url=None, transaction_id=transaction_id,
                               gateway_ref=None, error="erreur inattendue de la passerelle", uncertain=True)

    row = _record_outcome(db, row_id, payment_id, result)
    if row.status == "INITIATED":
        return InitiationResult(row, replayed=False)
    if row.status in ("UNCERTAIN", "RESERVED"):
        raise _http(504, "L'opérateur n'a pas confirmé la demande. Ne payez pas de nouveau : "
                         "l'établissement doit d'abord vérifier s'il y a eu un débit.",
                    "UNCERTAIN", transaction_id)
    raise _http(502, row.error or "Erreur passerelle de paiement", row.status, transaction_id)


def verification_cutoff() -> datetime:
    """Une initiation active créée avant cette date est à vérifier."""
    return _now() - VERIFY_AFTER


def release_initiation(db: Session, *, tenant_id: str, initiation_id: str) -> tuple[PaymentInitiation, bool]:
    """Décision de l'établissement : l'opérateur n'a pas débité, la facture
    redevient payable en ligne. L'appelant a vérifié la permission, le périmètre
    et le motif ; il journalise puis valide la transaction.

    Retourne (initiation, libérée). « False » : elle était déjà close (double
    clic, paiement confirmé entre-temps), rien n'a été décidé. Le paiement reste
    PENDING : une confirmation tardive est créditée ou signalée, jamais perdue.
    """
    query = db.query(PaymentInitiation).filter(
        PaymentInitiation.id == initiation_id, PaymentInitiation.tenant_id == tenant_id)
    row = query.first()
    if row is None:
        raise _http(404, "Paiement en ligne introuvable")
    # Même ordre de verrouillage que _reserve : facture, puis initiation.
    lock_invoice(db, tenant_id, str(row.invoice_id))
    if not settings.is_sqlite:
        row = query.populate_existing().with_for_update().one()
    _refresh_state(db, row)
    if row.status not in ACTIVE_STATUSES:
        return row, False
    if not is_to_verify(row):
        raise _http(409, "Ce paiement en ligne est trop récent : attendez 30 minutes avant de le débloquer.",
                    row.status, row.transaction_id)
    row.status = "EXPIRED"
    row.error = "libérée par l'établissement après vérification"
    row.updated_at = _now()
    db.flush()
    return row, True
