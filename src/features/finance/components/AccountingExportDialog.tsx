import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, FileSpreadsheet, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/api/client";
import { Button } from "@/components/ui/button";
import {
    Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useTenant } from "@/contexts/TenantContext";
import { usePermissions } from "@/hooks/usePermissions";
import { apiErrorDetail } from "@/lib/api-error";

const URL_BASE = "/payments/accounting-export/";
const METHODS = ["CASH", "BANK_TRANSFER", "MOBILE_MONEY", "CARD", "CHECK"] as const;

interface Group { day: string; kind: "RECORDED" | "REVERSED"; method: string; count: number; amount: string }
interface ExportSettings { start_date: string; journal: string; credit_account: string; accounts: Record<string, string> }
interface ExportState {
    enabled: boolean;
    settings: ExportSettings | null;
    pending: Group[];
    excluded: { payment_id: string; reference: string | null; day: string; amount: string; currency: string; reason: string }[];
    excluded_count: number;
    mismatches: number;
}
interface Batch {
    id: string; number: string; day: string; status: "PREPARED" | "APPROVED" | "CANCELLED"; groups: Group[];
    created_by: string | null; decided_by: string | null; first_downloaded_at: string | null; can_approve: boolean;
}

/** Jour local au format ISO : `toISOString` donnerait la veille ou le lendemain selon le fuseau. */
const today = () => {
    const now = new Date();
    return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
};

/** Montants reçus en texte et additionnés en entiers exacts. */
const net = (groups: Group[]) =>
    groups.reduce((sum, g) => (g.kind === "RECORDED" ? sum + BigInt(g.amount) : sum - BigInt(g.amount)), 0n);

/** Export comptable : lots préparés par une personne, approuvés par une autre, puis téléchargés.
 *  N'apparaît que si la fonction est activée sur le serveur. */
export const AccountingExportDialog = () => {
    const { t } = useTranslation();
    const { tenant } = useTenant();
    // Mêmes comptes que `payments:write` côté serveur.
    const allowed = usePermissions().can("payments:create");
    const [day, setDay] = useState(today);

    const state = useQuery({
        queryKey: ["accounting-export", tenant?.id, day],
        queryFn: async () => (await apiClient.get<ExportState>(URL_BASE, { params: { day } })).data,
        enabled: !!tenant?.id && allowed && !!day,
        placeholderData: (previous) => previous,
        retry: false,
    });

    if (!allowed || !state.data?.enabled) return null;

    return (
        <Dialog>
            <DialogTrigger asChild>
                <Button variant="outline">
                    <FileSpreadsheet className="me-2 h-4 w-4" aria-hidden="true" />{t("finances.export.title")}
                </Button>
            </DialogTrigger>
            <DialogContent className="max-h-[85vh] max-w-3xl grid-cols-[minmax(0,1fr)] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle>{t("finances.export.title")}</DialogTitle>
                    <DialogDescription>{t("finances.export.help")}</DialogDescription>
                </DialogHeader>
                {state.data.settings && <Pending state={state.data} day={day} onDay={setDay} stale={state.isFetching || state.isError} />}
                {state.data.settings && <Batches />}
                <SettingsForm key={JSON.stringify(state.data.settings)} current={state.data.settings} />
            </DialogContent>
        </Dialog>
    );
};

const useRefresh = () => {
    const queryClient = useQueryClient();
    return () => queryClient.invalidateQueries({
        predicate: ({ queryKey }) => String(queryKey[0]).startsWith("accounting-export"),
    });
};

const Groups = ({ groups }: { groups: Group[] }) => {
    const { t, i18n } = useTranslation();
    return (
        <div className="overflow-x-auto">
            <table className="w-full text-xs sm:text-sm">
                <thead className="text-start text-muted-foreground">
                    <tr>
                        {["day", "movement", "method", "count", "amount"].map((column) => (
                            <th key={column} scope="col" className={`p-1 text-start font-medium sm:p-2 ${column === "count" ? "hidden sm:table-cell" : ""}`}>{t(`finances.export.${column}`)}</th>
                        ))}
                    </tr>
                </thead>
                <tbody className="divide-y">
                    {groups.map((g) => (
                        <tr key={`${g.day}-${g.kind}-${g.method}`}>
                            <td className="p-1 sm:p-2"><bdi>{g.day.split("-").reverse().join("/")}</bdi></td>
                            <td className="p-1 sm:p-2">{t(`finances.export.kinds.${g.kind}`)}</td>
                            <td className="p-1 sm:p-2">{t(`finances.export.methods.${g.method}`)}</td>
                            <td className="hidden p-1 sm:table-cell sm:p-2">{g.count}</td>
                            <td className="whitespace-nowrap p-1 sm:p-2">{BigInt(g.amount).toLocaleString(i18n.language)} GNF</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
};

const Pending = ({ state, day, onDay, stale }: { state: ExportState; day: string; onDay: (day: string) => void; stale: boolean }) => {
    const { t, i18n } = useTranslation();
    const refresh = useRefresh();
    const prepare = useMutation({
        mutationFn: async () => (await apiClient.post<Batch>(`${URL_BASE}batches/`, { day })).data,
        onSuccess: (batch) => toast.success(t("finances.export.prepared", { number: batch.number })),
        onError: (error) => toast.error(apiErrorDetail(error)),
        onSettled: refresh,
    });
    return (
        <section className="space-y-3" aria-labelledby="export-pending">
            <h3 id="export-pending" className="font-medium">{t("finances.export.pending")}</h3>
            <div className="flex flex-wrap items-end gap-3">
                <div className="space-y-1">
                    <Label htmlFor="export-day">{t("finances.export.until")}</Label>
                    <Input id="export-day" type="date" value={day} min={state.settings?.start_date} max={today()}
                        onChange={(event) => onDay(event.target.value)} />
                </div>
                <Button onClick={() => prepare.mutate()} disabled={stale || prepare.isPending || !day || !state.pending.length}>
                    {prepare.isPending && <Loader2 className="me-2 h-4 w-4 animate-spin" aria-hidden="true" />}
                    {t("finances.export.prepare")}
                </Button>
            </div>
            {state.pending.length ? (
                <>
                    <Groups groups={state.pending} />
                    <p className="text-sm font-medium">
                        {t("finances.export.net")} {net(state.pending).toLocaleString(i18n.language)} GNF
                    </p>
                </>
            ) : <p className="text-sm text-muted-foreground">{t("finances.export.nothing")}</p>}
            {state.mismatches > 0 && (
                <p role="alert" className="flex gap-2 text-sm text-destructive">
                    <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    {t("finances.export.mismatches", { total: state.mismatches })}
                </p>
            )}
            {state.excluded_count > 0 && (
                <div className="rounded-md border p-3 text-sm">
                    <p className="font-medium">{t("finances.export.excluded", { total: state.excluded_count })}</p>
                    <ul className="mt-1 space-y-1 text-muted-foreground">
                        {state.excluded.map((x) => (
                            <li key={x.payment_id}>
                                <bdi>{x.reference ?? x.payment_id}</bdi> · <bdi>{x.amount} {x.currency}</bdi> · {t(`finances.export.reasons.${x.reason}`)}
                            </li>
                        ))}
                    </ul>
                </div>
            )}
        </section>
    );
};

const Batches = () => {
    const { t, i18n } = useTranslation();
    const { tenant } = useTenant();
    const refresh = useRefresh();
    const [opened, setOpened] = useState<string | null>(null);
    const { data, isError, refetch } = useQuery({
        queryKey: ["accounting-export-batches", tenant?.id],
        queryFn: async () => (await apiClient.get<{ items: Batch[]; total: number }>(`${URL_BASE}batches/`)).data,
        enabled: !!tenant?.id,
        retry: false,
    });
    const decide = useMutation({
        mutationFn: async ({ id, decision }: { id: string; decision: "approve" | "cancel" }) =>
            (await apiClient.post<Batch>(`${URL_BASE}batches/${id}/${decision}/`)).data,
        onSuccess: (batch) => toast.success(`${batch.number} : ${t(`finances.export.statuses.${batch.status}`)}`),
        onError: (error) => toast.error(apiErrorDetail(error)),
        onSettled: refresh,
    });
    const download = useMutation({
        mutationFn: async (batch: Batch) => {
            const { data: file } = await apiClient.get<Blob>(`${URL_BASE}batches/${batch.id}/file/`, { responseType: "blob" });
            const url = URL.createObjectURL(file);
            const link = document.createElement("a");
            link.href = url;
            link.download = `${batch.number}.csv`;
            link.click();
            URL.revokeObjectURL(url);
        },
        onError: () => toast.error(t("finances.export.downloadError")),
        onSettled: refresh,
    });
    const busy = decide.isPending || download.isPending;

    return (
        <section className="space-y-2" aria-labelledby="export-batches">
            <h3 id="export-batches" className="font-medium">{t("finances.export.batches")}</h3>
            {isError && (
                <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">
                    <span>{t("finances.export.loadError")}</span>
                    <Button size="sm" variant="outline" onClick={() => void refetch()}>{t("finances.toVerify.retry")}</Button>
                </div>
            )}
            {data && !data.items.length && <p className="text-sm text-muted-foreground">{t("finances.export.noBatch")}</p>}
            <ul className="divide-y">
                {data?.items.map((batch) => (
                    <li key={batch.id} className="space-y-2 py-3 text-sm">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <div>
                                <p className="font-medium">
                                    <bdi>{batch.number}</bdi> · {t(`finances.export.statuses.${batch.status}`)} · {net(batch.groups).toLocaleString(i18n.language)} GNF
                                </p>
                                <p className="text-muted-foreground">
                                    {batch.created_by && t("finances.export.by", { name: batch.created_by })}
                                    {batch.first_downloaded_at && ` · ${t("finances.export.downloaded")}`}
                                </p>
                            </div>
                            <div className="flex flex-wrap gap-2">
                                <Button size="sm" variant="ghost" aria-expanded={opened === batch.id}
                                    onClick={() => setOpened(opened === batch.id ? null : batch.id)}>{t("finances.export.details")}</Button>
                                {batch.status === "PREPARED" && (
                                    <>
                                        <Button size="sm" disabled={busy || !batch.can_approve}
                                            onClick={() => decide.mutate({ id: batch.id, decision: "approve" })}>{t("finances.export.approve")}</Button>
                                        <Button size="sm" variant="outline" disabled={busy}
                                            onClick={() => decide.mutate({ id: batch.id, decision: "cancel" })}>{t("finances.export.cancel")}</Button>
                                    </>
                                )}
                                {batch.status === "APPROVED" && (
                                    <Button size="sm" disabled={busy} onClick={() => download.mutate(batch)}>{t("finances.export.download")}</Button>
                                )}
                            </div>
                        </div>
                        {batch.status === "PREPARED" && !batch.can_approve && (
                            <p className="text-muted-foreground">{t("finances.export.needsOther")}</p>
                        )}
                        {opened === batch.id && <Groups groups={batch.groups} />}
                    </li>
                ))}
            </ul>
        </section>
    );
};

const SettingsForm = ({ current }: { current: ExportSettings | null }) => {
    const { t } = useTranslation();
    const refresh = useRefresh();
    const [form, setForm] = useState<ExportSettings>(current ?? { start_date: today(), journal: "", credit_account: "", accounts: {} });
    const save = useMutation({
        mutationFn: async () => {
            const accounts = Object.fromEntries(Object.entries(form.accounts).filter(([, value]) => value.trim()));
            await apiClient.put(`${URL_BASE}settings/`, { ...form, accounts });
        },
        onSuccess: () => { toast.success(t("finances.export.saved")); return refresh(); },
        onError: (error) => toast.error(apiErrorDetail(error)),
    });
    const account = { pattern: "[0-9A-Za-z]{2,12}", maxLength: 12 };
    return (
        <details open={!current} className="rounded-md border p-3">
            <summary className="cursor-pointer font-medium">{t("finances.export.settings")}</summary>
            <form className="mt-3 space-y-3" onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
                <p className="text-sm text-muted-foreground">{t("finances.export.settingsHelp")}</p>
                <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1">
                        <Label htmlFor="export-start">{t("finances.export.start")}</Label>
                        <Input id="export-start" type="date" required value={form.start_date}
                            onChange={(event) => setForm({ ...form, start_date: event.target.value })} />
                    </div>
                    <div className="space-y-1">
                        <Label htmlFor="export-journal">{t("finances.export.journal")}</Label>
                        <Input id="export-journal" required pattern="[0-9A-Za-z]{1,8}" maxLength={8} value={form.journal}
                            onChange={(event) => setForm({ ...form, journal: event.target.value })} />
                    </div>
                    <div className="space-y-1">
                        <Label htmlFor="export-credit">{t("finances.export.credit")}</Label>
                        <Input id="export-credit" required {...account} value={form.credit_account}
                            onChange={(event) => setForm({ ...form, credit_account: event.target.value })} />
                    </div>
                    {METHODS.map((method) => (
                        <div key={method} className="space-y-1">
                            <Label htmlFor={`export-${method}`}>{t(`finances.export.methods.${method}`)}</Label>
                            <Input id={`export-${method}`} {...account} value={form.accounts[method] ?? ""}
                                onChange={(event) => setForm({ ...form, accounts: { ...form.accounts, [method]: event.target.value } })} />
                        </div>
                    ))}
                </div>
                <Button type="submit" variant="outline" disabled={save.isPending}>{t("finances.export.save")}</Button>
            </form>
        </details>
    );
};
