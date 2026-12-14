"""Relances d'impayés : calcul du retard et regroupement par famille.

Le retard est **calculé à la lecture**, jamais stocké : aucun code ne pose le statut ``OVERDUE``, et
une facture payée en partie (``PARTIAL``) peut être en retard. Règles :

- facture ouverte (ni brouillon, ni soldée, ni annulée) avec un solde ;
- est exigible : les tranches échues de l'échéancier, plus la part hors échéancier (tout le montant
  s'il n'y en a pas) si l'échéance de la facture est passée ;
- est en retard : l'exigible moins ce qui a déjà été payé, borné par le solde ;
- un statut ``OVERDUE`` déjà enregistré (reprise de données) compte pour tout le solde.

Fragments SQL littéraux : la requête hôte nomme la facture ``i`` et lie ``:tenant_id``.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

from sqlalchemy import text

OPEN_INVOICE_SQL = "i.status NOT IN ('DRAFT', 'PAID', 'CANCELLED')"
REMAINING_SQL = "GREATEST(i.total_amount - COALESCE(i.paid_amount, 0), 0)"
SCHEDULE_JOIN_SQL = """
        LEFT JOIN (
            SELECT invoice_id, SUM(amount) AS scheduled,
                   COALESCE(SUM(amount) FILTER (WHERE due_date < CURRENT_DATE), 0) AS due_total
            FROM payment_schedules WHERE tenant_id = :tenant_id GROUP BY invoice_id
        ) sch ON sch.invoice_id = i.id"""
# Plus ancienne tranche que les versements ne couvrent pas encore (requête des relances seulement).
NEXT_DUE_JOIN_SQL = """
            LEFT JOIN LATERAL (
                SELECT MIN(c.due_date) FILTER (WHERE c.cumulative > COALESCE(i.paid_amount, 0)) AS due_date
                FROM (
                    SELECT ps.due_date,
                           SUM(ps.amount) OVER (ORDER BY ps.due_date, ps.installment_number, ps.id) AS cumulative
                    FROM payment_schedules ps
                    WHERE ps.invoice_id = i.id AND ps.tenant_id = :tenant_id AND sch.invoice_id IS NOT NULL
                ) c
            ) next ON TRUE"""
OVERDUE_AMOUNT_SQL = f"""(CASE
            WHEN NOT ({OPEN_INVOICE_SQL}) THEN 0
            WHEN i.status = 'OVERDUE' THEN {REMAINING_SQL}
            ELSE LEAST({REMAINING_SQL}, GREATEST(
                COALESCE(sch.due_total, 0) - COALESCE(i.paid_amount, 0)
                + CASE WHEN i.due_date < CURRENT_DATE THEN GREATEST(i.total_amount - COALESCE(sch.scheduled, 0), 0) ELSE 0 END, 0))
        END)"""


@dataclass
class InvoiceDue:
    invoice_id: str
    number: str
    student_id: str
    student_name: str
    amount: float
    currency: str
    due_date: Optional[date]


@dataclass
class FamilyReminder:
    parent_id: str
    parent_name: str
    phone: Optional[str]
    email: Optional[str]
    opted_out: bool
    invoices: List[InvoiceDue] = field(default_factory=list)
    already_sent: bool = False

    @property
    def totals(self) -> Dict[str, float]:
        return _totals(self.invoices)

    @property
    def amount_label(self) -> str:
        return _money(self.totals)

    @property
    def students(self) -> Dict[str, str]:
        return {inv.student_id: inv.student_name for inv in self.invoices}

    @property
    def student_label(self) -> str:
        return ", ".join(self.students.values())

    @property
    def invoice_label(self) -> str:
        """Référence de la plus ancienne facture : le modèle WhatsApp validé n'en décrit qu'une."""
        others = len(self.invoices) - 1
        suffix = f" et {others} autre{'s' if others > 1 else ''}" if others else ""
        return f"{self.invoices[0].number}{suffix}"

    @property
    def due_label(self) -> str:
        return _day(self.invoices[0].due_date)

    @property
    def details(self) -> List[str]:
        """Une ligne par enfant : montant, puis factures et échéances."""
        lines = []
        for student_id, name in self.students.items():
            own = [inv for inv in self.invoices if inv.student_id == student_id]
            refs = ", ".join(f"{inv.number}, échéance {_day(inv.due_date)}" for inv in own)
            lines.append(f"{name} : {_money(_totals(own))} ({refs})")
        return lines

    @property
    def message(self) -> str:
        if len(self.invoices) == 1:
            return (f"La facture {self.invoice_label} de {self.amount_label} pour {self.student_label} "
                    f"est en attente (échéance : {self.due_label}).")
        return f"{len(self.invoices)} factures en attente, total {self.amount_label}. " + " ; ".join(self.details) + "."

    def job_id(self, today: date) -> str:
        digest = hashlib.sha256(self.message.encode()).hexdigest()[:16]
        return f"wa:payment_reminder:{self.parent_id}:{today.isoformat()}:{digest}"


@dataclass
class ReminderPlan:
    families: List[FamilyReminder]
    invoices: List[InvoiceDue]
    students_without_parent: int

    @property
    def to_send(self) -> List[FamilyReminder]:
        return [family for family in self.families if not family.already_sent]

    @property
    def totals(self) -> Dict[str, float]:
        """Chaque facture comptée une fois, même si deux parents la reçoivent."""
        return _totals(self.invoices)


def _totals(invoices: List[InvoiceDue]) -> Dict[str, float]:
    totals: Dict[str, float] = {}
    for inv in invoices:
        totals[inv.currency] = totals.get(inv.currency, 0.0) + inv.amount
    return totals


def _money(totals: Dict[str, float]) -> str:
    return " + ".join(f"{amount:,.0f}".replace(",", " ") + f" {currency}" for currency, amount in totals.items())


def _day(value: Optional[date]) -> str:
    return value.strftime("%d/%m/%Y") if value else "non définie"


def build_reminder_plan(db, tenant_id, *, scope_sql: str = "", scope_binds=(), invoice_ids=None) -> ReminderPlan:
    """Familles à relancer. Sans ``invoice_ids`` : toutes les sommes en retard. Avec : les factures
    choisies qui ont un solde, pour leur retard ou, à défaut, pour leur solde. ``scope_sql`` porte sur
    ``s.id`` (périmètre par cycle). Lecture seule, sans plafond silencieux."""
    params = {"tenant_id": str(tenant_id)}
    selection = "x.overdue > 0"
    chosen = ""
    if invoice_ids:
        chosen = " AND i.id = ANY(CAST(:ids AS uuid[]))"
        selection = "x.remaining > 0"
        params["ids"] = [str(value) for value in invoice_ids]
    rows = db.execute(text(f"""
        SELECT x.*, u.id AS parent_id, u.first_name AS parent_first, u.last_name AS parent_last,
               u.phone AS parent_phone, u.email AS parent_email, COALESCE(np.payments, TRUE) AS wants_payments
        FROM (
            SELECT i.id, i.invoice_number, COALESCE(i.currency, 'GNF') AS currency,
                   s.id AS student_id, s.first_name AS student_first, s.last_name AS student_last,
                   COALESCE(LEAST(next.due_date, CASE WHEN i.total_amount > sch.scheduled THEN i.due_date END),
                            i.due_date) AS due_date,
                   {REMAINING_SQL} AS remaining, {OVERDUE_AMOUNT_SQL} AS overdue
            FROM invoices i
            JOIN students s ON s.id = i.student_id AND s.tenant_id = :tenant_id{SCHEDULE_JOIN_SQL}{NEXT_DUE_JOIN_SQL}
            WHERE i.tenant_id = :tenant_id AND {OPEN_INVOICE_SQL}{chosen}{scope_sql}
        ) x
        -- FIN-REMIND-01 : le lien parent-élève est lu dans l'établissement courant uniquement.
        LEFT JOIN parent_students ps ON ps.student_id = x.student_id AND ps.tenant_id = :tenant_id
        LEFT JOIN users u ON u.id = ps.parent_id AND u.tenant_id = :tenant_id
        LEFT JOIN notification_preferences np ON np.user_id = u.id
        WHERE {selection}
        ORDER BY x.due_date NULLS LAST, x.invoice_number, x.id
    """).bindparams(*scope_binds), params).mappings().all()

    families: Dict[str, FamilyReminder] = {}
    invoices: Dict[str, InvoiceDue] = {}
    reached, students = set(), set()
    for row in rows:
        invoice_id, student_id = str(row["id"]), str(row["student_id"])
        due = invoices.setdefault(invoice_id, InvoiceDue(
            invoice_id=invoice_id, number=row["invoice_number"] or invoice_id[:8], student_id=student_id,
            student_name=f"{row['student_first'] or ''} {row['student_last'] or ''}".strip(),
            amount=float(row["overdue"] or 0) or float(row["remaining"]),
            currency=row["currency"], due_date=row["due_date"],
        ))
        students.add(student_id)
        if row["parent_id"] is None:
            continue
        reached.add(student_id)
        family = families.setdefault(str(row["parent_id"]), FamilyReminder(
            parent_id=str(row["parent_id"]),
            parent_name=f"{row['parent_first'] or ''} {row['parent_last'] or ''}".strip() or "Parent",
            phone=row["parent_phone"], email=row["parent_email"], opted_out=not row["wants_payments"],
        ))
        if due not in family.invoices:
            family.invoices.append(due)

    if families:
        sent = {(str(r.user_id), r.message) for r in db.execute(text("""
            SELECT user_id, message FROM notifications
            WHERE tenant_id = :tenant_id AND type = 'PAYMENT_REMINDER' AND created_at >= CURRENT_DATE
        """), {"tenant_id": str(tenant_id)})}
        for family in families.values():
            family.already_sent = (family.parent_id, family.message) in sent
    return ReminderPlan(list(families.values()), list(invoices.values()), len(students - reached))
