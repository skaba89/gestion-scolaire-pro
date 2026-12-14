"""Relances automatiques d'impayés : étapes autour de l'échéance, un message au plus par famille et par jour.

Déroulement : ``prepare_tenant`` (une transaction) réserve les étapes dans ``payment_reminder_log``, dont la
clé unique interdit tout doublon, et crée la notification dans l'application ; ``deliver_batch`` relit le solde
puis envoie. Un envoi au résultat incertain n'est jamais répété.
"""
import logging
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

from sqlalchemy import text

from app.core.database import platform_db_session, worker_db_session
from app.models.payment_reminder import PaymentReminderSettings
from app.services.debt_reminders import OPEN_INVOICE_SQL, REMAINING_SQL, FamilyReminder, InvoiceDue
from app.utils.audit import log_audit

logger = logging.getLogger(__name__)

DEFAULT_STAGES = [-3, 3, 15]
# Une étape manquée (dimanche, tâche arrêtée) est rattrapée pendant ces jours, puis abandonnée.
CATCH_UP_DAYS = 3
SUNDAY = 6

# Sommes restant dues par facture ET par échéance : tranches non couvertes par les versements, plus la part
# hors échéancier à l'échéance de la facture. Les versements couvrent les tranches les plus anciennes d'abord.
_DUE_SQL = f"""
    WITH open_invoices AS (
        SELECT i.id, i.student_id, i.invoice_number, COALESCE(i.currency, 'GNF') AS currency, i.due_date,
               i.total_amount, COALESCE(i.paid_amount, 0) AS paid, {REMAINING_SQL} AS remaining
        FROM invoices i
        WHERE i.tenant_id = :tenant_id AND {OPEN_INVOICE_SQL} AND {REMAINING_SQL} > 0
    ), installments AS (
        SELECT o.id, ps.due_date, ps.amount,
               SUM(ps.amount) OVER (PARTITION BY o.id ORDER BY ps.due_date, ps.installment_number, ps.id) AS cumulative
        FROM open_invoices o
        JOIN payment_schedules ps ON ps.invoice_id = o.id AND ps.tenant_id = :tenant_id
    ), scheduled AS (
        SELECT id, SUM(amount) AS amount FROM installments GROUP BY id
    ), due AS (
        SELECT n.id, n.due_date, LEAST(n.amount, n.cumulative - o.paid, o.remaining) AS amount
        FROM installments n JOIN open_invoices o ON o.id = n.id WHERE n.cumulative > o.paid
        UNION ALL
        SELECT o.id, o.due_date, LEAST(o.total_amount - COALESCE(s.amount, 0), o.remaining)
        FROM open_invoices o LEFT JOIN scheduled s ON s.id = o.id WHERE o.total_amount > COALESCE(s.amount, 0)
    ), grouped AS (
        SELECT id, due_date, SUM(amount) AS amount FROM due WHERE due_date BETWEEN :first_due AND :last_due
        GROUP BY id, due_date
    )
    SELECT g.due_date, g.amount, o.id AS invoice_id, o.invoice_number, o.currency,
           s.id AS student_id, s.first_name AS student_first, s.last_name AS student_last,
           u.id AS parent_id, u.first_name AS parent_first, u.last_name AS parent_last, u.phone,
           COALESCE(np.payments, TRUE) AS wants_payments
    FROM grouped g
    JOIN open_invoices o ON o.id = g.id
    JOIN students s ON s.id = o.student_id AND s.tenant_id = :tenant_id
    JOIN (SELECT DISTINCT parent_id, student_id FROM parent_students WHERE tenant_id = :tenant_id) link
      ON link.student_id = s.id
    JOIN users u ON u.id = link.parent_id AND u.tenant_id = :tenant_id
    LEFT JOIN notification_preferences np ON np.user_id = u.id
    ORDER BY g.due_date, o.invoice_number, o.id, u.id
"""


@dataclass
class DueItem:
    parent_id: str
    invoice: InvoiceDue
    stage: int
    row: dict

    @property
    def key(self):
        return self.parent_id, self.invoice.invoice_id, self.invoice.due_date, self.stage


def reached_stage(due: date, today: date, stages: Iterable[int], activated_on: date) -> Optional[int]:
    """Étape à envoyer aujourd'hui pour cette échéance, ou ``None``. Seule la plus récente compte."""
    days = (today - due).days
    stage = max((s for s in stages if s <= days), default=None)
    if stage is None or days - stage > CATCH_UP_DAYS or (stage < 0 < days):
        return None
    return stage if due + timedelta(days=stage) >= activated_on else None


def _due_rows(db, tenant_id: str, first_due: date, last_due: date) -> List[dict]:
    return [dict(r) for r in db.execute(text(_DUE_SQL), {
        "tenant_id": tenant_id, "first_due": first_due, "last_due": last_due}).mappings()]


def _items(rows: List[dict], today: date, stages: List[int], activated_on: date) -> List[DueItem]:
    items = []
    for row in rows:
        stage = reached_stage(row["due_date"], today, stages, activated_on)
        if stage is not None:
            items.append(DueItem(str(row["parent_id"]), _invoice(row), stage, row))
    return items


def _invoice(row: dict) -> InvoiceDue:
    return InvoiceDue(
        invoice_id=str(row["invoice_id"]), number=row["invoice_number"] or str(row["invoice_id"])[:8],
        student_id=str(row["student_id"]),
        student_name=f"{row['student_first'] or ''} {row['student_last'] or ''}".strip(),
        amount=float(row["amount"]), currency=row["currency"], due_date=row["due_date"])


def _family(row: dict, invoices: List[InvoiceDue]) -> FamilyReminder:
    return FamilyReminder(
        parent_id=str(row["parent_id"]),
        parent_name=f"{row['parent_first'] or ''} {row['parent_last'] or ''}".strip() or "Parent",
        phone=row["phone"], email=None, opted_out=not row["wants_payments"], invoices=invoices)


def _by_parent(items: List[DueItem]) -> Dict[str, List[DueItem]]:
    families: Dict[str, List[DueItem]] = {}
    for item in items:
        families.setdefault(item.parent_id, []).append(item)
    return families


def _window(today: date, stages: List[int]) -> tuple:
    return today - timedelta(days=max(stages) + CATCH_UP_DAYS), today - timedelta(days=min(stages))


def _logged(db, tenant_id: str, first_due: date) -> set:
    return {(str(r.parent_id), str(r.invoice_id), r.due_date, r.stage) for r in db.execute(text(
        "SELECT parent_id, invoice_id, due_date, stage FROM payment_reminder_log "
        "WHERE tenant_id = :tid AND due_date >= :first_due"), {"tid": tenant_id, "first_due": first_due})}


def _reminded_on(db, tenant_id: str, day: date) -> set:
    """Parents déjà relancés ce jour-là, à la main ou automatiquement."""
    return {str(r) for r in db.execute(text(
        "SELECT DISTINCT user_id FROM notifications WHERE tenant_id = :tid AND type = 'PAYMENT_REMINDER' "
        "AND created_at >= CAST(:day AS date)"), {"tid": tenant_id, "day": day}).scalars()}


def preview_week(db, tenant_id: str, stages: List[int], today: date, activated_on: Optional[date] = None) -> List[dict]:
    """Familles qui seraient relancées chacun des sept prochains jours, soldes actuels. Lecture seule."""
    activated_on = activated_on or today
    days = [today + timedelta(days=offset) for offset in range(7)]
    first_due, last_due = _window(today, stages)[0], _window(days[-1], stages)[1]
    rows = _due_rows(db, tenant_id, first_due, last_due)
    seen, result = _logged(db, tenant_id, first_due), []
    already = _reminded_on(db, tenant_id, today)
    for day in days:
        families: set = set()
        if day.weekday() != SUNDAY:
            for item in _items(rows, day, stages, activated_on):
                if item.key not in seen and not (day == today and item.parent_id in already):
                    seen.add(item.key)
                    families.add(item.parent_id)
        result.append({"date": day.isoformat(), "families": len(families)})
    return result


def prepare_tenant(tenant_id: str, today: date) -> List[str]:
    """Réserve les relances du jour et crée les notifications ; renvoie les lots à envoyer."""
    if today.weekday() == SUNDAY:
        return []
    with worker_db_session(tenant_id) as db:
        config = db.get(PaymentReminderSettings, uuid.UUID(tenant_id))
        if config is None or not config.enabled:
            return []
        # Même verrou que la relance manuelle : jamais deux calculs en même temps pour un établissement.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"payment_reminders:{tenant_id}"})
        stages = list(config.stages)
        first_due, last_due = _window(today, stages)
        logged, reminded = _logged(db, tenant_id, first_due), _reminded_on(db, tenant_id, today)
        items = [i for i in _items(_due_rows(db, tenant_id, first_due, last_due), today, stages, config.activated_on)
                 if i.key not in logged and i.parent_id not in reminded]
        logs, notices = [], []
        for parent_id, own in _by_parent(items).items():
            batch = str(uuid.uuid4())
            logs += [{"id": str(uuid.uuid4()), "tid": tenant_id, "batch": batch, "pid": parent_id,
                      "iid": i.invoice.invoice_id, "due": i.invoice.due_date, "stage": i.stage} for i in own]
            notices.append({"id": str(uuid.uuid4()), "tid": tenant_id, "pid": parent_id,
                            "msg": _family(own[0].row, [i.invoice for i in own]).message})
        if logs:
            db.execute(text(
                "INSERT INTO payment_reminder_log (id, tenant_id, batch_id, parent_id, invoice_id, due_date, stage, status) "
                "VALUES (:id, :tid, :batch, :pid, :iid, :due, :stage, 'QUEUED')"), logs)
            db.execute(text(
                "INSERT INTO notifications (id, tenant_id, user_id, type, title, message, is_read, created_at) "
                "VALUES (:id, :tid, :pid, 'PAYMENT_REMINDER', 'Rappel de paiement', :msg, false, NOW())"), notices)
            log_audit(db, user_id=None, tenant_id=tenant_id, action="AUTO_PAYMENT_REMINDERS", resource_type="INVOICE",
                      details={"family_count": len(notices), "line_count": len(logs)})
            db.flush()
        # Y compris les lots récents jamais partis (file indisponible, arrêt entre réservation et envoi).
        return [str(b) for b in db.execute(text(
            "SELECT DISTINCT batch_id FROM payment_reminder_log WHERE tenant_id = :tid AND status = 'QUEUED' "
            "AND created_at >= NOW() - INTERVAL '3 days'"), {"tid": tenant_id}).scalars()]


def enabled_tenants() -> List[str]:
    """Établissements actifs, abonnement en règle, ayant activé les relances."""
    from app.core.config import settings
    from app.models.tenant import Tenant
    from app.services.plan_catalog import ACCESS_FULL, subscription_access

    now = datetime.now(timezone.utc).replace(tzinfo=None)  # trial_ends_at est stocké en UTC sans fuseau
    with platform_db_session() as db:
        candidates = [str(t.id) for t in db.query(Tenant).filter(Tenant.is_active.is_(True))
                      if subscription_access(t, now, settings.SUBSCRIPTION_READ_ONLY_DAYS)[0] == ACCESS_FULL]
    enabled = []
    for tenant_id in candidates:  # table sous RLS : lue dans le contexte de chaque établissement
        with worker_db_session(tenant_id) as db:
            config = db.get(PaymentReminderSettings, uuid.UUID(tenant_id))
            if config is not None and config.enabled:
                enabled.append(tenant_id)
    return enabled


def _finish(tenant_id: str, batch_id: str, status: str, channel: Optional[str] = None) -> str:
    with worker_db_session(tenant_id) as db:
        db.execute(text("UPDATE payment_reminder_log SET status = :status, channel = COALESCE(:channel, channel), "
                        "processed_at = NOW() WHERE tenant_id = :tid AND batch_id = :batch"),
                   {"status": status, "channel": channel, "tid": tenant_id, "batch": batch_id})
    return status


def sms_used(db, tenant_id: str) -> int:
    """SMS tentés ce mois-ci, échecs compris : l'opérateur peut les avoir facturés."""
    return db.execute(text(
        "SELECT COUNT(DISTINCT batch_id) FROM payment_reminder_log WHERE tenant_id = :tid AND channel = 'sms' "
        "AND processed_at >= date_trunc('month', NOW())"), {"tid": tenant_id}).scalar() or 0


def _reserve_sms(tenant_id: str, batch_id: str) -> bool:
    """Compte le SMS AVANT l'envoi, sous verrou : le plafond tient même avec plusieurs envois simultanés."""
    with worker_db_session(tenant_id) as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"reminder_sms:{tenant_id}"})
        config = db.get(PaymentReminderSettings, uuid.UUID(tenant_id))
        if not config or not config.sms_fallback or sms_used(db, tenant_id) >= config.sms_monthly_cap:
            return False
        db.execute(text("UPDATE payment_reminder_log SET channel = 'sms', processed_at = NOW() "
                        "WHERE tenant_id = :tid AND batch_id = :batch"), {"tid": tenant_id, "batch": batch_id})
    return True


def _sms_text(school: str, family: FamilyReminder) -> str:
    """Court et sans accent : un accent réduit un SMS de 160 à 70 caractères."""
    body = f"{school} : reste a payer {family.amount_label}, echeance {family.due_label}. {family.student_label}"
    return unicodedata.normalize("NFKD", body).encode("ascii", "ignore").decode()[:160]


def deliver_batch(tenant_id: str, batch_id: str) -> str:
    """Envoie un message : WhatsApp, puis SMS si WhatsApp a échoué et si l'école l'a permis."""
    from app.models.tenant import Tenant
    from app.services.notifications import build_service_from_db
    from app.services.whatsapp_service import create_pending_event, mark_event_failed, mark_event_sent, send_whatsapp_template

    with worker_db_session(tenant_id) as db:
        claimed = db.execute(text(
            "UPDATE payment_reminder_log SET status = 'SENDING' WHERE tenant_id = :tid AND batch_id = :batch "
            "AND status = 'QUEUED' RETURNING parent_id, invoice_id, due_date"),
            {"tid": tenant_id, "batch": batch_id}).mappings().all()
    if not claimed:
        return "ALREADY_PROCESSED"

    parent_id = str(claimed[0]["parent_id"])
    wanted = {(str(r["invoice_id"]), r["due_date"]) for r in claimed}
    dues = [r["due_date"] for r in claimed]
    with worker_db_session(tenant_id) as db:
        config = db.get(PaymentReminderSettings, uuid.UUID(tenant_id))
        rows = [r for r in _due_rows(db, tenant_id, min(dues), max(dues))
                if str(r["parent_id"]) == parent_id and (str(r["invoice_id"]), r["due_date"]) in wanted]
        # Relances éteintes entre-temps, famille à jour, ou parent qui refuse ces messages : rien ne part.
        family = _family(rows[0], [_invoice(r) for r in rows]) if rows and config and config.enabled else None
        service = build_service_from_db(db, tenant_id) if family else None
    if family is None:
        return _finish(tenant_id, batch_id, "SKIPPED")
    if family.opted_out or not family.phone:
        return _finish(tenant_id, batch_id, "SKIPPED", "in_app")

    school = service.school_name if service else "Academy Guinéenne"
    common = {"tenant_id": tenant_id, "event_type": "payment_reminder_auto",
              "student_id": family.invoices[0].student_id, "parent_id": parent_id}
    with worker_db_session(tenant_id) as db:
        event = send_whatsapp_template(
            db, tenant_settings=db.get(Tenant, uuid.UUID(tenant_id)).settings or {}, to_phone=family.phone,
            template_key="payment_reminder", fallback_text=f"Rappel de paiement : {family.message}",
            body_vars=[family.parent_name, family.invoice_label, family.amount_label, family.due_label, school],
            uncertain_on_provider_exception=True, **common)
        outcome = event.status
    if outcome == "SENT":
        return _finish(tenant_id, batch_id, "SENT", "whatsapp")
    if outcome != "FAILED":  # résultat inconnu : un SMS pourrait doubler un message reçu
        return _finish(tenant_id, batch_id, "UNCERTAIN", "whatsapp")

    if not (service and service.sms.is_configured) or not _reserve_sms(tenant_id, batch_id):
        return _finish(tenant_id, batch_id, "FAILED", "whatsapp")
    with worker_db_session(tenant_id) as db:
        event = create_pending_event(db, channel="sms", recipient_phone=family.phone, **common)
        sent = service.sms.send(to_phone=family.phone, body=_sms_text(school, family))
        if sent:
            mark_event_sent(db, event, None)
        else:
            mark_event_failed(db, event, "Échec de l'envoi SMS")
    return _finish(tenant_id, batch_id, "SENT" if sent else "FAILED", "sms")
