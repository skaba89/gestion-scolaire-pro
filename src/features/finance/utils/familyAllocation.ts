export interface FamilyInvoice {
    id: string;
    invoice_number: string;
    currency: string;
    remaining: number;
    overdue: number;
    due_date: string | null;
}

export interface FamilyAccount {
    parent_id: string;
    children: { student_id: string; name: string; registration_number: string | null; invoices: FamilyInvoice[] }[];
    totals: { currency: string; remaining: number; overdue: number }[];
}

/** Calcul en centimes entiers : additionner des décimaux ferait refuser une répartition pourtant juste. */
export const toCents = (value: number) => Math.round((Number.isFinite(value) ? value : 0) * 100);

/** Répartit la somme reçue de l'échéance la plus ancienne à la plus récente, sans dépasser aucun solde. */
export function allocateOldestFirst(amount: number, invoices: FamilyInvoice[]): Record<string, number> {
    let left = Math.max(toCents(amount), 0);
    const result: Record<string, number> = {};
    const oldestFirst = [...invoices].sort((a, b) => (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999"));
    for (const invoice of oldestFirst) {
        const part = Math.min(left, toCents(invoice.remaining));
        result[invoice.id] = part / 100;
        left -= part;
    }
    return result;
}

export const allocatedTotal = (allocation: Record<string, number>) =>
    Object.values(allocation).reduce((sum, value) => sum + toCents(value), 0) / 100;
