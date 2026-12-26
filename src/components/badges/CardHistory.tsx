import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { useTenant } from "@/contexts/TenantContext";
import { listCardHistory, type CardStatus } from "@/features/students/utils/studentCards";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

const FILTERS: (CardStatus | "ALL")[] = ["ALL", "ACTIVE", "LOST", "REVOKED", "REPLACED", "EXPIRED"];
const PAGE_SIZE = 50;

/** Toutes les cartes d'élèves émises : en service, perdues, révoquées, remplacées, expirées (P15-L8). */
export default function CardHistory() {
  const { t, i18n } = useTranslation();
  const { tenant } = useTenant();
  const [status, setStatus] = useState<CardStatus | "ALL">("ALL");
  const [page, setPage] = useState(0);
  // Une ligne de plus que la page : dit s'il existe une page suivante.
  const { data = [], isLoading, isError } = useQuery({
    queryKey: ["student-card-history", tenant?.id, status, page],
    queryFn: () => listCardHistory({ status: status === "ALL" ? undefined : status, skip: page * PAGE_SIZE, limit: PAGE_SIZE + 1 }),
    enabled: !!tenant?.id,
  });
  const rows = data.slice(0, PAGE_SIZE);
  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(i18n.language) : "—");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2" role="group" aria-label={t("badges.cardHistory.filter")}>
        {FILTERS.map((value) => (
          <Button key={value} size="sm" variant={status === value ? "default" : "outline"} aria-pressed={status === value}
            onClick={() => { setStatus(value); setPage(0); }}>
            {t(`badges.cardHistory.status.${value}`)}
          </Button>
        ))}
      </div>
      {isLoading ? <p className="py-8 text-center">{t("common.loading")}</p>
        : isError ? <p className="py-8 text-center text-destructive" role="alert">{t("badges.loadError")}</p>
        : rows.length === 0 ? <p className="py-8 text-center text-muted-foreground">{t("badges.cardHistory.empty")}</p>
        : (
          <Table>
            <TableHeader>
              <TableRow>
                {["name", "code", "state", "issued", "ended", "reason"].map((column) => (
                  <TableHead key={column}>{t(`badges.cardHistory.${column}`)}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => (
                <TableRow key={row.id}>
                  <TableCell className="font-medium">{row.first_name} {row.last_name}</TableCell>
                  <TableCell className="font-mono text-xs">{row.card_uid}</TableCell>
                  <TableCell>
                    <Badge variant={row.status === "ACTIVE" ? "default" : row.status === "LOST" ? "destructive" : "secondary"}>
                      {t(`badges.cardHistory.status.${row.status}`)}
                    </Badge>
                  </TableCell>
                  <TableCell>{day(row.issued_at)}</TableCell>
                  <TableCell>{day(row.ended_at)}</TableCell>
                  <TableCell>{row.end_reason || "—"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      {(page > 0 || data.length > PAGE_SIZE) && (
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>{t("common.previous")}</Button>
          <Button size="sm" variant="outline" disabled={data.length <= PAGE_SIZE} onClick={() => setPage(page + 1)}>{t("common.next")}</Button>
        </div>
      )}
    </div>
  );
}
