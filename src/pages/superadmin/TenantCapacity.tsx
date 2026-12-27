import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { AlertTriangle, ArrowLeft, CheckCircle, Gauge, RotateCcw, XCircle } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { planLabel } from "@/lib/pricing";

const NS = "superAdminTenants.capacity";
const KEYS = ["max_students", "max_teachers", "max_staff", "max_ai_requests"] as const;
const SERVICES = ["whatsapp", "platform_email", "school_email", "ai"] as const;
const MAX_VALUE = 1_000_000;

type LimitKey = (typeof KEYS)[number];
type Mode = "plan" | "custom" | "unlimited";
interface Limit { plan: number | null; custom: boolean; limit: number | null; used: number; reached: boolean }
interface Service { ready: boolean; missing: string[]; provider?: string | null }
interface Capacity {
  tenant_id: string;
  name: string;
  subscription_plan: string;
  subscription_status: string;
  limits: Record<LimitKey, Limit>;
  ai_enabled: boolean;
  ai_period: string;
  services: Record<(typeof SERVICES)[number], Service>;
}
interface Draft { mode: Mode; value: string }

const draftOf = (limit: Limit): Draft => ({
  mode: !limit.custom ? "plan" : limit.limit === null ? "unlimited" : "custom",
  value: limit.limit === null ? "" : String(limit.limit),
});
const isValid = ({ mode, value }: Draft) => mode !== "custom" || (/^\d+$/.test(value) && Number(value) <= MAX_VALUE);
const isChanged = (limit: Limit, draft: Draft) => {
  const saved = draftOf(limit);
  return saved.mode !== draft.mode || (draft.mode === "custom" && saved.value !== draft.value);
};

function CapacityForm({ data, onSaved }: { data: Capacity; onSaved: (next: Capacity) => void }) {
  const { t } = useTranslation();
  const [drafts, setDrafts] = useState(
    () => Object.fromEntries(KEYS.map((key) => [key, draftOf(data.limits[key])])) as Record<LimitKey, Draft>,
  );
  const [aiEnabled, setAiEnabled] = useState(data.ai_enabled);
  const [saving, setSaving] = useState(false);

  const change = (key: LimitKey, next: Partial<Draft>) =>
    setDrafts((current) => ({ ...current, [key]: { ...current[key], ...next } }));
  const changedKeys = KEYS.filter((key) => isChanged(data.limits[key], drafts[key]));
  const dirty = changedKeys.length > 0 || aiEnabled !== data.ai_enabled;
  const valid = KEYS.every((key) => isValid(drafts[key]));

  const save = async () => {
    setSaving(true);
    try {
      const limits = Object.fromEntries(changedKeys.map((key) => {
        const { mode, value } = drafts[key];
        return [key, { custom: mode !== "plan", value: mode === "custom" ? Number(value) : null }];
      }));
      const response = await apiClient.patch<Capacity>(`/platform/tenants/${data.tenant_id}/capacity/`, {
        limits, ...(aiEnabled !== data.ai_enabled ? { ai_enabled: aiEnabled } : {}),
      });
      toast.success(t(`${NS}.saved`));
      onSaved(response.data);
    } catch {
      toast.error(t(`${NS}.saveError`));
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>{t(`${NS}.limitsTitle`)}</CardTitle>
          <CardDescription>{t(`${NS}.limitsText`)}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          {KEYS.map((key) => {
            const limit = data.limits[key];
            const draft = drafts[key];
            const label = t(`${NS}.limits.${key}`);
            const target = draft.mode === "custom" ? (isValid(draft) ? Number(draft.value) : null)
              : draft.mode === "unlimited" ? null
              : limit.custom ? limit.plan : limit.limit;
            return (
              <div key={key} className="space-y-2 border-b pb-4 last:border-0 last:pb-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Label htmlFor={`mode-${key}`}>{label}</Label>
                  <span className="text-sm text-muted-foreground">
                    {t(`${NS}.usage`, { used: limit.used, limit: limit.limit ?? t(`${NS}.unlimited`) })}
                    {key === "max_ai_requests" && ` · ${data.ai_period}`}
                  </span>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Select value={draft.mode} onValueChange={(mode) => change(key, { mode: mode as Mode })}>
                    <SelectTrigger id={`mode-${key}`} className="w-full sm:w-72"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="plan">
                        {t(`${NS}.modePlan`, { limit: limit.plan ?? t(`${NS}.unlimited`) })}
                      </SelectItem>
                      <SelectItem value="custom">{t(`${NS}.modeCustom`)}</SelectItem>
                      <SelectItem value="unlimited">{t(`${NS}.unlimited`)}</SelectItem>
                    </SelectContent>
                  </Select>
                  {draft.mode === "custom" && (
                    <Input
                      type="number" min={0} max={MAX_VALUE} step={1} className="w-36"
                      aria-label={t(`${NS}.valueOf`, { label })} aria-invalid={!isValid(draft)}
                      value={draft.value} onChange={(event) => change(key, { value: event.target.value })}
                    />
                  )}
                </div>
                {!isValid(draft) && <p className="text-xs text-destructive">{t(`${NS}.invalid`, { max: MAX_VALUE })}</p>}
                {target !== null && limit.used >= target && (
                  <p role="alert" className="flex gap-2 text-sm text-destructive">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                    {t(`${NS}.${limit.used > target ? "exceeded" : "reached"}`, { used: limit.used, limit: target })}
                  </p>
                )}
              </div>
            );
          })}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t(`${NS}.aiTitle`)}</CardTitle>
          <CardDescription>{t(`${NS}.aiText`)}</CardDescription>
        </CardHeader>
        <CardContent className="flex items-center gap-3">
          <Switch id="ai-enabled" checked={aiEnabled} onCheckedChange={setAiEnabled} />
          <Label htmlFor="ai-enabled">{t(`${NS}.aiSwitch`)}</Label>
        </CardContent>
      </Card>

      <div className="flex flex-wrap justify-end gap-2">
        <Button
          variant="outline" className="gap-2"
          disabled={saving || KEYS.every((key) => drafts[key].mode === "plan")}
          onClick={() => KEYS.forEach((key) => change(key, { mode: "plan" }))}
        >
          <RotateCcw className="h-4 w-4" />{t(`${NS}.reset`)}
        </Button>
        <Button onClick={save} disabled={!dirty || !valid || saving}>
          {saving ? t(`${NS}.saving`) : t(`${NS}.save`)}
        </Button>
      </div>
    </>
  );
}

/** Capacités et services d'un établissement (super administrateur). */
export default function TenantCapacity() {
  const { tenantId } = useParams<{ tenantId: string }>();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const queryKey = ["platform-tenant-capacity", tenantId];
  const { data, isLoading, isError, refetch, dataUpdatedAt } = useQuery({
    queryKey,
    queryFn: () => apiClient.get<Capacity>(`/platform/tenants/${tenantId}/capacity/`).then((r) => r.data),
    enabled: !!tenantId,
    refetchOnWindowFocus: false, // ne pas effacer une saisie en cours
    refetchOnReconnect: false,
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6 md:p-8">
      <Button variant="ghost" size="sm" className="gap-2" onClick={() => navigate("/super-admin")}>
        <ArrowLeft className="h-4 w-4" />{t(`${NS}.back`)}
      </Button>
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Gauge className="h-6 w-6" />{t(`${NS}.title`)}</h1>
        {data && (
          <p className="mt-1 text-muted-foreground">
            {data.name} · {planLabel(t, data.subscription_plan)} · {t(`billing.status.${data.subscription_status}`)}
          </p>
        )}
      </div>
      {isLoading && <p role="status">{t("superAdminTenants.loading")}</p>}
      {isError && (
        <div role="alert" className="space-y-3 rounded-lg border p-6">
          <p>{t(`${NS}.loadError`)}</p>
          <Button onClick={() => void refetch()}>{t(`${NS}.retry`)}</Button>
        </div>
      )}
      {data && (
        <>
          <CapacityForm key={dataUpdatedAt} data={data} onSaved={(next) => queryClient.setQueryData(queryKey, next)} />
          <Card>
            <CardHeader>
              <CardTitle>{t(`${NS}.servicesTitle`)}</CardTitle>
              <CardDescription>{t(`${NS}.servicesText`)}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {SERVICES.map((key) => {
                const service = data.services[key];
                return (
                  <div key={key} className="border-b pb-4 last:border-0 last:pb-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium">{t(`${NS}.services.${key}`)}</span>
                      <Badge variant={service.ready ? "default" : "secondary"} className="gap-1">
                        {service.ready ? <CheckCircle className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}
                        {t(`${NS}.${service.ready ? "configured" : "notReady"}`)}
                      </Badge>
                    </div>
                    {service.missing.length > 0 && (
                      <ul className="mt-2 list-disc ps-5 text-sm text-muted-foreground">
                        {service.missing.map((item) => <li key={item}>{t(`${NS}.missing.${key}.${item}`)}</li>)}
                      </ul>
                    )}
                    {key === "ai" && service.provider && (
                      <p className="mt-2 text-sm text-muted-foreground">{t(`${NS}.provider.${service.provider}`)}</p>
                    )}
                  </div>
                );
              })}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
