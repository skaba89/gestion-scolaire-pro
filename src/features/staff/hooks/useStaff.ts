import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useTenant } from "@/contexts/TenantContext";
import { staffService } from "../services/staffService";
import type { StaffFilters, StaffFormData, StaffRole } from "../types";
import { toast } from "sonner";
import { useAuditLog } from "@/hooks/useAuditLog";
import { useAuth } from "@/contexts/AuthContext";

export const useStaff = (filters?: StaffFilters & { page?: number; pageSize?: number }) => {
    const { currentTenant } = useTenant();
    const queryClient = useQueryClient();
    const { logCreate, logUpdate, logDelete } = useAuditLog();

    // ----------------------------------------------------------------------
    // Queries
    // ----------------------------------------------------------------------

    const staffQuery = useQuery({
        queryKey: ["staff", currentTenant?.id, filters],
        queryFn: async () => {
            if (!currentTenant?.id) return { data: [], totalCount: 0 };
            return staffService.listStaff(currentTenant.id, filters);
        },
        enabled: !!currentTenant?.id,
    });

    // ----------------------------------------------------------------------
    // Mutations
    // ----------------------------------------------------------------------

    const addStaffMutation = useMutation({
        mutationFn: (data: StaffFormData) => {
            if (!currentTenant?.id) throw new Error("No tenant selected");
            return staffService.addStaff(currentTenant.id, data);
        },
        onSuccess: (_, variables) => {
            queryClient.invalidateQueries({ queryKey: ["staff"] });
            queryClient.invalidateQueries({ queryKey: ["teachers"] }); // Invalidate legacy teachers query
            // We don't have the new user ID easily here unless we change return of addStaff, 
            // but let's assume we log based on email or something, or skip detailed log for now.
            // logCreate("staff", "unknown", variables); 
            toast.success("Membre du personnel ajouté avec succès");
        },
        onError: (error: Error) => toast.error(`Erreur: ${error.message}`),
    });

    const removeStaffRoleMutation = useMutation({
        mutationFn: ({ userId, role }: { userId: string; role: StaffRole }) => {
            if (!currentTenant?.id) throw new Error("No tenant selected");
            return staffService.removeStaffRole(currentTenant.id, userId, role);
        },
        onSuccess: (_, variables) => {
            queryClient.invalidateQueries({ queryKey: ["staff"] });
            queryClient.invalidateQueries({ queryKey: ["teachers"] });
            logDelete("staff_role", variables.userId, { role: variables.role });
            toast.success("Rôle retiré avec succès");
        },
        onError: (error: Error) => toast.error(`Erreur: ${error.message}`),
    });

    return {
        // Data
        staff: staffQuery.data?.data || [],
        totalCount: staffQuery.data?.totalCount || 0,
        isLoading: staffQuery.isLoading,
        error: staffQuery.error,

        // Actions
        addStaff: addStaffMutation.mutateAsync,
        removeStaffRole: removeStaffRoleMutation.mutateAsync,

        // Loading States
        isAdding: addStaffMutation.isPending,
        isRemoving: removeStaffRoleMutation.isPending,
    };
};

import { apiClient } from "@/api/client";

export interface TeacherLesson {
    id: string;
    class_id: string;
    start_time: string;
    end_time: string;
    subject: string | null;
    class_name: string;
    room: string | null;
    /** `to_call` : cours commencé, appel non fait. */
    roll_call: "done" | "to_call" | "upcoming";
}
export interface AssessmentToGrade { id: string; name: string; class_name: string; graded: number; expected: number }
export interface StudentToFollow {
    id: string; first_name: string; last_name: string; absences: number;
    /** Moyenne sur 20 dans les matières de l'enseignant ; `null` sans note. */
    average: number | null;
}

export interface TeacherAssignmentClassroom { id: string; name: string; [key: string]: unknown }
export interface TeacherAssignmentSubject { id: string; name: string; [key: string]: unknown }
interface TeacherAssignmentRow {
    class_id: string;
    subject_id: string;
    classrooms?: TeacherAssignmentClassroom;
    subjects?: TeacherAssignmentSubject;
    [key: string]: unknown;
}

export const useTeacherData = (teacherId?: string, { selfFallback = true }: { selfFallback?: boolean } = {}) => {
    const { user } = useAuth();
    const { currentTenant } = useTenant();
    // selfFallback (portail enseignant) : sans identifiant, l'enseignant connecté. Écrans
    // d'administration : jamais — sinon l'écran chargeait le tableau de bord enseignant de
    // l'administrateur lui-même (refusé à un compte limité à des cycles, parcours E2E 23).
    const targetId = teacherId || (selfFallback ? user?.id : undefined);

    const dashboardQuery = useQuery({
        queryKey: ["teacher-dashboard", currentTenant?.id, targetId],
        queryFn: async () => {
            if (!currentTenant?.id || !targetId) return null;
            if (teacherId) {
                const { data } = await apiClient.get(`/teachers/${targetId}/schedule/`);
                return { assignments: [], schedule: data ?? [], assessments: [] };
            }
            const { data } = await apiClient.get('/teachers/dashboard/', {
                params: { teacher_id: targetId }
            });
            return data;
        },
        enabled: !!currentTenant?.id && !!targetId,
    });

    const data = dashboardQuery.data || {
        assignments: [],
        schedule: [],
        assessments: []
    };

    const assignments: TeacherAssignmentRow[] = data.assignments || [];

    const assignedClassrooms = assignments.reduce((acc: TeacherAssignmentClassroom[], curr: TeacherAssignmentRow) => {
        if (curr.classrooms && !acc.find((c) => c.id === curr.class_id)) {
            acc.push(curr.classrooms);
        }
        return acc;
    }, [] as TeacherAssignmentClassroom[]);

    const assignedSubjects = assignments.reduce((acc: TeacherAssignmentSubject[], curr: TeacherAssignmentRow) => {
        if (curr.subjects && !acc.find((s) => s.id === curr.subject_id)) {
            acc.push(curr.subjects);
        }
        return acc;
    }, [] as TeacherAssignmentSubject[]);

    const getSubjectsForClassroom = (classroomId: string): TeacherAssignmentSubject[] => {
        return assignments
            .filter((a: TeacherAssignmentRow) => a.class_id === classroomId)
            .map((a: TeacherAssignmentRow) => a.subjects)
            .filter((s): s is TeacherAssignmentSubject => !!s);
    };

    return {
        assignments,
        assignedClassrooms,
        assignedSubjects,
        getSubjectsForClassroom,
        // Optional assessments return for unified data
        assessments: data.assessments || [],
        schedule: (data.schedule || []).map((slot: any) => ({
            ...slot,
            day_of_week: typeof slot.day_of_week === 'string' ? parseInt(slot.day_of_week) : slot.day_of_week
        })),
        // Accueil (GET /teachers/dashboard/) : calculé par le serveur, jour de la semaine compris.
        lessonsToday: (data.lessonsToday || []) as TeacherLesson[],
        assessmentsToGrade: (data.assessmentsToGrade || []) as AssessmentToGrade[],
        studentsToFollow: (data.studentsToFollow || []) as StudentToFollow[],
        isError: dashboardQuery.isError,
        refetch: dashboardQuery.refetch,
        isLoading: dashboardQuery.isLoading,
        isScheduleLoading: dashboardQuery.isLoading,
        isAssignmentsLoading: dashboardQuery.isLoading,
        hasAssignments: assignments.length > 0,
    };
};

// Écrans d'administration (liste et fiche d'un enseignant) : uniquement l'enseignant sélectionné.
export const useTeacherSchedule = (teacherId?: string) => useTeacherData(teacherId, { selfFallback: false });
