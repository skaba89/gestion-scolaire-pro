import { useTranslation } from "react-i18next";
import { useCurrency } from "@/hooks/useCurrency";
import { intlLocale } from "@/lib/locale";
import { cn } from "@/lib/utils";

interface MonthlyCollectionsProps {
  months: { month: string; amount: number }[];
  collected: number;
  invoiced: number;
}

/** Encaissements par mois : montant écrit au-dessus de chaque barre, mois en cours plus clair. */
export function MonthlyCollections({ months, collected, invoiced }: MonthlyCollectionsProps) {
  const { t } = useTranslation();
  const { formatCurrencyCompact } = useCurrency();
  const highest = Math.max(...months.map((m) => m.amount), 1);
  const share = invoiced > 0 ? Math.min((collected / invoiced) * 100, 100) : 0;
  const monthName = (month: string) =>
    new Intl.DateTimeFormat(intlLocale(), { month: "short", timeZone: "UTC" }).format(new Date(`${month}-01T00:00:00Z`));

  return (
    <div>
      <ul className="flex h-56 items-end gap-3 border-b border-input sm:gap-6">
        {months.map((m, index) => (
          <li key={m.month} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end">
            <span className="sr-only">{monthName(m.month)} </span>
            <span className="mb-2 text-center text-xs font-semibold tabular-nums sm:text-sm">{formatCurrencyCompact(m.amount)}</span>
            <span
              aria-hidden="true"
              className={cn("w-full max-w-24 rounded-t", index === months.length - 1 ? "bg-accent/45" : "bg-accent")}
              style={{ height: `${(m.amount / highest) * 75}%` }}
            />
          </li>
        ))}
      </ul>
      <div aria-hidden="true" className="mt-2 flex gap-3 text-center text-sm text-muted-foreground sm:gap-6">
        {months.map((m) => <span key={m.month} className="min-w-0 flex-1">{monthName(m.month)}</span>)}
      </div>
      <div className="mt-4 flex flex-wrap justify-between gap-x-4 text-sm">
        <span className="font-semibold">{t("home.admin.collectedAmount", { amount: formatCurrencyCompact(collected) })}</span>
        <span className="text-muted-foreground">{t("home.admin.invoicedAmount", { amount: formatCurrencyCompact(invoiced) })}</span>
      </div>
      <div aria-hidden="true" className="mt-2 h-3 overflow-hidden rounded-full bg-border">
        <div className="h-full rounded-full bg-accent" style={{ width: `${share}%` }} />
      </div>
    </div>
  );
}
