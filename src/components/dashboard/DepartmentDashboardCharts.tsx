import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { BarList, HomeEmpty, HomeSection } from "@/components/dashboard/home/HomeBlocks";
import { Skeleton } from "@/components/ui/skeleton";
import { BarChart3 } from "lucide-react";
import type { ReactNode } from "react";
import { XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, LineChart, Line, Legend } from "recharts";
import { format, subDays, startOfMonth, endOfMonth } from "date-fns";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { parseDepartmentClassrooms } from "@/utils/departmentClassrooms";
import { useClassrooms } from "@/queries/classrooms";
import { buildDepartmentEnrollmentCounts, parseDepartmentEnrollmentResponse } from "@/utils/departmentEnrollmentCounts";
import { buildDepartmentAttendanceTrends } from "@/utils/departmentAttendanceTrends";
import { buildDepartmentGradeDistribution } from "@/utils/departmentGradeDistribution";
import { buildDepartmentExamStatusCounts } from "@/utils/departmentExamStatusCounts";
import { dateFnsLocale } from "@/lib/locale";
import { useTranslation } from "react-i18next";
import { CHART_STATUS } from "@/lib/chart-colors";

interface DepartmentDashboardChartsProps {
  departmentId: string;
}

/** Même ordre que `buildDepartmentGradeDistribution` et `buildDepartmentExamStatusCounts`. */
const GRADE_KEYS = ["grade16", "grade14", "grade12", "grade10", "grade0"] as const;
const EXAM_KEYS = ["scheduled", "completed", "cancelled"] as const;

/** Une panne, un chargement et une absence de données ne se ressemblent jamais. */
function ChartBlock({ title, error, loading, empty, children }: {
  title: string; error: string | false; loading: boolean; empty: string | false; children: ReactNode;
}) {
  return (
    <HomeSection title={title}>
      {error ? <p role="alert" className="text-sm text-destructive">{error}</p>
        : loading ? <Skeleton className="h-40 w-full rounded-xl" />
        : empty ? <HomeEmpty icon={BarChart3}>{empty}</HomeEmpty>
        : children}
    </HomeSection>
  );
}

export function DepartmentDashboardCharts({ departmentId }: DepartmentDashboardChartsProps) {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const { StudentsLabel } = useStudentLabel();
  const { data: tenantClassrooms = [], isError: tenantClassroomsError } = useClassrooms(tenant?.id || "");

  // Get classrooms for this department
  const { data: departmentClassrooms, isLoading: classroomsLoading, isError: departmentClassroomsError } = useQuery({
    queryKey: ['department-classrooms-ids', departmentId, tenant?.id],
    queryFn: async () => {
      // The infrastructure endpoint returns all departments of the authenticated tenant.
      // Filter by department here; it does not accept department_id as a filter.
      const { data: cdData } = await apiClient.get('/infrastructure/classroom-departments/');
      return parseDepartmentClassrooms(cdData, departmentId);
    },
    enabled: !!departmentId && !!tenant?.id,
  });

  const classroomIds = departmentClassrooms?.map(cd => cd.class_id) || [];

  // Students per classroom
  const { data: studentsPerClassroom, isLoading: studentsLoading, isError: studentsPerClassroomError } = useQuery({
    queryKey: ['students-per-classroom', classroomIds, tenant?.id, tenantClassrooms],
    queryFn: async () => {
      if (classroomIds.length === 0) return [];
      const { data: enrollData } = await apiClient.get('/enrollments/', {
        params: { status: 'active', class_ids: classroomIds.join(',') },
      });
      const enrollmentsList = parseDepartmentEnrollmentResponse(enrollData);

      // Enrollment responses have student info but no classroom name.
      // Resolve labels from the canonical tenant-scoped classrooms query.
      return buildDepartmentEnrollmentCounts(enrollmentsList, classroomIds, tenantClassrooms);
    },
    enabled: classroomIds.length > 0 && !!tenant?.id,
  });

  // Attendance trend API supports a single classroom_id, date_from/date_to,
  // and paginated {items}; it does not support class_ids or date_range.
  const { data: attendanceTrends, isLoading: attendanceLoading, isError: attendanceTrendsError } = useQuery({
    queryKey: ['attendance-trends', classroomIds, tenant?.id],
    queryFn: async () => {
      if (classroomIds.length === 0) return [];
      const now = new Date();
      const dayDates = Array.from({ length: 7 }, (_, i) => subDays(now, 6 - i));
      const days = dayDates.map(day => ({
        date: format(day, 'yyyy-MM-dd'),
        label: format(day, 'EEE', { locale: dateFnsLocale() }),
      }));
      const attendance = [];
      // Scope every request at the API using classroom_id and tenant auth.
      // Paginate instead of silently truncating to the default 100 records.
      for (const classroomId of new Set(classroomIds)) {
        let offset = 0;
        const limit = 500;
        for (let page = 0; page < 100; page++) {
          const { data } = await apiClient.get('/attendance/', {
            params: {
              classroom_id: classroomId,
              date_from: days[0].date,
              date_to: days[days.length - 1].date,
              limit,
              offset,
            },
          });
          if (!data || !Array.isArray(data.items)) {
            throw new Error('Réponse des présences non conforme');
          }
          attendance.push(...data.items);
          if (data.items.length < limit) break;
          if (page === 99) throw new Error('Trop de présences pour le graphique');
          offset += limit;
        }
      }
      return buildDepartmentAttendanceTrends(attendance, days, classroomIds);
    },
    enabled: classroomIds.length > 0 && !!tenant?.id,
  });

  // The grade API accepts one class_id and returns paginated {items, pages}.
  // Fetch the whole series; do not silently report zero on API failures.
  const { data: gradeDistribution, isLoading: gradesLoading, isError: gradeDistributionError } = useQuery({
    queryKey: ['grade-distribution', classroomIds, tenant?.id],
    queryFn: async () => {
      if (classroomIds.length === 0) return [];
      const grades: Array<{ score: number; max_score: number; id: string }> = [];
      const seen = new Set<string>();
      for (const classroomId of new Set(classroomIds)) {
        for (let page = 1; page <= 100; page++) {
          const { data } = await apiClient.get('/grades/', {
            params: { class_id: classroomId, page, page_size: 100 },
          });
          if (!data || !Array.isArray(data.items) || !Number.isInteger(data.pages)) {
            throw new Error('Réponse des notes non conforme');
          }
          for (const grade of data.items) {
            if (grade && typeof grade.id === 'string' && !seen.has(grade.id)) {
              seen.add(grade.id);
              grades.push(grade);
            }
          }
          if (page >= data.pages) break;
          if (page === 100) throw new Error('Trop de notes pour le graphique');
        }
      }
      return buildDepartmentGradeDistribution(grades);
    },
    enabled: classroomIds.length > 0 && !!tenant?.id,
  });

  // Exams this month
  const { data: examsThisMonth, isLoading: examsLoading, isError: examsThisMonthError } = useQuery({
    queryKey: ['exams-this-month', departmentId, tenant?.id],
    queryFn: async () => {
      const startDate = format(startOfMonth(new Date()), 'yyyy-MM-dd');
      const endDate = format(endOfMonth(new Date()), 'yyyy-MM-dd');

      // Backend authenticates the tenant and current user's department.
      // This endpoint returns {exams, classrooms, subjects, terms}, and
      // does not implement date_from/date_to query filters.
      const { data: examsData } = await apiClient.get('/department-portal/exams/');
      return buildDepartmentExamStatusCounts(examsData, startDate, endDate, departmentId);
    },
    enabled: !!departmentId && !!tenant?.id,
  });

  const hasAttendance = attendanceTrends?.some((day) => day.present + day.absent + day.late > 0);
  const hasGrades = gradeDistribution?.some((bucket) => bucket.value > 0);
  const hasExams = examsThisMonth?.some((status) => status.value > 0);
  const classroomsError = (departmentClassroomsError || tenantClassroomsError) && t("departmentPortal.charts.classroomsError");
  const axis = { fontSize: 12, tickLine: false, axisLine: false, tick: { fill: "hsl(var(--muted-foreground))" } };
  const perClass = t("departmentPortal.charts.perClass", { label: StudentsLabel });

  return (
    <div className="grid gap-10 lg:grid-cols-2">
      <ChartBlock
        title={perClass}
        error={classroomsError || (studentsPerClassroomError && t("departmentPortal.charts.headcountError"))}
        loading={classroomsLoading || studentsLoading}
        empty={!studentsPerClassroom?.length && t("home.department.noStudents")}
      >
        <BarList label={perClass} items={(studentsPerClassroom ?? []).map(({ name, count }) => ({ label: name, value: count }))} />
      </ChartBlock>

      <ChartBlock
        title={t("departmentPortal.charts.attendanceTrends")}
        error={attendanceTrendsError && t("departmentPortal.charts.attendanceError")}
        loading={classroomsLoading || attendanceLoading}
        empty={!hasAttendance && t("home.department.noAttendance")}
      >
        <div className="h-60">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={attendanceTrends} margin={{ top: 8, right: 8, bottom: 0, left: -24 }}>
              <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
              <XAxis dataKey="date" {...axis} />
              <YAxis allowDecimals={false} {...axis} />
              <Tooltip contentStyle={{ backgroundColor: "hsl(var(--background))", borderColor: "hsl(var(--border))", borderRadius: 12, fontSize: 12 }} />
              <Legend wrapperStyle={{ fontSize: 12 }} formatter={(name) => <span className="text-foreground">{name}</span>} />
              <Line type="linear" dataKey="present" stroke={CHART_STATUS.good} name={t("departmentPortal.charts.present")} strokeWidth={2} />
              <Line type="linear" dataKey="absent" stroke={CHART_STATUS.bad} name={t("departmentPortal.charts.absent")} strokeWidth={2} />
              <Line type="linear" dataKey="late" stroke={CHART_STATUS.warning} name={t("home.department.late")} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </ChartBlock>

      <ChartBlock
        title={t("departmentPortal.charts.gradeDistribution")}
        error={gradeDistributionError && t("departmentPortal.charts.gradesError")}
        loading={classroomsLoading || gradesLoading}
        empty={!hasGrades && t("home.department.noGrades")}
      >
        <BarList
          label={t("departmentPortal.charts.gradeDistribution")}
          items={(gradeDistribution ?? []).map(({ value }, index) => ({ label: t(`home.department.${GRADE_KEYS[index]}`), value }))}
        />
      </ChartBlock>

      <ChartBlock
        title={t("departmentPortal.charts.examsThisMonth")}
        error={examsThisMonthError && t("departmentPortal.charts.examsError")}
        loading={examsLoading}
        empty={!hasExams && t("home.department.noExams")}
      >
        <BarList
          label={t("departmentPortal.charts.examsThisMonth")}
          items={(examsThisMonth ?? []).map(({ value }, index) => ({ label: t(`home.department.${EXAM_KEYS[index]}`), value }))}
        />
      </ChartBlock>
    </div>
  );
}
