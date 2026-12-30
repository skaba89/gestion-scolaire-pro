import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useTenant } from "@/contexts/TenantContext";
import { usePermissions } from "@/hooks/usePermissions";
import { initiationState } from "../utils/onlinePaymentError";

interface InitiationToVerify {
    id: string;
    invoice_number: string | null;
    student_name: string;
    provider: string;
    reference: string;
    amount: number;
    currency: string;
    created_at: string;
    collected: boolean;
}

const PROVIDERS: Record<string, string> = {
    cinetpay: "CinetPay", paytech: "PayTech", wave: "Wave", orange_money: "Orange Money",
};
const MIN_REASON = 5;

/** Paiements en ligne sans confirmation : leur facture reste bloquée en ligne
 *  jusqu'à une décision motivée de l'établissement (#676). */
export const PaymentsToVerify = () => {
    const { t, i18n } = useTranslation();
    const { tenant } = useTenant();
    // Mêmes comptes que `payments:write` côté serveur : la direction consulte
    // les finances sans pouvoir débloquer, la demande serait refusée (403).
    const canDecide = usePermissions().can("payments:create");
    const queryClient = useQueryClient();
    const [selected, setSelected] = useState<InitiationToVerify | null>(null);
    const [reason, setReason] = useState("");
    const queryKey = ["payment-initiations", tenant?.id];

    const { data, error, refetch } = useQuery({
        queryKey,
        queryFn: async () => {
            const response = await apiClient.get("/payments/initiations/");
            if (!Array.isArray(response.data?.items)) throw new Error("invalid response");
            return response.data as { total: number; items: InitiationToVerify[] };
        },
        enabled: !!tenant?.id && canDecide,
        retry: false,
    });

    const close = () => { setSelected(null); setReason(""); };
    const release = useMutation({
        mutationFn: async (id: string) =>
            (await apiClient.post(`/payments/initiations/${id}/release/`, { reason: reason.trim() })).data,
        onSuccess: (result: { released: boolean; status: string }) => {
            if (result.status === "CONFIRMED") toast.success(t("finance.paymentConfirmed"));
            else if (result.released) toast.success(t("finances.toVerify.released"));
            else toast.info(t("finances.toVerify.alreadyClosed"));
            close();
            // Un paiement retrouvé change aussi factures et totaux.
            void queryClient.invalidateQueries();
        },
        onError: (err: { response?: { data?: { detail?: unknown } } }) => {
            if (initiationState(err) === "COLLECTED") {
                toast.error(t("finances.toVerify.collected"));
                void queryClient.invalidateQueries({ queryKey });
                return;
            }
            const detail = err.response?.data?.detail;
            toast.error(typeof detail === "string" ? detail : t("finances.toVerify.releaseError"));
        },
    });

    if (!canDecide) return null;
    if (error) {
        // Droit retiré entre-temps côté serveur : rien à montrer.
        if ((error as { response?: { status?: number } }).response?.status === 403) return null;
        return (
            <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border p-3 text-sm">
                <span>{t("finances.toVerify.loadError")}</span>
                <Button size="sm" variant="outline" onClick={() => void refetch()}>{t("finances.toVerify.retry")}</Button>
            </div>
        );
    }
    if (!data?.items.length) return null;

    return (
        <Card className="border-amber-500">
            <CardHeader>
                <CardTitle className="flex items-center gap-2 text-lg">
                    <AlertTriangle className="h-5 w-5 text-amber-600" aria-hidden="true" />
                    {t("finances.toVerify.title")} ({data.total})
                </CardTitle>
                <p className="text-sm text-muted-foreground">{t("finances.toVerify.help")}</p>
            </CardHeader>
            <CardContent>
                <ul className="divide-y">
                    {data.items.map((item) => (
                        <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                            <div className="min-w-0 text-sm">
                                <p className="font-medium">{item.student_name} · {item.invoice_number}</p>
                                <p className="break-words text-muted-foreground">
                                    {item.amount.toLocaleString(i18n.language)} {item.currency}
                                    {" · "}{PROVIDERS[item.provider] ?? item.provider}
                                    {" · "}<bdi>{item.reference}</bdi>
                                    {" · "}{new Date(item.created_at).toLocaleString(i18n.language)}
                                </p>
                                {item.collected && (
                                    <p className="font-medium text-destructive">{t("finances.toVerify.collected")}</p>
                                )}
                            </div>
                            <Button size="sm" variant="outline" onClick={() => setSelected(item)}>
                                {t("finances.toVerify.release")}
                            </Button>
                        </li>
                    ))}
                </ul>
            </CardContent>

            <Dialog open={!!selected} onOpenChange={(open) => { if (!open && !release.isPending) close(); }}>
                <DialogContent>
                    <DialogHeader>
                        <DialogTitle>{t("finances.toVerify.confirmTitle")}</DialogTitle>
                        <DialogDescription>{t("finances.toVerify.confirmText")}</DialogDescription>
                    </DialogHeader>
                    <p className="text-sm font-medium">
                        {selected?.invoice_number} · <bdi>{selected?.reference}</bdi>
                    </p>
                    <div className="space-y-2">
                        <Label htmlFor="release-reason">{t("finances.toVerify.reason")}</Label>
                        <Textarea id="release-reason" value={reason} maxLength={500}
                            placeholder={t("finances.toVerify.reasonPlaceholder")}
                            onChange={(event) => setReason(event.target.value)} />
                    </div>
                    <DialogFooter>
                        <Button variant="outline" disabled={release.isPending} onClick={close}>
                            {t("finances.toVerify.cancel")}
                        </Button>
                        <Button variant="destructive"
                            disabled={release.isPending || reason.trim().length < MIN_REASON}
                            onClick={() => selected && release.mutate(selected.id)}>
                            {t("finances.toVerify.confirm")}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </Card>
    );
};
