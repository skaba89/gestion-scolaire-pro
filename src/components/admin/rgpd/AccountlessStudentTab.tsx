import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Search, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { apiClient } from "@/api/client";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { apiErrorDetail } from "@/lib/api-error";
import { toList } from "@/lib/api-list";

interface StudentRow {
  id: string;
  registration_number: string;
  first_name: string;
  last_name: string;
  class_name?: string | null;
  status?: string | null;
}

interface AnonymizationPreview {
  student: StudentRow;
  can_anonymize: boolean;
  blocking_reason: string | null;
  erased: Record<string, number | boolean>;
  kept: Record<string, number>;
  manual_review: Record<string, number>;
}

const ORIGINS = ["LEGAL_GUARDIAN", "ADULT_STUDENT", "SCHOOL"] as const;

/** Anonymisation d'un élève sans compte : recherche, aperçu, puis confirmation par le matricule. */
export function AccountlessStudentTab() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [origin, setOrigin] = useState("");
  const [reason, setReason] = useState("");
  const [confirmation, setConfirmation] = useState("");

  const results = useQuery({
    queryKey: ["rgpd", "accountless", "search", search],
    queryFn: async () => toList<StudentRow>((await apiClient.get("/rgpd/students/", { params: { q: search } })).data),
    enabled: search.length >= 2,
  });

  const preview = useQuery({
    queryKey: ["rgpd", "accountless", "preview", selectedId],
    queryFn: async () =>
      (await apiClient.get<AnonymizationPreview>(`/rgpd/students/${selectedId}/anonymization-preview/`)).data,
    enabled: selectedId !== null,
    // Décision irréversible : toujours l'état actuel, jamais un aperçu gardé en mémoire.
    staleTime: 0,
    gcTime: 0,
  });

  const select = (id: string | null) => {
    setSelectedId(id);
    setOrigin("");
    setReason("");
    setConfirmation("");
  };

  const anonymize = useMutation({
    mutationFn: async (studentId: string) =>
      (await apiClient.post<{ files_to_check: number }>(`/rgpd/students/${studentId}/anonymize/`, {
        reason: reason.trim(),
        request_origin: origin,
        registration_number: confirmation.trim(),
      })).data,
    onSuccess: (data) => {
      toast.success(t("rgpd.accountless.done"));
      if (data.files_to_check > 0) {
        toast.warning(t("rgpd.accountless.filesToCheck", { count: data.files_to_check }));
      }
      select(null);
      queryClient.invalidateQueries({ queryKey: ["rgpd"] });
      // Le nom effacé ne doit pas rester affiché dans les listes déjà chargées.
      queryClient.invalidateQueries({ queryKey: ["students"] });
    },
    onError: (error) => {
      toast.error(t("rgpd.processError"), { description: apiErrorDetail(error) });
    },
  });

  const submitSearch = () => {
    select(null);
    setSearch(input.trim());
  };

  const data = preview.data;
  const manualReview = Object.entries(data?.manual_review ?? {}).filter(([, count]) => count > 0);
  const erased = Object.entries(data?.erased ?? {}).filter(([, value]) => Boolean(value));
  const ready = Boolean(
    data?.can_anonymize && origin && reason.trim().length >= 3 &&
    confirmation.trim() === data.student.registration_number,
  );

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("rgpd.accountless.intro")}</p>
      <div className="flex gap-2">
        <Input
          aria-label={t("rgpd.accountless.searchLabel")}
          placeholder={t("rgpd.accountless.searchLabel")}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && input.trim().length >= 2 && submitSearch()}
        />
        <Button onClick={submitSearch} disabled={input.trim().length < 2}>
          <Search className="h-4 w-4 me-2" />
          {t("rgpd.search")}
        </Button>
      </div>

      {results.isLoading && <Skeleton className="h-16 w-full" />}
      {results.isError && <AnalyticsUnavailable onRetry={() => results.refetch()} />}
      {results.data?.length === 0 && (
        <p className="text-center py-6 text-muted-foreground border rounded-lg border-dashed">
          {t("rgpd.accountless.noResult")}
        </p>
      )}
      {selectedId === null && results.data && results.data.length > 0 && (
        <ul className="divide-y border rounded-lg">
          {results.data.map((student) => (
            <li key={student.id} className="flex flex-wrap items-center justify-between gap-2 p-3">
              <div>
                <p className="font-medium">{student.first_name} {student.last_name}</p>
                <p className="text-xs text-muted-foreground">
                  {[student.registration_number, student.class_name].filter(Boolean).join(" · ")}
                </p>
              </div>
              <Button size="sm" variant="outline" onClick={() => select(student.id)}>
                {t("rgpd.accountless.examine")}
              </Button>
            </li>
          ))}
        </ul>
      )}

      {preview.isLoading && <Skeleton className="h-40 w-full" />}
      {preview.isError && <AnalyticsUnavailable onRetry={() => preview.refetch()} />}
      {selectedId !== null && data && (
        <section className="border rounded-lg p-4 space-y-4" aria-label={t("rgpd.accountless.previewTitle")}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">
              {data.student.first_name} {data.student.last_name} · {data.student.registration_number}
            </h3>
            <Button size="sm" variant="ghost" onClick={() => select(null)}>{t("rgpd.accountless.back")}</Button>
          </div>

          <div className="grid gap-4 md:grid-cols-2 text-sm">
            <div>
              <h4 className="font-medium">{t("rgpd.accountless.erasedTitle")}</h4>
              <ul className="list-disc ps-5">
                <li>{t("rgpd.accountless.erased.identity")}</li>
                {erased.map(([key, value]) => (
                  <li key={key}>
                    {t(`rgpd.accountless.erased.${key}`)}{typeof value === "number" ? ` : ${value}` : ""}
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h4 className="font-medium">{t("rgpd.accountless.keptTitle")}</h4>
              <ul className="list-disc ps-5">
                <li>{t("rgpd.accountless.kept.registration")}</li>
                {Object.entries(data.kept).map(([key, count]) => (
                  <li key={key}>{t(`rgpd.accountless.kept.${key}`)} : {count}</li>
                ))}
              </ul>
            </div>
          </div>

          {manualReview.length > 0 && (
            <div className="rounded-lg bg-muted p-3 text-sm">
              <p className="font-medium flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-orange-600" />
                {t("rgpd.accountless.manualTitle")}
              </p>
              <ul className="list-disc ps-5">
                {manualReview.map(([key, count]) => (
                  <li key={key}>{t(`rgpd.accountless.manual.${key}`)} : {count}</li>
                ))}
              </ul>
            </div>
          )}

          {!data.can_anonymize ? (
            <p role="alert" className="rounded-lg border border-orange-500 p-3 text-sm">{data.blocking_reason}</p>
          ) : (
            <div className="space-y-3 border-t pt-4">
              <p className="text-sm font-medium text-destructive">{t("rgpd.accountless.irreversible")}</p>
              <div className="space-y-1">
                <Label htmlFor="rgpd-origin">{t("rgpd.accountless.originLabel")}</Label>
                <select
                  id="rgpd-origin"
                  value={origin}
                  onChange={(e) => setOrigin(e.target.value)}
                  className="flex h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">{t("rgpd.accountless.originPlaceholder")}</option>
                  {ORIGINS.map((value) => (
                    <option key={value} value={value}>{t(`rgpd.accountless.origin.${value}`)}</option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="rgpd-reason">{t("rgpd.anonymizeReason")}</Label>
                <Textarea id="rgpd-reason" rows={2} maxLength={500} value={reason}
                  onChange={(e) => setReason(e.target.value)} />
                <p className="text-xs text-muted-foreground">{t("rgpd.accountless.reasonHelp")}</p>
              </div>
              <div className="space-y-1">
                <Label htmlFor="rgpd-confirm">
                  {t("rgpd.accountless.confirmLabel", { value: data.student.registration_number })}
                </Label>
                <Input id="rgpd-confirm" autoComplete="off" value={confirmation}
                  onChange={(e) => setConfirmation(e.target.value)} />
              </div>
              <Button
                variant="destructive"
                disabled={!ready || anonymize.isPending}
                onClick={() => anonymize.mutate(data.student.id)}
              >
                <Trash2 className="h-4 w-4 me-2" />
                {anonymize.isPending ? t("rgpd.anonymizing") : t("rgpd.confirmAnonymizeBtn")}
              </Button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
