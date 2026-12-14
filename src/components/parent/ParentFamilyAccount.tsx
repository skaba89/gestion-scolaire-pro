import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { apiClient } from "@/api/client";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { FamilyAccount } from "@/features/finance/utils/familyAllocation";

const money = (amount: number, currency: string) => `${amount.toLocaleString("fr-FR")} ${currency}`;

/** Reste dû par enfant et pour toute la famille. Invisible si la lecture échoue : la liste des factures reste affichée. */
export const ParentFamilyAccount = ({ userId }: { userId?: string }) => {
    const { t } = useTranslation();
    const { data } = useQuery({
        queryKey: ["parent-family-account", userId],
        queryFn: async () => (await apiClient.get<FamilyAccount>("/parents/family-account/")).data,
        enabled: !!userId,
    });
    if (!data || data.children.length < 2 || data.totals.length === 0) return null;

    return (
        <Card>
            <CardHeader className="pb-2"><CardTitle className="text-base">{t("parentPortal.familyAccount.title")}</CardTitle></CardHeader>
            <CardContent className="space-y-2 text-sm">
                {data.children.map((child) => (
                    <div key={child.student_id} className="flex justify-between gap-4">
                        <span>{child.name}</span>
                        <span className="text-right">
                            {data.totals
                                .map(({ currency }) => ({
                                    currency,
                                    due: child.invoices.filter((i) => i.currency === currency).reduce((sum, i) => sum + i.remaining, 0),
                                }))
                                .filter(({ due }) => due > 0)
                                .map(({ currency, due }) => money(due, currency)).join(" + ") || t("parentPortal.familyAccount.upToDate")}
                        </span>
                    </div>
                ))}
                {data.totals.map(({ currency, remaining, overdue }) => (
                    <div key={currency} className="flex justify-between gap-4 border-t pt-2 font-semibold">
                        <span>{t("parentPortal.familyAccount.total")}</span>
                        <span className="text-right">
                            {money(remaining, currency)}
                            {overdue > 0 && (
                                <span className="block text-destructive">
                                    {t("parentPortal.familyAccount.overdue", { amount: money(overdue, currency) })}
                                </span>
                            )}
                        </span>
                    </div>
                ))}
            </CardContent>
        </Card>
    );
};
