import { useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, ScanLine, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { resolveUploadUrl } from "@/utils/url";
import QRScanner from "./QRScanner";
import { formatDay, verifyBadge } from "./peopleBadges";

/** Contrôle visuel d'un badge (P15-L8) : qui est-ce, et est-il valable ? N'enregistre aucun passage. */
export default function BadgeVerify() {
  const { t, i18n } = useTranslation();
  const [code, setCode] = useState("");
  const [scanning, setScanning] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const check = useMutation({ mutationFn: verifyBadge });

  // Prêt pour le badge suivant : une douchette USB saisit le code puis « Entrée ».
  useEffect(() => { input.current?.focus(); }, [check.data, check.error]);

  const verify = (value: string) => {
    const trimmed = value.trim();
    if (trimmed) check.mutate(trimmed);
    setCode("");
  };
  const submit = (event: FormEvent) => { event.preventDefault(); verify(code); };

  const result = check.data;
  const unknown = (check.error as { response?: { status?: number } } | null)?.response?.status === 404;
  const role = result && (result.category
    ? t(`badges.people.category.${result.category}`)
    : t(`badges.verify.holder.${result.holder_type}`));
  const expires = result && formatDay(result.expires_on, i18n.language);

  return (
    <div className="mx-auto max-w-xl space-y-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <Label htmlFor="verify-code">{t("badges.verify.code")}</Label>
          <Input id="verify-code" ref={input} autoComplete="off" maxLength={64} value={code} onChange={(e) => setCode(e.target.value)} />
        </div>
        <Button type="submit" disabled={!code.trim() || check.isPending}>{t("badges.verify.submit")}</Button>
        <Button type="button" variant="outline" onClick={() => setScanning(true)}>
          <ScanLine className="mr-2 h-4 w-4" aria-hidden="true" />{t("badges.verify.camera")}
        </Button>
      </form>
      <p className="text-sm text-muted-foreground">{t("badges.verify.hint")}</p>

      <div aria-live="assertive">
        {check.isPending && <p className="py-6 text-center">{t("common.loading")}</p>}
        {result && !check.isPending && (
          <div className={`flex items-center gap-4 rounded-lg p-4 ${result.valid ? "bg-success text-success-foreground" : "bg-destructive text-destructive-foreground"}`}>
            {result.photo_url
              ? <img src={resolveUploadUrl(result.photo_url)} alt={t("badges.verify.photoAlt")} className="h-32 w-24 shrink-0 rounded object-cover" />
              : result.valid ? <CheckCircle2 className="h-12 w-12 shrink-0" aria-hidden="true" /> : <XCircle className="h-12 w-12 shrink-0" aria-hidden="true" />}
            <div className="min-w-0">
              <p className="text-xl font-bold">{t(`badges.verify.status.${result.status}`)}</p>
              <p className="text-lg font-medium">{result.name}</p>
              <p>{[role, result.detail].filter(Boolean).join(" · ")}</p>
              {expires && <p className="text-sm">{t("badges.print.validUntil", { date: expires })}</p>}
            </div>
          </div>
        )}
        {check.isError && !check.isPending && (
          <div className="flex items-center gap-4 rounded-lg bg-destructive p-4 text-destructive-foreground">
            <XCircle className="h-12 w-12 shrink-0" aria-hidden="true" />
            <p className="text-xl font-bold">{t(unknown ? "badges.verify.unknown" : "badges.verify.failed")}</p>
          </div>
        )}
      </div>

      {scanning && <QRScanner onScan={(data) => { setScanning(false); verify(data); }} onClose={() => setScanning(false)} />}
    </div>
  );
}
