import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

interface Automation {
  enabled: boolean;
  stages: number[];
  sms_fallback: boolean;
  sms_monthly_cap: number;
  sms_used_this_month: number;
  activated_on: string | null;
  next_days: { date: string; families: number }[];
}

const URL = "/payments/reminders/automation/";
const day = (value: string) => value.split("-").reverse().join("/");
const stageLabel = (stage: number) =>
  stage < 0 ? `${-stage} jour(s) avant` : stage === 0 ? "le jour même" : `${stage} jour(s) après`;

/** « -3, 3, 15 » → [-3, 3, 15] ; null si la saisie n'est pas une liste d'entiers acceptée par le serveur. */
export const parseStages = (value: string): number[] | null => {
  const parts = value.split(/[\s,;]+/).filter(Boolean);
  const stages = parts.map(Number);
  const valid = stages.length >= 1 && stages.length <= 6 && new Set(stages).size === stages.length
    && stages.every((stage) => Number.isInteger(stage) && stage >= -30 && stage <= 90);
  return valid ? [...stages].sort((a, b) => a - b) : null;
};

/** Enregistré à part des autres paramètres : aucun autre écran ne peut réactiver des relances arrêtées. */
export const PaymentReminderAutomation = () => {
  const { tenant } = useTenant();
  const queryClient = useQueryClient();
  const key = ["payment-reminder-automation", tenant?.id];
  const [stagesText, setStagesText] = useState("");
  const [simulated, setSimulated] = useState<number[] | null>(null);
  const [sms, setSms] = useState(false);
  const [cap, setCap] = useState("0");

  const current = useQuery({
    queryKey: key,
    queryFn: async () => (await apiClient.get<Automation>(URL)).data,
    enabled: !!tenant?.id,
  });
  const data = current.data;
  useEffect(() => {
    if (!data) return;
    setStagesText(data.stages.join(", "));
    setSimulated(data.stages);
    setSms(data.sms_fallback);
    setCap(String(data.sms_monthly_cap));
  }, [data]);

  const stages = parseStages(stagesText);
  const preview = useQuery({
    queryKey: [...key, "preview", simulated],
    queryFn: async () => {
      const params = new URLSearchParams(simulated!.map((stage) => ["stages", String(stage)]));
      return (await apiClient.get<Automation>(`${URL}?${params}`)).data.next_days;
    },
    enabled: !!tenant?.id && !!simulated,
  });

  const save = useMutation({
    mutationFn: async (enabled: boolean) => (await apiClient.put<Automation>(URL, {
      enabled, stages, sms_fallback: sms, sms_monthly_cap: Number(cap) || 0,
    })).data,
    onSuccess: (saved) => {
      queryClient.setQueryData(key, saved);
      toast.success(saved.enabled ? "Relances automatiques activées" : "Relances automatiques arrêtées");
    },
    onError: () => toast.error("Le réglage n'a pas été enregistré. L'état affiché reste celui du serveur."),
  });

  if (current.isLoading) return <p role="status">Chargement des relances automatiques…</p>;
  if (current.isError || !data) {
    return (
      <div role="alert" className="p-4 rounded-lg border space-y-2">
        <p>L'état des relances automatiques n'a pas pu être lu.</p>
        <Button type="button" variant="outline" onClick={() => void current.refetch()}>Réessayer</Button>
      </div>
    );
  }

  const capValid = !sms || (Number.isInteger(Number(cap)) && Number(cap) > 0);
  const previewed = !!stages && !!simulated && stages.join() === simulated.join() && !!preview.data && !preview.isFetching;
  const ready = previewed && capValid && !save.isPending;

  return (
    <section className="p-4 rounded-lg border bg-card space-y-4" aria-labelledby="auto-reminders-title">
      <div>
        <h3 id="auto-reminders-title" className="flex items-center gap-2 font-medium">
          <Bell className="w-4 h-4 text-primary" />
          Relances automatiques : {data.enabled ? "activées" : "arrêtées"}
        </h3>
        <p className="text-sm text-muted-foreground">
          Un message au plus par famille et par jour, à 9 h (heure de Conakry), jamais le dimanche.
          {data.activated_on && ` Actives depuis le ${day(data.activated_on)}.`} Les retards plus anciens que
          l'activation se relancent depuis l'écran Finances.
        </p>
      </div>
      <div className="space-y-2">
        <Label htmlFor="reminder-stages">Jours par rapport à l'échéance (négatif = avant)</Label>
        <div className="flex gap-2">
          <Input id="reminder-stages" value={stagesText} onChange={(event) => setStagesText(event.target.value)} />
          <Button type="button" variant="outline" disabled={!stages} onClick={() => setSimulated(stages)}>Aperçu</Button>
        </div>
        <p className={`text-xs ${stages ? "text-muted-foreground" : "text-destructive"}`}>
          {stages ? stages.map(stageLabel).join(", ") : "De 1 à 6 nombres entiers différents, entre -30 et 90."}
        </p>
      </div>
      <div className="flex items-center justify-between gap-4">
        <Label htmlFor="reminder-sms">Envoyer un SMS si WhatsApp échoue (payant selon votre opérateur)</Label>
        <Switch id="reminder-sms" checked={sms} onCheckedChange={setSms} />
      </div>
      {sms && (
        <div className="space-y-1">
          <Label htmlFor="reminder-cap">Nombre maximal de SMS par mois</Label>
          <Input id="reminder-cap" type="number" min={1} value={cap} onChange={(event) => setCap(event.target.value)} />
          <p className="text-xs text-muted-foreground">{data.sms_used_this_month} SMS utilisés ce mois-ci</p>
        </div>
      )}
      <div>
        <p className="text-sm font-medium">Familles relancées les sept prochains jours</p>
        {preview.isError ? <p role="alert">L'aperçu a échoué.</p> : preview.isFetching || !preview.data ? (
          <p role="status"><Loader2 className="inline w-4 h-4 animate-spin" /> Calcul…</p>
        ) : (
          <ul className="text-sm grid grid-cols-2 sm:grid-cols-4 gap-1">
            {preview.data.map((entry) => <li key={entry.date}>{day(entry.date)} : {entry.families}</li>)}
          </ul>
        )}
      </div>
      <div className="flex gap-2">
        {data.enabled ? (
          <>
            <Button type="button" disabled={!ready} onClick={() => save.mutate(true)}>Enregistrer</Button>
            <Button type="button" variant="destructive" disabled={save.isPending || !stages || !capValid}
              onClick={() => save.mutate(false)}>Arrêter les relances</Button>
          </>
        ) : (
          <Button type="button" disabled={!ready} onClick={() => save.mutate(true)}>Activer les relances</Button>
        )}
      </div>
    </section>
  );
};
