import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Printer } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useTenant } from "@/contexts/TenantContext";
import CardPrintOverlay from "./CardPrintOverlay";
import CR80PrintSheet, { type PrintableCard } from "./CR80PrintSheet";
import {
  STAFF_CATEGORIES, endStaffBadge, formatDay, issueStaffBadges, listStaffBadges, staffToCard, type StaffCategory,
} from "./peopleBadges";

/** Badges du personnel : émission groupée, renouvellement, perte, révocation, impression CR80. */
export default function StaffBadges({ canWrite }: { canWrite: boolean }) {
  const { t, i18n } = useTranslation();
  const { tenant } = useTenant();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [category, setCategory] = useState<StaffCategory>("ADMIN");
  const [printing, setPrinting] = useState(false);

  const { data: staff = [], isLoading, isError } = useQuery({
    queryKey: ["staff-badges", tenant?.id],
    queryFn: listStaffBadges,
    enabled: !!tenant?.id,
  });
  const done = () => {
    setSelected([]);
    queryClient.invalidateQueries({ queryKey: ["staff-badges"] });
    toast.success(t("badges.statusUpdated"));
  };
  const failed = () => toast.error(t("badges.statusUpdateError"));
  const issue = useMutation({
    mutationFn: ({ ids, reissue }: { ids: string[]; reissue: boolean }) => issueStaffBadges(ids, category, reissue),
    onSuccess: done, onError: failed,
  });
  const end = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "LOST" | "REVOKED" }) => endStaffBadge(id, status),
    onSuccess: done, onError: failed,
  });

  if (isLoading) return <p className="py-8 text-center">{t("common.loading")}</p>;
  if (isError) return <p className="py-8 text-center text-destructive" role="alert">{t("badges.loadError")}</p>;
  if (staff.length === 0) return <p className="py-8 text-center text-muted-foreground">{t("badges.people.noStaff")}</p>;

  const chosen = staff.filter((s) => selected.includes(s.employee_id));
  const cards = chosen
    .map((s) => staffToCard(s, t(`badges.people.category.${s.category ?? "ADMIN"}`)))
    .filter((c): c is PrintableCard => c !== null);
  const validUntil = formatDay(chosen.find((s) => s.card_uid && !s.expired)?.expires_on ?? null, i18n.language);
  const busy = issue.isPending || end.isPending;
  const toggle = (id: string, on: boolean) => setSelected((p) => (on ? [...p, id] : p.filter((x) => x !== id)));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2">
          <Checkbox id="staff-all" checked={selected.length === staff.length}
            onCheckedChange={(v) => setSelected(v === true ? staff.map((s) => s.employee_id) : [])} />
          <label htmlFor="staff-all" className="text-sm">{t("badges.people.selectAll")}</label>
        </div>
        {canWrite && (
          <>
            <Select value={category} onValueChange={(v) => setCategory(v as StaffCategory)}>
              <SelectTrigger className="w-56" aria-label={t("badges.people.categoryLabel")}><SelectValue /></SelectTrigger>
              <SelectContent>
                {STAFF_CATEGORIES.map((c) => <SelectItem key={c} value={c}>{t(`badges.people.category.${c}`)}</SelectItem>)}
              </SelectContent>
            </Select>
            <Button disabled={busy || selected.length === 0} onClick={() => issue.mutate({ ids: selected, reissue: false })}>
              {t("badges.people.issue")}
            </Button>
          </>
        )}
        <Button variant="outline" disabled={cards.length === 0} onClick={() => setPrinting(true)}>
          <Printer className="h-4 w-4 mr-2" />{t("badges.people.print")} ({cards.length})
        </Button>
      </div>

      <ul className="divide-y rounded-md border">
        {staff.map((s) => {
          const name = `${s.first_name} ${s.last_name}`;
          return (
            <li key={s.employee_id} className="flex flex-wrap items-center gap-3 p-3">
              <Checkbox aria-label={name} checked={selected.includes(s.employee_id)}
                onCheckedChange={(v) => toggle(s.employee_id, v === true)} />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{name}</p>
                <p className="text-sm text-muted-foreground">{[s.employee_number, s.job_title].filter(Boolean).join(" · ")}</p>
              </div>
              <Badge variant={s.card_uid && !s.expired ? "default" : "secondary"}>
                {!s.card_uid ? t("badges.people.noBadge") : s.expired ? t("badges.statusExpired") : t("badges.statusActive")}
              </Badge>
              {canWrite && s.card_uid && (
                <>
                  <Button size="sm" variant="outline" disabled={busy}
                    onClick={() => end.mutate({ id: s.employee_id, status: "LOST" })}>{t("badges.people.lost")}</Button>
                  <Button size="sm" variant="outline" disabled={busy}
                    onClick={() => end.mutate({ id: s.employee_id, status: "REVOKED" })}>{t("badges.people.revoke")}</Button>
                </>
              )}
            </li>
          );
        })}
      </ul>

      {printing && (
        <CardPrintOverlay title={t("badges.people.staffTab")} onClose={() => setPrinting(false)}>
          <CR80PrintSheet cards={cards} format="a4" orientation="landscape" duplex tenantName={tenant?.name || ""}
            logoUrl={tenant?.logo_url} validUntil={validUntil} />
        </CardPrintOverlay>
      )}
    </div>
  );
}
