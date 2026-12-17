import {
    Table,
    TableBody,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { format } from "date-fns";
import { fr } from "date-fns/locale";
import { cn } from "@/lib/utils";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { History } from "lucide-react";


interface AuditLog {
    id: string;
    action: string;
    entity_type: string | null;
    severity: "INFO" | "WARNING" | "CRITICAL" | null; // null affiché comme INFO
    created_at: string | null;
    user_name?: string;
    user_email?: string;
    new_values: any;
}

interface AuditLogTableProps {
    logs: AuditLog[];
    isLoading: boolean;
    getActionInfo: (action: string) => { label: string; icon: any; color: string };
    tableLabels: Record<string, string>;
    severityColors: Record<string, string>;
}

export const AuditLogTable = ({
    logs,
    isLoading,
    getActionInfo,
    tableLabels,
    severityColors
}: AuditLogTableProps) => {
    const { t } = useTranslation();
    if (isLoading) {
        return <TableSkeleton columns={6} rows={10} />;
    }

    if (logs.length === 0) {
        return (
            <EmptyState
                icon={History}
                title="Aucun historique"
                description="Aucune action n'a été enregistrée pour les filtres sélectionnés."
            />
        );
    }

    return (
        <div className="rounded-md border">
            <Table>
                <TableHeader className="bg-background">
                    <TableRow>
                        <TableHead className="w-[150px] bg-background">Date</TableHead>
                        <TableHead className="w-[200px] bg-background">Utilisateur</TableHead>
                        <TableHead className="w-[120px] bg-background">Action</TableHead>
                        <TableHead className="w-[100px] bg-background">Niveau</TableHead>
                        <TableHead className="w-[150px] bg-background">{t("auditLogs.colTable")}</TableHead>
                        <TableHead className="bg-background">Détails</TableHead>
                    </TableRow>
                </TableHeader>
                <TableBody>
                    {logs.map((log) => {
                        const actionInfo = getActionInfo(log.action);
                        const ActionIcon = actionInfo.icon;

                        return (
                            <TableRow
                                key={log.id}
                                className="hover:bg-muted/30"
                            >
                                <TableCell className="text-sm whitespace-nowrap">
                                    {log.created_at
                                        ? format(new Date(log.created_at), "dd/MM/yyyy HH:mm", { locale: fr })
                                        : "—"}
                                </TableCell>
                                <TableCell>
                                    <div>
                                        <p className="font-medium text-sm">
                                            {log.user_name || log.user_email || t("auditLogs.unknownAuthor")}
                                        </p>
                                        <p className="text-xs text-muted-foreground">
                                            {log.user_name ? log.user_email : null}
                                        </p>
                                    </div>
                                </TableCell>
                                <TableCell>
                                    <Badge className={cn(actionInfo.color, "text-white gap-1")}>
                                        <ActionIcon className="w-3 h-3" />
                                        {actionInfo.label}
                                    </Badge>
                                </TableCell>
                                <TableCell>
                                    <Badge
                                        variant="outline"
                                        className={cn("px-2 py-0.5 text-[10px] font-bold border", severityColors[log.severity || "INFO"])}
                                    >
                                        {log.severity || "INFO"}
                                    </Badge>
                                </TableCell>
                                <TableCell>
                                    {log.entity_type ? (
                                        <Badge variant="outline" className="font-normal">
                                            {tableLabels[log.entity_type] || log.entity_type}
                                        </Badge>
                                    ) : (
                                        "—"
                                    )}
                                </TableCell>
                                <TableCell className="max-w-xs">
                                    {log.new_values ? (
                                        <p className="text-xs text-muted-foreground truncate">
                                            {Object.entries(log.new_values)
                                                .map(([key, value]) => `${key} : ${typeof value === "object" ? JSON.stringify(value) : value}`)
                                                .join(" · ")}
                                        </p>
                                    ) : (
                                        "—"
                                    )}
                                </TableCell>
                            </TableRow>
                        );
                    })}
                </TableBody>
            </Table>
        </div>
    );
};
