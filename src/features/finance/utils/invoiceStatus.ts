import { format } from "date-fns";

interface InvoiceLike {
    status: string | null;
    due_date?: string | null;
    total_amount: number;
    paid_amount: number | null;
    has_payment_plan?: boolean;
}

/**
 * Statut à afficher. Le serveur ne stocke jamais « en retard » : il se déduit de l'échéance et du solde.
 * Avec un échéancier, la facture seule ne suffit pas (une tranche peut être à jour) : statut inchangé,
 * le calcul exact est celui du serveur (totaux et aperçu des relances).
 */
export function displayInvoiceStatus(invoice: InvoiceLike, today = format(new Date(), "yyyy-MM-dd")): string | null {
    const open = !["DRAFT", "PAID", "CANCELLED"].includes(invoice.status ?? "");
    const remaining = Number(invoice.total_amount) - Number(invoice.paid_amount || 0);
    const late = !!invoice.due_date && invoice.due_date.slice(0, 10) < today;
    return open && remaining > 0 && late && !invoice.has_payment_plan ? "OVERDUE" : invoice.status;
}
