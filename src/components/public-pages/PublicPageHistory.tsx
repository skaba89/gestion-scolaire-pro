/**
 * CMS-1c : historique d'une page publique et aperçu privé. L'aperçu reste dans l'administration
 * (aucune adresse publique, aucun jeton) et il est inerte : ni lien ni formulaire utilisable.
 */
import { lazy, Suspense, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import type { PublicPageSection } from "@/hooks/usePublicPages";
import { useEditorialWorkflow } from "@/components/public-pages/EditorialWorkflowSetting";
import { PageChanges, type PageContent } from "@/components/public-pages/PageChanges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

const RenderSection = lazy(() => import("@/pages/public/PublicPageView").then((m) => ({ default: m.RenderSection })));

interface Snapshot extends PageContent {
  title: string;
  content?: PublicPageSection[] | null;
  primary_color?: string | null;
  secondary_color?: string | null;
}
interface Version {
  id: string;
  number: number;
  status: string;
  title: string;
  author_name: string | null;
  created_at: string;
}
interface Draft extends Version {
  snapshot: Snapshot;
  revision: string;
  is_stale: boolean;
  note?: string | null;
}

interface Comparison extends Draft {
  live: PageContent;
}

// Travail en cours (ACTIVE_STATUSES côté API).
const ACTIVE = ["DRAFT", "IN_REVIEW", "APPROVED"];

const makeInert = (element: HTMLDivElement | null) => element?.setAttribute("inert", "");
const statusOf = (error: unknown) => (error as { response?: { status?: number } })?.response?.status;

/** Aperçu privé : contenu chargé par `load` (page entière ou version). */
export function PublicPagePreview({ title, queryKey, load, tenantSlug, onClose, footer }: {
  title: string;
  queryKey: string[];
  load: () => Promise<Snapshot>;
  tenantSlug: string;
  onClose: () => void;
  /** Actions proposées une fois le contenu affiché. */
  footer?: ReactNode;
}) {
  const { t } = useTranslation();
  const { data, isLoading, isError } = useQuery({
    queryKey: ["public-page-preview", ...queryKey], queryFn: load, staleTime: 0, gcTime: 0,
  });
  const sections = Array.isArray(data?.content) ? data.content : [];
  const empty = <p className="p-6 text-muted-foreground">{t("publicPages.previewEmpty")}</p>;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-5xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("publicPages.preview")} — {title}</DialogTitle>
          <DialogDescription>{t("publicPages.previewPrivate")}</DialogDescription>
        </DialogHeader>
        {isLoading && <p>{t("publicPages.historyLoading")}</p>}
        {isError && <p role="alert" className="text-destructive">{t("publicPages.previewError")}</p>}
        {data && (
          <div ref={makeInert} className="rounded-lg border bg-white text-gray-900 overflow-hidden">
            <Suspense fallback={null}>
              {sections.length === 0 ? empty : sections.map((section, index) => (
                <RenderSection
                  key={index}
                  section={section}
                  primaryColor={data.primary_color || "#1e3a5f"}
                  secondaryColor={data.secondary_color || "#3b82f6"}
                  tenantSlug={tenantSlug}
                />
              ))}
            </Suspense>
          </div>
        )}
        {data && footer}
      </DialogContent>
    </Dialog>
  );
}

export function PublicPageHistory({ page, tenantSlug, onClose }: {
  page: { id: string; title: string };
  tenantSlug: string;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const { hasRole } = useAuth();
  const queryClient = useQueryClient();
  // Confort d'affichage : les droits sont appliqués par l'API.
  const canEdit = (["TENANT_ADMIN", "DIRECTOR", "SUPER_ADMIN"] as const).some((role) => hasRole(role));
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<Version | null>(null);
  const [toPublish, setToPublish] = useState<Comparison | null>(null);
  const [toReview, setToReview] = useState<Comparison | null>(null);
  const [note, setNote] = useState("");
  const { data: workflow, isLoading: workflowLoading } = useEditorialWorkflow();
  const base = `/public-pages/${page.id}`;

  const { data: versions = [], isLoading, isError } = useQuery({
    queryKey: ["public-page-versions", page.id],
    queryFn: async () => (await apiClient.get<Version[]>(`${base}/versions/`)).data,
    staleTime: 0,
  });
  const fetchDraft = async () => (await apiClient.get<Draft>(`${base}/draft/`)).data;
  // Brouillon et page en ligne lus ensemble : sans la page en ligne, ni relecture ni publication.
  const fetchComparison = async (): Promise<Comparison> => {
    const [draft, { data: live }] = await Promise.all([fetchDraft(), apiClient.get<PageContent>(`${base}/`)]);
    return { ...draft, live };
  };
  const active = versions.find((version) => ACTIVE.includes(version.status));
  const { data: currentDraft } = useQuery({
    queryKey: ["public-page-versions", page.id, "draft", active?.id, active?.status],
    queryFn: fetchDraft,
    enabled: Boolean(active),
    staleTime: 0,
  });
  const refresh = () => queryClient.invalidateQueries({
    predicate: ({ queryKey }) => ["public-page-versions", "public-pages"].includes(String(queryKey[0])),
  });

  const run = async (action: () => Promise<void>, failure: string) => {
    setBusy(true);
    try {
      await action();
    } catch (error) {
      toast.error(t(statusOf(error) === 409 ? "publicPages.draftConflict" : failure));
      await refresh();
    } finally {
      setBusy(false);
    }
  };
  const restore = (version: Version) => run(async () => {
    await apiClient.post(`${base}/versions/${version.id}/restore/`);
    toast.success(t("publicPages.restoreDone"));
    await refresh();
  }, "publicPages.restoreError");
  // Le brouillon est relu avant confirmation : la révision publiée est celle qui a été montrée.
  const askPublish = () => run(async () => setToPublish(await fetchComparison()), "publicPages.draftPublishError");
  const publish = (draft: Draft) => run(async () => {
    setToPublish(null);
    await apiClient.post(`${base}/publish/`, { revision: draft.revision, replace_newer: draft.is_stale });
    toast.success(t("publicPages.draftPublished"));
    await refresh();
  }, "publicPages.draftPublishError");

  const submit = () => run(async () => {
    const { revision } = await fetchDraft();
    await apiClient.post(`${base}/draft/submit/`, { revision });
    toast.success(t("publicPages.submitted"));
    await refresh();
  }, "publicPages.reviewError");
  // Le contenu affiché est celui de la révision validée : relue entre-temps, l'API refuse (409).
  const askReview = () => run(async () => {
    setNote("");
    setToReview(await fetchComparison());
  }, "publicPages.reviewError");
  const approve = (draft: Draft) => run(async () => {
    try {
      await apiClient.post(`${base}/draft/approve/`, { revision: draft.revision });
    } catch (error) {
      if (statusOf(error) !== 403) throw error;
      toast.error(t("publicPages.approveForbidden"));
      return;
    }
    setToReview(null);
    toast.success(t("publicPages.approved"));
    await refresh();
  }, "publicPages.reviewError");
  const requestChanges = (draft: Draft) => run(async () => {
    await apiClient.post(`${base}/draft/request-changes/`, { revision: draft.revision, note: note.trim() });
    setToReview(null);
    toast.success(t("publicPages.changesRequested"));
    await refresh();
  }, "publicPages.reviewError");

  const actionsFor = (version: Version) => {
    if (!ACTIVE.includes(version.status)) {
      return (
        <Button variant="outline" size="sm" disabled={busy} onClick={() => restore(version)}>
          {t("publicPages.restoreVersion")}
        </Button>
      );
    }
    if (workflowLoading) return null;
    if (workflow && version.status === "DRAFT") {
      return <Button size="sm" disabled={busy} onClick={submit}>{t("publicPages.submitReview")}</Button>;
    }
    return (
      <>
        {workflow && (
          <Button variant="outline" size="sm" disabled={busy} onClick={askReview}>{t("publicPages.review")}</Button>
        )}
        {(!workflow || version.status === "APPROVED") && (
          <Button size="sm" disabled={busy} onClick={askPublish}>{t("publicPages.publishDraft")}</Button>
        )}
      </>
    );
  };

  const labels: Record<string, string> = {
    IN_REVIEW: t("publicPages.versionInReview"),
    APPROVED: t("publicPages.versionApproved"),
    DRAFT: t("publicPages.versionDraft"),
    PUBLISHED: t("publicPages.versionPublished"),
    ARCHIVED: t("publicPages.versionArchived"),
  };

  return (
    <>
      <Dialog open onOpenChange={(open) => !open && onClose()}>
        <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("publicPages.history")} — {page.title}</DialogTitle>
            <DialogDescription>{t("publicPages.historyDesc")}</DialogDescription>
          </DialogHeader>
          {isLoading && <p>{t("publicPages.historyLoading")}</p>}
          {isError && <p role="alert" className="text-destructive">{t("publicPages.historyError")}</p>}
          {!isLoading && !isError && versions.length === 0 && <p>{t("publicPages.historyEmpty")}</p>}
          <ul className="space-y-2">
            {versions.map((version) => (
              <li key={version.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3">
                <div>
                  <p className="font-medium">{version.title}</p>
                  <p className="text-xs text-muted-foreground">
                    #{version.number} · {new Date(version.created_at).toLocaleString(i18n.language)}
                    {version.author_name ? ` · ${version.author_name}` : ""}
                  </p>
                  {version.id === active?.id && currentDraft?.note && (
                    <p className="mt-1 whitespace-pre-wrap text-sm">{t("publicPages.reviewNote")} : {currentDraft.note}</p>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="secondary">{labels[version.status] ?? version.status}</Badge>
                  <Button variant="outline" size="sm" onClick={() => setPreview(version)}>{t("publicPages.preview")}</Button>
                  {canEdit && actionsFor(version)}
                </div>
              </li>
            ))}
          </ul>
        </DialogContent>
      </Dialog>

      {preview && (
        <PublicPagePreview
          title={preview.title}
          queryKey={[page.id, preview.id]}
          load={async () => (await apiClient.get<{ snapshot: Snapshot }>(`${base}/versions/${preview.id}/`)).data.snapshot}
          tenantSlug={tenantSlug}
          onClose={() => setPreview(null)}
        />
      )}

      {toReview && (
        <PublicPagePreview
          title={toReview.title}
          queryKey={[page.id, "review", toReview.revision]}
          load={async () => toReview.snapshot}
          tenantSlug={tenantSlug}
          onClose={() => setToReview(null)}
          footer={
            <div className="space-y-3">
              <PageChanges live={toReview.live} draft={toReview.snapshot} />
              <Label htmlFor="review-note">{t("publicPages.reviewNote")}</Label>
              <Textarea id="review-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
              <DialogFooter>
                <Button variant="outline" disabled={busy || !note.trim()} onClick={() => requestChanges(toReview)}>
                  {t("publicPages.requestChanges")}
                </Button>
                {toReview.status === "IN_REVIEW" && (
                  <Button disabled={busy} onClick={() => approve(toReview)}>{t("publicPages.approve")}</Button>
                )}
              </DialogFooter>
            </div>
          }
        />
      )}

      {toPublish && (
        <Dialog open onOpenChange={(open) => !open && setToPublish(null)}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("publicPages.publishDraft")} — {toPublish.title}</DialogTitle>
              <DialogDescription>{t("publicPages.publishDraftDesc")}</DialogDescription>
            </DialogHeader>
            <PageChanges live={toPublish.live} draft={toPublish.snapshot} />
            {toPublish.is_stale && <p role="alert" className="text-destructive">{t("publicPages.draftStale")}</p>}
            <DialogFooter>
              <Button variant="outline" onClick={() => setToPublish(null)}>{t("publicPages.cancel")}</Button>
              <Button disabled={busy} onClick={() => publish(toPublish)}>{t("publicPages.publishDraftConfirm")}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
