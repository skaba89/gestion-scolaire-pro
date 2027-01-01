"""Export des encaissements vers la comptabilité (Kora), un lot à la fois.

    lot = encaissements et annulations présents en base − mouvements déjà exportés

Rien n'est branché sur le code des paiements : un chemin d'encaissement oublié est impossible, et une
panne ici ne bloque jamais la caisse. Un paiement annulé donne deux mouvements : l'encaissement à sa date,
puis l'annulation à la sienne. Le fichier ne contient que des totaux par jour et par mode de paiement :
ni élève, ni référence, ni numéro de facture.
"""
import csv
import hashlib
import io
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import func, insert, text
from sqlalchemy.orm import Session

from app.models.accounting_batch import AccountingBatch, AccountingBatchLine
from app.models.payment import PaymentMethod

# Clé protégée de ``tenant.settings`` : seule la route dédiée l'écrit (voir keep_protected_settings).
SETTINGS_KEY = "accountingExport"
METHODS = tuple(method.value for method in PaymentMethod)
CURRENCY = "GNF"
# Format d'import de Kora : séparateur « ; », dates ISO, montants entiers.
COLUMNS = ("journal", "ecriture", "date", "compte", "libelle", "debit", "credit")
MAX_LINE_AMOUNT = 10**13
LABELS = {"RECORDED": "Encaissements", "REVERSED": "Annulations d'encaissements"}
METHOD_LABELS = {"CASH": "especes", "BANK_TRANSFER": "virement", "MOBILE_MONEY": "mobile money",
                 "CARD": "carte", "CHECK": "cheque"}

# Une seule requête, donc une seule image de la base : un paiement annulé pendant la préparation est vu
# soit encaissé, soit annulé, jamais entre les deux. ``updated_at`` porte la date d'annulation.
_MOVEMENTS = text("""
    SELECT p.id, p.reference, p.amount, COALESCE(p.currency, 'GNF') AS currency, p.payment_method::text AS method,
           p.payment_date AS day, p.status::text AS status,
           GREATEST(p.updated_at::date, p.payment_date) AS reversed_day,
           p.payment_date >= :start AS in_period,
           EXISTS (SELECT 1 FROM accounting_batch_lines l
                   WHERE l.tenant_id = :tid AND l.payment_id = p.id AND l.kind = 'RECORDED') AS recorded_done,
           EXISTS (SELECT 1 FROM accounting_batch_lines l
                   WHERE l.tenant_id = :tid AND l.payment_id = p.id AND l.kind = 'REVERSED') AS reversed_done
    FROM payments p
    WHERE p.tenant_id = :tid AND p.status::text IN ('COMPLETED', 'REVERSED') AND p.payment_date <= :day
      AND (p.payment_date >= :start OR (p.status::text = 'REVERSED' AND p.updated_at::date >= :start))
    ORDER BY p.payment_date, p.id
""")

# Ce qui a été transmis ne correspond plus au paiement : à regarder, jamais corrigé automatiquement.
_MISMATCHES = text("""
    SELECT count(*) FROM accounting_batch_lines l
    LEFT JOIN payments p ON p.id = l.payment_id AND p.tenant_id = :tid
    WHERE l.tenant_id = :tid AND (
        p.id IS NULL OR p.amount <> l.amount OR p.payment_method::text <> l.method
        OR (l.kind = 'RECORDED' AND (p.payment_date <> l.day OR p.status::text NOT IN ('COMPLETED', 'REVERSED')))
        OR (l.kind = 'REVERSED' AND p.status::text <> 'REVERSED'))
""")


class ExportError(Exception):
    """Refus expliqué à l'utilisateur."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.message, self.status_code = message, status_code


def lock(db: Session, tenant_id) -> None:
    """Une seule préparation, décision ou modification de réglage à la fois par établissement."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"accounting-export:{tenant_id}"})


def configuration(settings) -> dict:
    value = (settings or {}).get(SETTINGS_KEY)
    return value if isinstance(value, dict) else {}


def movements(db: Session, tenant_id, start: date, day: date) -> tuple[list[dict], list[dict]]:
    """(mouvements à exporter, paiements écartés avec leur motif)."""
    ready, excluded = [], []
    for row in db.execute(_MOVEMENTS, {"tid": tenant_id, "start": start, "day": day}).mappings():
        reversal_due = row["status"] == "REVERSED" and not row["reversed_done"] and row["reversed_day"] <= day
        recording_due = row["in_period"] and not row["recorded_done"]
        if not recording_due and not reversal_due:
            continue
        reason = None
        if not row["in_period"] and not row["recorded_done"]:
            reason = "BEFORE_START"  # encaissement jamais transmis : son annulation seule fausserait la caisse
        elif row["currency"] != CURRENCY:
            reason = "CURRENCY"
        elif row["amount"] != row["amount"].to_integral_value():
            reason = "FRACTIONAL"  # jamais arrondi en silence
        if reason:
            excluded.append({"payment_id": str(row["id"]), "reference": row["reference"], "day": row["day"].isoformat(),
                             "amount": str(row["amount"]), "currency": row["currency"], "reason": reason})
            continue
        line = {"payment_id": row["id"], "method": row["method"], "amount": row["amount"].quantize(Decimal(1))}
        if recording_due:
            ready.append({**line, "kind": "RECORDED", "day": row["day"]})
        if reversal_due:
            ready.append({**line, "kind": "REVERSED", "day": row["reversed_day"]})
    return ready, excluded


def group(lines: list[dict]) -> list[dict]:
    """Totaux par jour, sens et mode. Montants en texte : un nombre JSON deviendrait un flottant."""
    totals: dict[tuple, list] = defaultdict(lambda: [0, Decimal(0)])
    for line in lines:
        total = totals[(line["day"], line["kind"], line["method"])]
        total[0] += 1
        total[1] += line["amount"]
    return [{"day": day.isoformat(), "kind": kind, "method": method, "count": count, "amount": str(amount)}
            for (day, kind, method), (count, amount) in sorted(totals.items())]


def render(config: dict, number: str, groups: list[dict]) -> str:
    """CSV d'import de Kora : une écriture équilibrée par groupe."""
    accounts = config.get("accounts") or {}
    missing = sorted({METHOD_LABELS[g["method"]] for g in groups if not accounts.get(g["method"])})
    if missing:
        raise ExportError(f"Compte comptable manquant pour : {', '.join(missing)}.")
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(COLUMNS)
    for position, g in enumerate(groups, 1):
        if int(g["amount"]) > MAX_LINE_AMOUNT:
            raise ExportError("Un total dépasse le montant maximal accepté par la comptabilité.")
        debit, credit = accounts[g["method"]], config["credit_account"]
        if g["kind"] == "REVERSED":
            debit, credit = credit, debit
        common = (config["journal"], f"{number}/{position:03}", g["day"])
        label = f"{LABELS[g['kind']]} {METHOD_LABELS[g['method']]} - lot {number}"
        writer.writerow((*common, debit, label, g["amount"], "0"))
        writer.writerow((*common, credit, label, "0", g["amount"]))
    return output.getvalue()


def prepare(db: Session, tenant_id, settings, day: date, user_id) -> AccountingBatch:
    """Crée un lot avec tout ce qui n'a pas encore été exporté jusqu'à ``day``. Appeler ``lock`` avant."""
    config = configuration(settings)
    if not config:
        raise ExportError("Renseignez d'abord les comptes et la date de départ.")
    start = date.fromisoformat(config["start_date"])
    if day < start:
        raise ExportError("Ce jour est antérieur à la date de départ de l'export.")
    lines, _ = movements(db, tenant_id, start, day)
    if not lines:
        raise ExportError("Aucun mouvement à exporter jusqu'à cette date.")
    rank = db.query(func.count(AccountingBatch.id)).filter(
        AccountingBatch.tenant_id == tenant_id, AccountingBatch.day == day).scalar() + 1
    number = f"GSP-{day:%Y%m%d}-{rank}"
    groups = group(lines)
    content = render(config, number, groups)
    batch = AccountingBatch(
        id=uuid.uuid4(), tenant_id=tenant_id, number=number, day=day, status="PREPARED", groups=groups, content=content,
        sha256=hashlib.sha256(content.encode()).hexdigest(), created_by_user_id=user_id,
    )
    db.add(batch)
    db.flush()
    db.execute(insert(AccountingBatchLine),
               [{"id": uuid.uuid4(), "tenant_id": batch.tenant_id, "batch_id": batch.id, **line} for line in lines])
    return batch


def decide(db: Session, batch: AccountingBatch, status: str, user_id) -> None:
    """Approuve (une autre personne que l'auteur) ou annule un lot encore préparé. Un lot approuvé est figé."""
    if batch.status != "PREPARED":
        raise ExportError("Ce lot a déjà été approuvé ou annulé.")
    if status == "APPROVED" and str(batch.created_by_user_id) == str(user_id):
        raise ExportError("Le lot doit être approuvé par une autre personne que celle qui l'a préparé.", 403)
    if status == "CANCELLED":
        # Les mouvements redeviennent exportables ; le lot annulé garde ses totaux.
        db.query(AccountingBatchLine).filter(
            AccountingBatchLine.tenant_id == batch.tenant_id, AccountingBatchLine.batch_id == batch.id,
        ).delete(synchronize_session=False)
    batch.status = status
    batch.decided_by_user_id = user_id
    batch.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)


def mismatches(db: Session, tenant_id) -> int:
    return db.execute(_MISMATCHES, {"tid": tenant_id}).scalar()
