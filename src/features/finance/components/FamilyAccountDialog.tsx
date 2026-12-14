import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Search, Users } from "lucide-react";
import { toast } from "sonner";
import { apiClient, IDEMPOTENCY_HEADER, newIdempotencyKey } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
    Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { allocatedTotal, allocateOldestFirst, toCents, type FamilyAccount } from "../utils/familyAllocation";

interface FamilyMatch { parent_id: string; name: string; children: string[] }
interface FamilyReceipt { receipt_number: string; amount: number; currency: string; lines: { invoice_number: string; amount: number }[] }

const money = (amount: number, currency: string) => `${amount.toLocaleString("fr-FR")} ${currency}`;
const day = (value: string | null) => value?.split("-").reverse().join("/") ?? "—";
const errorDetail = (error: unknown, fallback: string) => {
    const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
    return typeof detail === "string" ? detail : fallback;
};

/** Recherche d'une famille, puis un seul encaissement pour tous ses enfants. */
export const FamilyAccountDialog = () => {
    const { tenant } = useTenant();
    const [open, setOpen] = useState(false);
    const [term, setTerm] = useState("");
    const [submitted, setSubmitted] = useState("");
    const [parent, setParent] = useState<FamilyMatch | null>(null);

    const search = useQuery({
        queryKey: ["family-search", tenant?.id, submitted],
        queryFn: async () =>
            (await apiClient.get<{ items: FamilyMatch[] }>("/payments/families/", { params: { q: submitted } })).data.items,
        enabled: open && submitted.length >= 2,
    });

    const close = (next: boolean) => {
        setOpen(next);
        if (!next) { setParent(null); setTerm(""); setSubmitted(""); }
    };

    return (
        <Dialog open={open} onOpenChange={close}>
            <DialogTrigger asChild>
                <Button variant="outline"><Users className="w-4 h-4 mr-2" />Compte famille</Button>
            </DialogTrigger>
            <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto">
                <DialogHeader>
                    <DialogTitle>{parent ? `Compte de ${parent.name}` : "Compte famille"}</DialogTitle>
                    <DialogDescription>Un seul encaissement pour tous les enfants d'une famille.</DialogDescription>
                </DialogHeader>
                {parent ? (
                    <FamilyCollection parent={parent} onBack={() => setParent(null)} />
                ) : (
                    <div className="space-y-4">
                        <form className="flex gap-2" onSubmit={(event) => { event.preventDefault(); setSubmitted(term.trim()); }}>
                            <Input aria-label="Nom du parent, de l'enfant ou matricule" value={term}
                                placeholder="Nom du parent, de l'enfant ou matricule"
                                onChange={(event) => setTerm(event.target.value)} />
                            <Button type="submit" disabled={term.trim().length < 2}>
                                <Search className="w-4 h-4 mr-2" />Rechercher
                            </Button>
                        </form>
                        {search.isFetching && <p role="status">Recherche…</p>}
                        {search.isError && <p role="alert">La recherche a échoué. Réessayez.</p>}
                        {!search.isFetching && search.data?.length === 0 && <p>Aucune famille trouvée.</p>}
                        <ul className="space-y-2">
                            {!search.isError && search.data?.map((family) => (
                                <li key={family.parent_id}>
                                    <Button variant="outline" className="w-full h-auto justify-start text-left whitespace-normal"
                                        onClick={() => setParent(family)}>
                                        <span>
                                            <span className="block font-semibold">{family.name}</span>
                                            <span className="block text-xs text-muted-foreground">{family.children.join(", ")}</span>
                                        </span>
                                    </Button>
                                </li>
                            ))}
                        </ul>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
};

const FamilyCollection = ({ parent, onBack }: { parent: FamilyMatch; onBack: () => void }) => {
    const { tenant } = useTenant();
    const queryClient = useQueryClient();
    const [received, setReceived] = useState("");
    const [edits, setEdits] = useState<Record<string, number> | null>(null);
    const [method, setMethod] = useState("CASH");
    const [reference, setReference] = useState("");
    const [receipt, setReceipt] = useState<FamilyReceipt | null>(null);
    // Envoi sans réponse certaine : il a peut-être été encaissé. La saisie est figée et seul le MÊME envoi
    // (même contenu, même clé) peut être répété ; recalculer sur les nouveaux soldes encaisserait deux fois.
    const [uncertain, setUncertain] = useState<{ body: object; key: string } | null>(null);

    const account = useQuery({
        queryKey: ["family-account", tenant?.id, parent.parent_id],
        queryFn: async () => (await apiClient.get<FamilyAccount>(`/payments/families/${parent.parent_id}/`)).data,
        staleTime: 0,
        gcTime: 0,
    });

    const currency = account.data?.totals[0]?.currency ?? "GNF";
    const invoices = useMemo(
        () => (account.data?.children ?? []).flatMap((child) =>
            child.invoices.filter((invoice) => invoice.currency === currency).map((invoice) => ({ ...invoice, child: child.name }))),
        [account.data, currency],
    );
    const amount = Number(received.replace(/\s/g, "").replace(",", "."));
    const allocation = edits ?? allocateOldestFirst(amount, invoices);
    const balanced = toCents(amount) > 0 && toCents(allocatedTotal(allocation)) === toCents(amount)
        && invoices.every((invoice) => toCents(allocation[invoice.id] ?? 0) >= 0
            && toCents(allocation[invoice.id] ?? 0) <= toCents(invoice.remaining));

    const collect = useMutation({
        mutationFn: async (attempt: { body: object; key: string }) =>
            (await apiClient.post<FamilyReceipt>(`/payments/families/${parent.parent_id}/register/`, attempt.body,
                { headers: { [IDEMPOTENCY_HEADER]: attempt.key } })).data,
        onSuccess: (data) => {
            setReceipt(data);
            setUncertain(null);
            for (const queryKey of [["invoices"], ["payments"], ["finance-overview", tenant?.id]]) {
                void queryClient.invalidateQueries({ queryKey });
            }
        },
        onError: (error, attempt) => {
            const status = (error as { response?: { status?: number } })?.response?.status;
            if (status && status < 500) {
                // Refus certain : rien n'a été encaissé, on repart des soldes à jour.
                setUncertain(null);
                toast.error(errorDetail(error, "L'encaissement a été refusé."));
                void account.refetch();
            } else {
                setUncertain(attempt);
            }
        },
    });
    const submit = () => collect.mutate(uncertain ?? {
        key: newIdempotencyKey(),
        body: {
            amount, method, reference: reference.trim() || undefined,
            allocations: invoices.filter((invoice) => toCents(allocation[invoice.id] ?? 0) > 0)
                .map((invoice) => ({ invoice_id: invoice.id, amount: allocation[invoice.id] })),
        },
    });

    if (uncertain) {
        return (
            <div role="alert" className="space-y-3">
                <p className="font-semibold">Réponse du serveur non reçue.</p>
                <p>L'encaissement de {money(amount, currency)} a peut-être été enregistré. Vérifiez avec le bouton
                    ci-dessous avant de fermer cette fenêtre : il ne sera pas compté deux fois.</p>
                <Button onClick={submit} disabled={collect.isPending}>
                    {collect.isPending && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}Vérifier l'encaissement
                </Button>
            </div>
        );
    }
    if (account.isLoading) return <p role="status"><Loader2 className="inline w-4 h-4 mr-2 animate-spin" />Chargement du compte…</p>;
    if (account.isError || !account.data) {
        return (
            <div role="alert" className="space-y-3">
                <p>Le compte n'a pas pu être chargé.</p>
                <Button variant="outline" onClick={() => void account.refetch()}>Réessayer</Button>
            </div>
        );
    }
    if (receipt) {
        return (
            <div role="status" className="space-y-3">
                <p className="text-lg font-semibold">{money(receipt.amount, receipt.currency)} encaissés</p>
                <p>Reçu n° <strong>{receipt.receipt_number}</strong></p>
                <ul className="text-sm">
                    {receipt.lines.map((line) => (
                        <li key={line.invoice_number}>{line.invoice_number} : {money(line.amount, receipt.currency)}</li>
                    ))}
                </ul>
                <Button variant="outline" onClick={onBack}>Autre famille</Button>
            </div>
        );
    }

    const total = account.data.totals[0];
    if (!total) {
        return <div className="space-y-3"><p>Cette famille est à jour.</p><Button variant="outline" onClick={onBack}>Retour</Button></div>;
    }

    return (
        <div className="space-y-4">
            <p>
                Total dû : <strong>{money(total.remaining, currency)}</strong>
                {total.overdue > 0 && <span className="text-destructive"> dont {money(total.overdue, currency)} en retard</span>}
            </p>
            {account.data.totals.length > 1 && (
                <p className="text-sm text-muted-foreground">Seules les factures en {currency} sont affichées. Encaissez les autres séparément.</p>
            )}
            <div className="grid sm:grid-cols-3 gap-3">
                <div>
                    <Label htmlFor="family-amount">Somme reçue ({currency})</Label>
                    <Input id="family-amount" inputMode="decimal" value={received}
                        onChange={(event) => { setReceived(event.target.value); setEdits(null); }} />
                </div>
                <div>
                    <Label htmlFor="family-method">Moyen de paiement</Label>
                    <Select value={method} onValueChange={setMethod}>
                        <SelectTrigger id="family-method"><SelectValue /></SelectTrigger>
                        <SelectContent>
                            <SelectItem value="CASH">Espèces</SelectItem>
                            <SelectItem value="BANK_TRANSFER">Virement</SelectItem>
                            <SelectItem value="MOBILE_MONEY">Mobile Money (reçu)</SelectItem>
                            <SelectItem value="CHECK">Chèque</SelectItem>
                        </SelectContent>
                    </Select>
                </div>
                <div>
                    <Label htmlFor="family-reference">Référence (facultatif)</Label>
                    <Input id="family-reference" maxLength={80} value={reference} onChange={(event) => setReference(event.target.value)} />
                </div>
            </div>
            <Table>
                <TableHeader>
                    <TableRow>
                        <TableHead>Enfant</TableHead><TableHead>Facture</TableHead><TableHead>Échéance</TableHead>
                        <TableHead>Reste dû</TableHead><TableHead>À encaisser</TableHead>
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {invoices.map((invoice) => (
                        <TableRow key={invoice.id}>
                            <TableCell>{invoice.child}</TableCell>
                            <TableCell>{invoice.invoice_number}</TableCell>
                            <TableCell className={invoice.overdue > 0 ? "text-destructive" : ""}>{day(invoice.due_date)}</TableCell>
                            <TableCell className="whitespace-nowrap">{money(invoice.remaining, currency)}</TableCell>
                            <TableCell>
                                <Input type="number" min={0} max={invoice.remaining} step="0.01" className="w-32"
                                    aria-label={`À encaisser pour ${invoice.invoice_number}`}
                                    value={allocation[invoice.id] ?? 0}
                                    onChange={(event) => setEdits({ ...allocation, [invoice.id]: Number(event.target.value) })} />
                            </TableCell>
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
            {toCents(amount) > 0 && !balanced && (
                <p role="alert" className="text-sm text-destructive">
                    Somme reçue : {money(amount, currency)}. Réparti : {money(allocatedTotal(allocation), currency)}.
                    Les deux montants doivent être égaux, sans dépasser le reste dû.
                </p>
            )}
            <DialogFooter>
                <Button variant="outline" onClick={onBack} disabled={collect.isPending}>Retour</Button>
                <Button onClick={submit} disabled={!balanced || collect.isPending || account.isFetching}>
                    {collect.isPending && <Loader2 className="w-4 h-4 mr-2 animate-spin" />}
                    Encaisser {toCents(amount) > 0 ? money(amount, currency) : ""}
                </Button>
            </DialogFooter>
        </div>
    );
};
