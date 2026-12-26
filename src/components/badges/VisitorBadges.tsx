import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useTenant } from "@/contexts/TenantContext";
import CardPrintOverlay from "./CardPrintOverlay";
import CR80PrintSheet from "./CR80PrintSheet";
import {
  createVisitorBadge, endVisitorBadge, formatDay, listVisitorBadges, visitorToCard, type VisitorBadge,
} from "./peopleBadges";

const EMPTY = { visitor_name: "", visitor_company: "", visitor_host: "" };

/** Badges visiteurs du jour : création, impression, départ. Le serveur fixe la validité au jour même. */
export default function VisitorBadges() {
  const { t, i18n } = useTranslation();
  const { tenant } = useTenant();
  const queryClient = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  const [printing, setPrinting] = useState<VisitorBadge | null>(null);

  const { data: visitors = [], isLoading, isError } = useQuery({
    queryKey: ["visitor-badges", tenant?.id],
    queryFn: listVisitorBadges,
    enabled: !!tenant?.id,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["visitor-badges"] });
  const create = useMutation({
    mutationFn: createVisitorBadge,
    onSuccess: (badge) => { setForm(EMPTY); setPrinting(badge); refresh(); },
    onError: () => toast.error(t("badges.badgeCreateError")),
  });
  const leave = useMutation({
    mutationFn: endVisitorBadge,
    onSuccess: () => { toast.success(t("badges.statusUpdated")); refresh(); },
    onError: () => toast.error(t("badges.statusUpdateError")),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (form.visitor_name.trim()) create.mutate(form);
  };
  const statusLabel = (v: VisitorBadge) =>
    v.status === "ACTIVE" ? t("badges.statusActive") : v.status === "EXPIRED" ? t("badges.statusExpired") : t("badges.people.ended");
  const card = printing ? visitorToCard(printing, t("badges.people.visitor")) : null;

  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="grid items-end gap-3 sm:grid-cols-4">
        {(["visitor_name", "visitor_company", "visitor_host"] as const).map((field) => (
          <div key={field} className="space-y-1">
            <Label htmlFor={field}>{t(`badges.people.${field}`)}</Label>
            <Input id={field} maxLength={150} required={field === "visitor_name"} value={form[field]}
              onChange={(e) => setForm({ ...form, [field]: e.target.value })} />
          </div>
        ))}
        <Button type="submit" disabled={create.isPending || !form.visitor_name.trim()}>{t("badges.people.createVisitor")}</Button>
      </form>
      <p className="text-sm text-muted-foreground">{t("badges.people.visitorHint")}</p>

      {isLoading ? <p className="py-8 text-center">{t("common.loading")}</p>
        : isError ? <p className="py-8 text-center text-destructive" role="alert">{t("badges.loadError")}</p>
        : visitors.length === 0 ? <p className="py-8 text-center text-muted-foreground">{t("badges.people.noVisitor")}</p>
        : (
          <ul className="divide-y rounded-md border">
            {visitors.map((v) => (
              <li key={v.badge_id} className="flex flex-wrap items-center gap-3 p-3">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{v.visitor_name}</p>
                  <p className="text-sm text-muted-foreground">{[v.visitor_company, v.visitor_host].filter(Boolean).join(" · ")}</p>
                </div>
                <Badge variant={v.status === "ACTIVE" ? "default" : "secondary"}>{statusLabel(v)}</Badge>
                {v.status === "ACTIVE" && (
                  <>
                    <Button size="sm" variant="outline" onClick={() => setPrinting(v)}>{t("badges.people.print")}</Button>
                    <Button size="sm" variant="outline" disabled={leave.isPending}
                      onClick={() => leave.mutate(v.badge_id)}>{t("badges.people.departure")}</Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}

      {printing && card && (
        <CardPrintOverlay title={t("badges.people.visitorsTab")} onClose={() => setPrinting(null)}>
          <CR80PrintSheet cards={[card]} format="a4" orientation="landscape" duplex={false} tenantName={tenant?.name || ""}
            logoUrl={tenant?.logo_url} validUntil={formatDay(printing.expires_on, i18n.language)} />
        </CardPrintOverlay>
      )}
    </div>
  );
}
