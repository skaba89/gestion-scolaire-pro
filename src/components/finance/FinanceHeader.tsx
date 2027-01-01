import { InvoiceReminders } from "@/components/invoices/InvoiceReminders";
import { AccountingExportDialog } from "@/features/finance/components/AccountingExportDialog";
import { FamilyAccountDialog } from "@/features/finance/components/FamilyAccountDialog";

export const FinanceHeader = () => {
    return (
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div>
                <h1 className="text-2xl font-display font-bold text-foreground">Finances</h1>
                <p className="text-muted-foreground">Gérez les frais, factures et paiements</p>
            </div>
            <div className="flex flex-wrap gap-2">
                <FamilyAccountDialog />
                <AccountingExportDialog />
                <InvoiceReminders />
            </div>
        </div>
    );
};
