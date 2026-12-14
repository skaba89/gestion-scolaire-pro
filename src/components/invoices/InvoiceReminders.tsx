import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bell, Loader2, Send } from "lucide-react";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

interface ReminderPreview {
  families: number;
  already_sent: number;
  invoices: number;
  amounts: { currency: string; amount: number }[];
  students_without_parent: number;
  opted_out: number;
  items: {
    parent_id: string;
    parent_name: string;
    students: string[];
    invoices: number;
    amount_label: string;
    oldest_due_date: string | null;
  }[];
}

const formatAmounts = (amounts: ReminderPreview["amounts"]) =>
  amounts.map(({ currency, amount }) => `${amount.toLocaleString("fr-FR")} ${currency}`).join(" + ") || "0";

/** Date seule (AAAA-MM-JJ) : découpée, jamais convertie, pour ne pas décaler d'un jour selon le fuseau. */
const formatDay = (value: string | null) => value?.split("-").reverse().join("/") ?? "—";

const errorDetail = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : "L'envoi des relances a échoué. Réessayez dans un instant.";
};

/** Relance de toutes les familles en retard : aperçu calculé par le serveur, puis envoi confirmé. */
export const InvoiceReminders = () => {
  const { tenant } = useTenant();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);

  const preview = useQuery({
    queryKey: ["payment-reminders-preview", tenant?.id],
    queryFn: async () => (await apiClient.get<ReminderPreview>("/payments/reminders/preview/")).data,
    enabled: !!tenant?.id && open,
    // Les soldes changent à chaque encaissement : toujours relire avant d'envoyer.
    staleTime: 0,
    gcTime: 0,
  });

  const send = useMutation({
    // Des milliers de familles : plus long que le délai général. Couper ici laisserait croire à un échec.
    mutationFn: async () =>
      (await apiClient.post("/payments/send-reminders/", {}, { timeout: 120_000 })).data as { sent: number },
    onSuccess: ({ sent }) => {
      toast.success(`${sent} famille(s) relancée(s)`);
      setOpen(false);
    },
    onError: (error) => toast.error(errorDetail(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["payment-reminders-preview"] }),
  });

  const data = preview.data;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Bell className="w-4 h-4 mr-2" />
          Relancer les familles en retard
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-3xl max-h-[80vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-warning" />
            Relancer les familles en retard
          </DialogTitle>
          <DialogDescription>
            Chaque parent reçoit un seul message, avec le total dû pour tous ses enfants.
          </DialogDescription>
        </DialogHeader>

        {preview.isLoading ? (
          <p role="status" className="py-8 text-center text-muted-foreground">
            <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2" />
            Calcul des sommes en retard…
          </p>
        ) : preview.isError || !data ? (
          <div role="alert" className="py-6 space-y-3 text-center">
            <p>L'aperçu n'a pas pu être chargé. Aucune relance n'a été envoyée.</p>
            <Button variant="outline" onClick={() => void preview.refetch()}>Réessayer</Button>
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-lg font-semibold">
              {data.families} famille(s) à relancer
            </p>
            <ul className="text-sm text-muted-foreground space-y-1">
              <li>{data.invoices} facture(s) en retard, pour {formatAmounts(data.amounts)} au total</li>
              {data.already_sent > 0 && <li>{data.already_sent} famille(s) déjà relancée(s) aujourd'hui</li>}
              {data.opted_out > 0 && (
                <li>{data.opted_out} parent(s) ne souhaitent pas de message : notification dans l'application seulement</li>
              )}
              {data.students_without_parent > 0 && (
                <li className="text-destructive">
                  {data.students_without_parent} élève(s) sans parent lié : personne ne sera prévenu
                </li>
              )}
            </ul>
            {data.items.length > 0 && (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Parent</TableHead>
                    <TableHead>Enfant(s)</TableHead>
                    <TableHead>Montant dû</TableHead>
                    <TableHead>Plus ancienne échéance</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.items.map((family) => (
                    <TableRow key={family.parent_id}>
                      <TableCell>{family.parent_name}</TableCell>
                      <TableCell>{family.students.join(", ")}</TableCell>
                      <TableCell className="font-semibold whitespace-nowrap">{family.amount_label}</TableCell>
                      <TableCell>{formatDay(family.oldest_due_date)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
            {data.families > data.items.length && (
              <p className="text-sm text-muted-foreground">
                Les {data.items.length} premières familles sont affichées. Toutes seront relancées.
              </p>
            )}
            <DialogFooter>
              <Button variant="outline" onClick={() => setOpen(false)}>Annuler</Button>
              <Button onClick={() => send.mutate()} disabled={data.families === 0 || send.isPending || preview.isFetching}>
                {send.isPending ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Send className="w-4 h-4 mr-2" />}
                Envoyer {data.families} relance(s)
              </Button>
            </DialogFooter>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
};
