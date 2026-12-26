import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useMutation } from "@tanstack/react-query";
import { format } from "date-fns";
import { toast } from "sonner";
import { apiClient } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export interface CorrectableCheckIn {
  id: string;
  name: string;
  direction: "IN" | "OUT";
  checkedAt: string;
}

/** Corrige ou annule un pointage. Motif obligatoire : il est conservé au journal avec les valeurs d'origine. */
export default function CheckInCorrectionDialog({ checkIn, onClose, onDone }: {
  checkIn: CorrectableCheckIn; onClose: () => void; onDone: () => void;
}) {
  const { t } = useTranslation();
  const initialTime = format(new Date(checkIn.checkedAt), "HH:mm");
  const [direction, setDirection] = useState(checkIn.direction);
  const [time, setTime] = useState(initialTime);
  const [reason, setReason] = useState("");

  const onSuccess = () => { toast.success(t("badges.correction.done")); onDone(); onClose(); };
  const onError = () => toast.error(t("badges.correction.failed"));
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, string> = { reason: reason.trim() };
      if (direction !== checkIn.direction) body.direction = direction;
      if (time !== initialTime) {
        const corrected = new Date(checkIn.checkedAt);
        const [hours, minutes] = time.split(":").map(Number);
        corrected.setHours(hours, minutes, 0, 0);
        body.checked_at = corrected.toISOString();
      }
      return apiClient.patch(`/school-life/check-ins/${checkIn.id}/`, body);
    },
    onSuccess, onError,
  });
  const cancel = useMutation({
    mutationFn: () => apiClient.post(`/school-life/check-ins/${checkIn.id}/cancel/`, { reason: reason.trim() }),
    onSuccess, onError,
  });

  const busy = save.isPending || cancel.isPending;
  const hasReason = reason.trim().length >= 3;
  const changed = direction !== checkIn.direction || (!!time && time !== initialTime);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("badges.correction.title")} — {checkIn.name}</DialogTitle>
          <DialogDescription>{t("badges.correction.hint")}</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1">
            <Label>{t("badges.correction.direction")}</Label>
            <Select value={direction} onValueChange={(v) => setDirection(v as "IN" | "OUT")}>
              <SelectTrigger aria-label={t("badges.correction.direction")}><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="IN">{t("badges.correction.in")}</SelectItem>
                <SelectItem value="OUT">{t("badges.correction.out")}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="correction-time">{t("badges.correction.time")}</Label>
            <Input id="correction-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} />
          </div>
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor="correction-reason">{t("badges.correction.reason")}</Label>
            <Input id="correction-reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
        </div>
        <DialogFooter className="gap-2">
          <Button variant="destructive" disabled={busy || !hasReason} onClick={() => cancel.mutate()}>
            {t("badges.correction.cancelCheckIn")}
          </Button>
          <Button disabled={busy || !hasReason || !changed} onClick={() => save.mutate()}>{t("badges.correction.save")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
