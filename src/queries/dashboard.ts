import { apiClient } from "@/api/client";

/** Réponse de `GET /analytics/home/`. `null` = non mesuré : jamais affiché comme 0. */
export interface AdminHome {
    finance: {
        invoiced: number;
        collected: number;
        outstanding: number;
        overdueCount: number;
        overdueAmount: number;
        overdueDays: number;
        collectedByMonth: { month: string; amount: number }[];
    };
    attendanceToday: number | null;
    /** `null` : aucun emploi du temps saisi, l'absence d'appel ne peut pas être détectée. */
    classesWithoutRollCall: { id: string; name: string }[] | null;
    classesToWatch: { id: string; name: string; students: number; attendanceRate: number | null; average: number | null }[];
}

export const dashboardQueries = {
    stats: (tenantId: string, canReadAdmissions: boolean) => ({
        queryKey: ['dashboard', 'stats', tenantId, canReadAdmissions] as const,
        queryFn: async () => {
            // ANALYTICS-ZERO-01 : un indicateur indisponible (503) n'est plus remplacé par des zéros,
            // indiscernables d'un établissement vide : l'erreur remonte et l'écran l'affiche.
            const [academic, home, admissions] = await Promise.all([
                apiClient.get("/analytics/academic-kpis/"),
                apiClient.get<AdminHome>("/analytics/home/"),
                // Pas demandé à un rôle sans ce droit (comptable) : inconnu, donc masqué à l'écran, jamais 0.
                canReadAdmissions ? apiClient.get("/admissions/stats/").catch(() => null) : null,
            ]);

            return {
                ...home.data,
                totalStudents: (academic.data.totalStudents || 0) as number,
                pendingAdmissions: admissions
                    ? ((admissions.data.SUBMITTED || 0) + (admissions.data.UNDER_REVIEW || 0)) as number
                    : null,
            };
        },
        staleTime: 5 * 60 * 1000, // 5 minutes
    }),
    chartData: (tenantId: string) => ({
        queryKey: ['dashboard', 'charts', tenantId] as const,
        queryFn: async () => {
            if (!tenantId) return {
                studentsByLevel: [],
                attendanceStats: [],
                classAverages: []
            };

            // ANALYTICS-ZERO-01 : pas de repli silencieux sur des graphiques vides.
            const [academicStats, operational] = await Promise.all([
                apiClient.get("/analytics/academic-stats/"),
                apiClient.get("/analytics/operational-kpis/"),
            ]);

            // null : aucune présence saisie, pas de camembert « 0 % présents » (faux zéro).
            const attendanceRate: number | null = operational.data.studentAttendanceRate ?? null;
            return {
                studentsByLevel: (academicStats.data.headcountByLevel || []).map((l: { level_name: string | null; students: number }) => ({
                    name: l.level_name,
                    count: l.students
                })),
                attendanceStats: attendanceRate === null ? [] : [
                    { key: 'present', name: 'Présents', value: attendanceRate, percentage: attendanceRate },
                    { key: 'absent', name: 'Absents', value: 100 - attendanceRate, percentage: 100 - attendanceRate }
                ],
                classAverages: (academicStats.data.byClass || [])
                    .filter((c: { average_grade: number | null }) => c.average_grade !== null && c.average_grade !== undefined)
                    .map((c: { class_name: string; average_grade: number }) => ({
                        name: c.class_name,
                        moyenne: c.average_grade
                    }))
            };
        },
        staleTime: 10 * 60 * 1000, // 10 minutes
    }),
    teacherStats: (userId: string, tenantId: string) => ({
        queryKey: ['teacher-dashboard', 'stats', userId, tenantId] as const,
        queryFn: async () => {
            if (!tenantId || !userId) return { pendingHomework: 0 };
            const homework = await apiClient.get("/homework/", { params: { teacher_id: userId, status: "ACTIVE" } })
                .catch(() => ({ data: [] }));
            return {
                pendingHomework: Array.isArray(homework.data) ? homework.data.length : 0,
            };
        },
        staleTime: 5 * 60 * 1000,
    }),
};
