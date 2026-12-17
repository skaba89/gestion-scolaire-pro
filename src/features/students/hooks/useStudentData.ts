import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { apiClient } from "@/api/client";

/** `null` : aucune note ou aucun appel enregistré, jamais 0. */
export interface StudentSummary { average: number | null; attendanceRate: number | null; absences: number }

export interface StudentDashboardStudent {
    id: string;
    first_name: string;
    last_name: string;
    registration_number?: string;
    photo_url?: string;
    [key: string]: unknown;
}

export interface StudentDashboardEnrollment {
    class_id?: string;
    class_name?: string;
    [key: string]: unknown;
}

export interface StudentHomeworkItem {
    id: string;
    title: string;
    description?: string | null;
    due_date: string;
    due_time?: string | null;
    max_points?: number;
    subjects?: { name?: string } | null;
    profiles?: { first_name?: string; last_name?: string } | null;
    [key: string]: unknown;
}

export interface StudentHomeworkSubmission {
    id: string;
    homework_id: string;
    content: string | null;
    submitted_at: string | null;
    grade: number | null;
    feedback: string | null;
    [key: string]: unknown;
}

export interface StudentScheduleSlot {
    id: string;
    day_of_week: number;
    start_time: string;
    end_time?: string;
    subject?: string;
    subjects?: { name?: string } | null;
    profiles?: { first_name?: string; last_name?: string } | null;
    room?: string | null;
    [key: string]: unknown;
}

export interface StudentDashboardData {
    student: StudentDashboardStudent | null;
    enrollment: StudentDashboardEnrollment | null;
    grades: unknown[];
    summary: StudentSummary | null;
    homework: StudentHomeworkItem[];
    schedule: StudentScheduleSlot[];
    checkInHistory: unknown[];
    submissions: StudentHomeworkSubmission[];
}

/**
 * Données du portail élève, depuis GET /students/dashboard/ (un seul appel,
 * partagé en cache par toutes les pages qui l'utilisent).
 * `enabled: false` permet à un composant commun à plusieurs portails
 * (ReminderSystem) de ne pas l'appeler pour un autre rôle.
 */
export const useStudentData = ({ enabled = true }: { enabled?: boolean } = {}) => {
    const { user } = useAuth();
    const { tenant } = useTenant();

    const dashboardQuery = useQuery({
        queryKey: ["student-dashboard", user?.id, tenant?.id],
        queryFn: async (): Promise<StudentDashboardData | null> => {
            if (!user?.id || !tenant?.id) return null;
            const { data } = await apiClient.get<StudentDashboardData>('/students/dashboard/');
            return data;
        },
        enabled: enabled && !!user?.id && !!tenant?.id,
    });

    const data = dashboardQuery.data || {
        student: null,
        enrollment: null,
        grades: [],
        summary: null,
        homework: [],
        schedule: [],
        checkInHistory: [],
        submissions: []
    };

    return {
        student: data.student,
        enrollment: data.enrollment,
        grades: data.grades,
        summary: data.summary as StudentSummary | null | undefined,
        homework: data.homework,
        schedule: data.schedule,
        checkInHistory: data.checkInHistory,
        submissions: data.submissions,
        isLoading: dashboardQuery.isLoading,
        studentId: data.student?.id,
        classId: data.enrollment?.class_id,
        queries: {
            dashboard: dashboardQuery
        }
    };
};
