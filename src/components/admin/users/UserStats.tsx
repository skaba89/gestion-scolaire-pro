import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { getRoleLabel } from "@/lib/permissions";
import type { AppRole, RoleCounts } from "@/queries/users";

interface UserStatsProps {
    roleCounts?: RoleCounts;
    roleFilter: string;
    setRoleFilter: (role: string) => void;
}

const ROLES: AppRole[] = [
    "TENANT_ADMIN", "DIRECTOR", "DEPARTMENT_HEAD", "TEACHER", "STUDENT",
    "PARENT", "ACCOUNTANT", "STAFF", "SECRETARY", "ALUMNI",
];

/** Nombre de comptes par rôle dans l'établissement ; un clic filtre la liste. */
export const UserStats = ({ roleCounts, roleFilter, setRoleFilter }: UserStatsProps) => {
    const { t } = useTranslation();
    const { StudentLabel } = useStudentLabel();

    return (
        <div role="group" aria-label={t("users.byRole")} className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {ROLES.map((role) => {
                const active = roleFilter === role;
                return (
                    <button
                        key={role}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setRoleFilter(active ? "all" : role)}
                        className={cn(
                            "flex min-h-11 items-center justify-between gap-2 rounded-lg border bg-card px-3 py-2 text-start transition-colors",
                            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                            active ? "border-primary ring-1 ring-primary" : "border-border hover:bg-muted/50",
                        )}
                    >
                        <span className="text-sm text-muted-foreground">{getRoleLabel(role, StudentLabel)}</span>
                        <span className="font-semibold tabular-nums">{roleCounts ? roleCounts[role] ?? 0 : "–"}</span>
                    </button>
                );
            })}
        </div>
    );
};
