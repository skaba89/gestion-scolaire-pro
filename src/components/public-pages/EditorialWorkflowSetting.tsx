/** Relecture des pages publiques : réglage de l'administration (CMS-1d). Les droits sont appliqués par l'API. */
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const SETTING_URL = "/public-pages/editorial-workflow/";

/** `undefined` tant que le réglage n'est pas lu : l'API refuse de toute façon une étape impossible. */
export function useEditorialWorkflow(enabled = true) {
  return useQuery({
    queryKey: ["public-pages-workflow"],
    queryFn: async () => (await apiClient.get<{ enabled: boolean }>(SETTING_URL)).data?.enabled === true,
    enabled,
    staleTime: 0,
  });
}

export function EditorialWorkflowSetting() {
  const { t } = useTranslation();
  const { hasRole } = useAuth();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const { data: active, isError } = useEditorialWorkflow(open);
  if (!hasRole("TENANT_ADMIN") && !hasRole("SUPER_ADMIN")) return null;

  const save = async () => {
    setSaving(true);
    try {
      await apiClient.put(SETTING_URL, { enabled: !active });
      toast.success(t("publicPages.workflowSaved"));
      await queryClient.invalidateQueries({ queryKey: ["public-pages-workflow"] });
      setOpen(false);
    } catch {
      toast.error(t("publicPages.workflowError"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>{t("publicPages.workflowSetting")}</Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("publicPages.workflowSetting")}</DialogTitle>
            <DialogDescription>{t("publicPages.workflowDesc")}</DialogDescription>
          </DialogHeader>
          {isError && <p role="alert" className="text-destructive">{t("publicPages.workflowError")}</p>}
          {active !== undefined && (
            <>
              <p className="font-medium">{t(active ? "publicPages.workflowOn" : "publicPages.workflowOff")}</p>
              {!active && <p>{t("publicPages.workflowTwoPeople")}</p>}
            </>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>{t("publicPages.cancel")}</Button>
            {active !== undefined && (
              <Button disabled={saving} onClick={save}>
                {t(active ? "publicPages.workflowDisable" : "publicPages.workflowEnable")}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
