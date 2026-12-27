import { useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertTriangle, CreditCard } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/api/client";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogClose, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PLAN_SLUGS, TRIAL_DAYS, planLabel } from "@/lib/pricing";

const NS = "superAdminTenants.subscription";
const STATUSES = ["trialing", "active", "past_due", "expired", "canceled"] as const;

export interface SubscriptionTenant {
  id: string;
  name: string;
  subscription_plan: string;
  subscription_status: string;
  trial_ends_at?: string | null;
}

// Dates en UTC, comme le serveur : trial_ends_at est stocké en UTC sans fuseau.
const today = () => new Date().toISOString().slice(0, 10);
const endDate = (tenant: SubscriptionTenant) => tenant.trial_ends_at?.slice(0, 10) ?? "";

export function isTrialOver(tenant: SubscriptionTenant): boolean {
  if (tenant.subscription_status !== "trialing") return false;
  return !tenant.trial_ends_at || new Date(`${tenant.trial_ends_at.replace(/Z$/, "")}Z`) <= new Date();
}

export function TenantSubscriptionDialog({ tenant, onSuccess }: { tenant: SubscriptionTenant; onSuccess: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [plan, setPlan] = useState(tenant.subscription_plan);
  const [status, setStatus] = useState(tenant.subscription_status);
  const [end, setEnd] = useState(endDate(tenant));

  const trial = status === "trialing";
  const endChanged = trial && end !== endDate(tenant);
  const statusChanged = status !== tenant.subscription_status;
  // Changer seulement l'offre d'un essai terminé reste possible, mais ne rend pas l'accès : on le dit.
  const invalidEnd = trial && (endChanged || statusChanged) && (!end || end < today());

  const extend = () => {
    const from = end > today() ? end : today();
    const next = new Date(`${from}T00:00:00Z`);
    next.setUTCDate(next.getUTCDate() + TRIAL_DAYS);
    setEnd(next.toISOString().slice(0, 10));
  };

  const handleSave = async () => {
    const body: Record<string, string> = {};
    if (plan !== tenant.subscription_plan) body.plan = plan;
    if (statusChanged) body.status = status;
    if (endChanged) body.expires_at = `${end}T23:59:59Z`;
    if (Object.keys(body).length === 0) {
      setOpen(false);
      return;
    }
    setLoading(true);
    try {
      await apiClient.patch(`/platform/tenants/${tenant.id}/subscription/`, body);
      toast.success(t(`${NS}.updated`, { name: tenant.name, plan: planLabel(t, plan) }));
      setOpen(false);
      onSuccess();
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : t(`${NS}.error`));
    } finally {
      setLoading(false);
    }
  };

  const hint = trial ? "hintTrial" : status === "active" ? "hintActive" : "hintEnded";

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          setPlan(tenant.subscription_plan);
          setStatus(tenant.subscription_status);
          setEnd(endDate(tenant));
        }
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm" variant="ghost" title={t(`${NS}.title`)}>
          <CreditCard className="w-4 h-4" />
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <CreditCard className="w-5 h-5" />
            {t(`${NS}.title`)}
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="text-sm text-muted-foreground">
            <p><strong>{t(`${NS}.tenant`)}</strong> {tenant.name}</p>
            <p><strong>{t(`${NS}.current`)}</strong> {planLabel(t, tenant.subscription_plan)}</p>
          </div>
          {isTrialOver(tenant) && (
            <p role="alert" className="flex gap-2 text-sm text-destructive">
              <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
              {t(`${NS}.trialOver`)}
            </p>
          )}
          <div className="space-y-2">
            <Label htmlFor={`plan-${tenant.id}`}>{t(`${NS}.next`)}</Label>
            <Select value={plan} onValueChange={setPlan}>
              <SelectTrigger id={`plan-${tenant.id}`}><SelectValue /></SelectTrigger>
              <SelectContent>
                {PLAN_SLUGS.map((slug) => (
                  <SelectItem key={slug} value={slug}>{planLabel(t, slug)}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor={`status-${tenant.id}`}>{t(`${NS}.status`)}</Label>
            <Select value={status} onValueChange={setStatus}>
              <SelectTrigger id={`status-${tenant.id}`}><SelectValue /></SelectTrigger>
              <SelectContent>
                {STATUSES.map((value) => (
                  <SelectItem key={value} value={value}>{t(`billing.status.${value}`)}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">{t(`${NS}.${hint}`)}</p>
          </div>
          {trial && (
            <div className="space-y-2">
              <Label htmlFor={`end-${tenant.id}`}>{t(`${NS}.trialEnd`)}</Label>
              <div className="flex gap-2">
                <Input id={`end-${tenant.id}`} type="date" min={today()} value={end} onChange={(e) => setEnd(e.target.value)} />
                <Button type="button" variant="outline" onClick={extend}>{t(`${NS}.extend`, { days: TRIAL_DAYS })}</Button>
              </div>
              {invalidEnd && <p className="text-xs text-destructive">{t(`${NS}.endRequired`)}</p>}
            </div>
          )}
        </div>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">{t("superAdminTenants.cancel")}</Button>
          </DialogClose>
          <Button onClick={handleSave} disabled={loading || invalidEnd}>
            {loading ? t(`${NS}.saving`) : t(`${NS}.save`)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
