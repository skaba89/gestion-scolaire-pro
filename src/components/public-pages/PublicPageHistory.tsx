/**
 * CMS-1c : historique d'une page publique et aperçu privé. L'aperçu reste dans l'administration
 * (aucune adresse publique, aucun jeton) et il est inerte : ni lien ni formulaire utilisable.
 */
import { lazy, Suspense, useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import type { PublicPageSection } from "@/hooks/usePublicPages";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const RenderSection = lazy(() => import("@/pages/public/PublicPageView").then((m) => ({ default: m.RenderSection })));

interface Snapshot {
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
}

const makeInert = (element: HTMLDivElement | null) => element?.setAttribute("inert", "");
const statusOf = (error: unknown) => (error as { response?: { status?: number } })?.response?.status;

/** Aperçu privé : contenu chargé par `load` (page entière ou version). */
export function PublicPagePreview({ title, queryKey, load, tenantSlug, onClose }: {
  title: string;
  queryKey: string[];
  load: () => Promise<Snapshot>;
  tenantSlug: string;
  onClose: () => void;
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
  const [toPublish, setToPublish] = useState<Draft | null>(null);
  const base = `/public-pages/${page.id}`;

  const { data: versions = [], isLoading, isError } = useQuery({
    queryKey: ["public-page-versions", page.id],
    queryFn: async () => (await apiClient.get<Version[]>(`${base}/versions/`)).data,
    staleTime: 0,
  });
  const fetchDraft = async () => (await apiClient.get<Draft>(`${base}/draft/`)).data;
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
  const askPublish = () => run(async () => setToPublish(await fetchDraft()), "publicPages.draftPublishError");
  const publish = (draft: Draft) => run(async () => {
    setToPublish(null);
    await apiClient.post(`${base}/publish/`, { revision: draft.revision, replace_newer: draft.is_stale });
    toast.success(t("publicPages.draftPublished"));
    await refresh();
  }, "publicPages.draftPublishError");

  const labels: Record<string, string> = {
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
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="secondary">{labels[version.status] ?? version.status}</Badge>
                  <Button variant="outline" size="sm" onClick={() => setPreview(version)}>{t("publicPages.preview")}</Button>
                  {canEdit && (version.status === "DRAFT" ? (
                    <Button size="sm" disabled={busy} onClick={askPublish}>{t("publicPages.publishDraft")}</Button>
                  ) : (
                    <Button variant="outline" size="sm" disabled={busy} onClick={() => restore(version)}>
                      {t("publicPages.restoreVersion")}
                    </Button>
                  ))}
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

      {toPublish && (
        <Dialog open onOpenChange={(open) => !open && setToPublish(null)}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("publicPages.publishDraft")} — {toPublish.title}</DialogTitle>
              <DialogDescription>{t("publicPages.publishDraftDesc")}</DialogDescription>
            </DialogHeader>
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
