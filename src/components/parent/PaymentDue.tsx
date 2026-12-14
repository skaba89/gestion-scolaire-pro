import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { intlLocale } from "@/lib/locale";

interface PaymentDueProps {
  invoices: { due_date?: string | null }[];
  total: string;
  href: string;
}

/** Total restant dû pour tous les enfants, avec l'échéance la plus proche (ou la plus ancienne en retard). */
export const PaymentDue = ({ invoices, total, href }: PaymentDueProps) => {
  const { t } = useTranslation();
  const due = invoices.flatMap((i) => (i.due_date ? [i.due_date.slice(0, 10)] : [])).sort()[0];
  const date = due && new Intl.DateTimeFormat(intlLocale(), { day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(`${due}T00:00:00Z`));
  const late = !!due && due < new Date().toISOString().slice(0, 10);

  return (
    <section aria-label={t("home.parent.toPay")} className="flex flex-wrap items-center justify-between gap-4 rounded-xl bg-warning/15 p-5">
      <div>
        <p className="text-sm">
          {!date ? t("home.parent.toPay") : t(late ? "home.parent.lateSince" : "home.parent.toPayBefore", { date })}
        </p>
        <p className="font-display text-2xl font-bold">{total}</p>
        <p className="text-sm text-foreground/75">{t("home.parent.invoices", { count: invoices.length })}</p>
      </div>
      <Button asChild size="lg"><Link to={href}>{t("home.parent.pay")}</Link></Button>
    </section>
  );
};
