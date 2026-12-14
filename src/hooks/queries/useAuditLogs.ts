import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";

export interface AuditLog {
    id: string;
    action: string;
    entity_type: string | null;
    entity_id: string | null;
    severity: "INFO" | "WARNING" | "CRITICAL" | null;
    user_id: string | null;
    user_email?: string;
    user_name?: string;
    created_at: string;
    old_values: any;
    new_values: any;
    ip_address: string | null;
    user_agent: string | null;
    action_type?: string;
}

/** Ligne de GET /audit/ : le serveur parle de `resource_type` et `details`. */
interface AuditRow extends Omit<AuditLog, "entity_type" | "entity_id" | "old_values" | "new_values"> {
    resource_type: string | null;
    resource_id: string | null;
    details: Record<string, unknown> | null;
}

/** Un identifiant de session n'apprend rien au lecteur et n'a pas à finir dans un export. */
const withoutSession = (details: AuditRow["details"]) => {
    if (!details) return null;
    const { session_id: _session, ...rest } = details;
    return Object.keys(rest).length > 0 ? rest : null;
};

/** Minuit (ou 23 h 59) à l'heure de l'utilisateur, envoyé en UTC. */
const dayBound = (day: string, time: string) => new Date(`${day}T${time}`).toISOString();

export interface AuditLogsFilters {
    action?: string;
    table?: string;
    severity?: "INFO" | "WARNING" | "CRITICAL" | "all";
    startDate?: string;
    endDate?: string;
    searchQuery?: string;
    page?: number;
    pageSize?: number;
}

export function useAuditLogs(filters?: AuditLogsFilters) {
    const { currentTenant } = useTenant();

    return useQuery({
        queryKey: ["audit-logs", currentTenant?.id, filters],
        queryFn: async () => {
            if (!currentTenant?.id) return { logs: [] as AuditLog[], totalCount: 0 };

            const page = filters?.page || 1;
            const pageSize = filters?.pageSize || 20;

            const params: Record<string, any> = {
                page,
                page_size: pageSize,
            };

            if (filters?.action && filters.action !== "all") {
                params.action_prefix = filters.action;
            }

            if (filters?.table && filters.table !== "all") {
                params.resource_type = filters.table;
            }

            if (filters?.severity && filters.severity !== "all") {
                params.severity = filters.severity;
            }

            if (filters?.startDate) {
                params.start_date = dayBound(filters.startDate, "00:00:00");
            }

            if (filters?.endDate) {
                params.end_date = dayBound(filters.endDate, "23:59:59.999");
            }

            if (filters?.searchQuery) {
                params.search = filters.searchQuery;
            }

            const { data, headers } = await apiClient.get<AuditRow[]>("/audit/", { params });

            return {
                logs: data.map(({ resource_type, resource_id, details, ...row }): AuditLog => ({
                    ...row,
                    entity_type: resource_type,
                    entity_id: resource_id,
                    old_values: null,
                    new_values: withoutSession(details),
                })),
                totalCount: Number(headers["x-total-count"] ?? data.length),
            };
        },
        enabled: !!currentTenant?.id,
        staleTime: 1000 * 60 * 2,
    });
}
