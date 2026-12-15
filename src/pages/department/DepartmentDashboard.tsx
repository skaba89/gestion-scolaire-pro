import { Activity, BookOpen, Building2, CalendarCheck, GraduationCap, Users } from "lucide-react";
import { useTranslation } from "react-i18next";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { DepartmentDashboardCharts } from "@/components/dashboard/DepartmentDashboardCharts";
import { FigureStrip, HomeEmpty, HomeHeader, HomeSection, TodoPanel, type TodoItem } from "@/components/dashboard/home/HomeBlocks";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { useDepartmentDashboard } from "@/features/departments/hooks/useDepartment";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { intlLocale } from "@/lib/locale";

/** Sous ce taux, l'assiduité est signalée (objectif affiché : 80 %). */
const ATTENDANCE_GOAL = 80;

const DepartmentDashboard = () => {
  const { t } = useTranslation();
  const { StudentsLabel } = useStudentLabel();
  const { getTenantUrl } = useTenantUrl();
  const { data, isLoading, isError, error, refetch } = useDepartmentDashboard();

  if (isLoading) return <TableSkeleton columns={4} rows={8} />;

  // 404 = aucun département attribué ; toute autre erreur est une panne, pas une absence de droit.
  if (isError && (error as { response?: { status?: number } }).response?.status !== 404) {
    return <AnalyticsUnavailable onRetry={() => refetch()} />;
  }

  if (!data?.department) {
    return (
      <div className="py-12 text-center">
        <Building2 className="mx-auto mb-4 h-12 w-12 text-muted-foreground" aria-hidden="true" />
        <h1 className="mb-2 font-display text-xl font-bold">{t("departmentPortal.dashboard.noDepartment")}</h1>
        <p className="text-muted-foreground">{t("departmentPortal.dashboard.noDepartmentHint")}</p>
      </div>
    );
  }

  const { department, stats, recent_activities } = data;
  const rate = stats.attendanceRate;
  const percent = (value: number) =>
    new Intl.NumberFormat(intlLocale(), { style: "percent", maximumFractionDigits: 0 }).format(value / 100);
  const today = new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(new Date());
  const moment = new Intl.DateTimeFormat(intlLocale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

  const watch: TodoItem[] = [];
  if (rate !== null && rate < ATTENDANCE_GOAL) {
    watch.push({
      id: "attendance", count: percent(rate),
      label: t("departmentPortal.dashboard.lowAttendance"),
      detail: t("departmentPortal.dashboard.lowAttendanceHint", { rate }),
      action: t("home.admin.seeAttendance"), href: getTenantUrl("/department/attendance"),
    });
  }
  if (stats.upcomingExams > 0) {
    watch.push({
      id: "exams", count: stats.upcomingExams,
      label: t("home.department.examsToCome"),
      detail: t("home.department.examsDetail"),
      action: t("home.department.seeExams"), href: getTenantUrl("/department/exams"),
    });
  }

  return (
    <div className="space-y-8">
      <HomeHeader title={department.name} subtitle={[today, department.description].filter(Boolean).join(", ")} />

      <TodoPanel title={t("departmentPortal.dashboard.watch")} empty={t("home.department.nothing")} items={watch} />

      <FigureStrip
        figures={[
          { icon: Users, label: StudentsLabel, value: String(stats.totalStudents) },
          { icon: GraduationCap, label: t("departmentPortal.dashboard.teachers"), value: String(stats.totalTeachers) },
          { icon: BookOpen, label: t("departmentPortal.dashboard.subjects"), value: String(stats.totalSubjects) },
          {
            icon: CalendarCheck, label: t("home.department.rate"),
            value: rate === null ? "—" : percent(rate),
            hint: rate === null ? t("home.department.noRollCall") : undefined,
          },
        ]}
      />

      <DepartmentDashboardCharts departmentId={department.id} />

      <HomeSection title={t("departmentPortal.dashboard.recentActivity")}>
        {recent_activities.length === 0 ? (
          <HomeEmpty icon={Activity}>{t("departmentPortal.dashboard.noActivity")}</HomeEmpty>
        ) : (
          <ul>
            {recent_activities.map((activity) => (
              <li key={`${activity.time}-${activity.description}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-border py-3">
                <p className="min-w-0 font-medium">{activity.description}</p>
                {activity.time && <p className="text-sm text-muted-foreground">{moment.format(new Date(activity.time))}</p>}
              </li>
            ))}
          </ul>
        )}
      </HomeSection>
    </div>
  );
};

export default DepartmentDashboard;
