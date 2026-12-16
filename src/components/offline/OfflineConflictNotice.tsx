/**
 * OfflineConflictNotice — présences saisies hors connexion que le serveur a
 * refusées (409 : une présence existait déjà, saisie par quelqu'un d'autre).
 *
 * Le bandeau de synchronisation ne s'affichait que dans l'espace admin et
 * quelques secondes seulement : un enseignant ne savait pas que sa saisie
 * n'avait pas été retenue (essai hors connexion réel, 2026-12-16). Ce message
 * reste affiché tant que l'enseignant n'a pas confirmé l'avoir vu.
 */
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  acknowledgeRejectedAttendance,
  getRejectedDrafts,
  offlineDb,
  type PendingAttendance,
} from "@/lib/offlineDb";

interface Props {
  tenantId: string | undefined;
  /** Change après chaque synchronisation : relit les refus. */
  refreshKey?: unknown;
}

interface RejectedRow {
  id: number;
  name: string;
  date: string;
}

export function OfflineConflictNotice({ tenantId, refreshKey }: Props) {
  const { t } = useTranslation();
  const [rows, setRows] = useState<RejectedRow[]>([]);

  const load = useCallback(async () => {
    if (!tenantId) return setRows([]);
    try {
      const { attendance } = await getRejectedDrafts();
      const own = attendance.filter((a: PendingAttendance) => a.tenantId === tenantId && a.id !== undefined);
      const students = await offlineDb.cachedStudents.bulkGet(own.map((a) => a.studentId));
      setRows(
        own.map((a, i) => ({
          id: a.id as number,
          name: students[i] ? `${students[i]!.lastName} ${students[i]!.firstName}`.trim() : a.studentId,
          date: a.date,
        })),
      );
    } catch (error) {
      console.warn("[offline] lecture des présences refusées impossible", error);
    }
  }, [tenantId]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  if (rows.length === 0) return null;

  const acknowledge = async () => {
    try {
      await acknowledgeRejectedAttendance(rows.map((r) => r.id));
      setRows([]);
    } catch (error) {
      console.warn("[offline] effacement des présences refusées impossible", error);
    }
  };

  return (
    <Card role="alert" className="border-destructive/40 bg-destructive/5">
      <CardContent className="p-4 space-y-3">
        <div className="flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-destructive shrink-0 mt-0.5" aria-hidden="true" />
          <div className="space-y-1">
            <p className="font-semibold text-foreground">
              {t("offlineAttendance.conflicts.title", { count: rows.length })}
            </p>
            <p className="text-sm text-muted-foreground">{t("offlineAttendance.conflicts.explanation")}</p>
          </div>
        </div>
        <ul className="text-sm list-disc ps-9 space-y-0.5">
          {rows.map((r) => (
            <li key={r.id}>
              {r.name} — {r.date}
            </li>
          ))}
        </ul>
        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={acknowledge}>
            {t("offlineAttendance.conflicts.acknowledge")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
