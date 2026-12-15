import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { Building2, Calendar, CheckCircle2, ClipboardCheck, CreditCard, Users, Wallet } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { SecurityAlerts } from "@/components/admin/security/SecurityAlerts";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { AnalyticsReportButton } from "@/components/dashboard/AnalyticsReportButton";
import { DashboardSkeleton } from "@/components/dashboard/DashboardSkeleton";
import {
  FigureStrip, HomeEmpty, HomeHeader, HomeSection, HomeTable, TodoPanel, type TodoItem,
} from "@/components/dashboard/home/HomeBlocks";
import { MonthlyCollections } from "@/components/dashboard/home/MonthlyCollections";
import { OnboardingTour } from "@/components/onboarding/OnboardingTour";
import { useCurrency } from "@/hooks/useCurrency";
import { useEducationModules } from "@/hooks/useEducationModules";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { intlLocale } from "@/lib/locale";
import { hasPermission, type Permission } from "@/lib/permissions";
import { academicYearQueries } from "@/queries/academic-years";
import { dashboardQueries } from "@/queries/dashboard";

/** Noms de classes cités en clair dans « à traiter », le reste est compté. */
const NAMED_CLASSES = 4;

const Dashboard = () => {
  const { t } = useTranslation();
  const { profile, roles } = useAuth();
  const { tenant, isLoading: tenantLoading } = useTenant();
  const { studentLabel, StudentsLabel } = useStudentLabel();
  const { getTenantUrl } = useTenantUrl();
  const { isPathEnabled } = useEducationModules();
  const { formatCurrencyCompact } = useCurrency();

  const { data: stats, isLoading, isError: statsUnavailable, refetch: refetchStats } = useQuery({
    ...dashboardQueries.stats(tenant?.id || '', hasPermission(roles, "admissions:read")),
    enabled: !!tenant,
  });

  const { data: academicYears, isSuccess: yearsLoaded } = useQuery({
    ...academicYearQueries.all(tenant?.id || ''),
    enabled: !!tenant,
  });
  const currentAcademicYear = academicYears?.find(y => y.is_current)?.name || null;

  /** Lien proposé seulement si le rôle a le droit et si le module est actif (règle du menu). */
  const pageUrl = (path: string, permission: Permission) => {
    const href = getTenantUrl(path);
    return hasPermission(roles, permission) && isPathEnabled(href) ? href : null;
  };
  const percent = (value: number | null | undefined) =>
    value == null ? "—" : new Intl.NumberFormat(intlLocale(), { style: "percent", maximumFractionDigits: 0 }).format(value / 100);
  const decimal = (value: number | null) =>
    value == null ? "—" : new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }).format(value);

  if (tenantLoading || isLoading) {
    return <DashboardSkeleton />;
  }

  // Show setup wizard if no tenant
  if (!tenant) {
    return (
      <div className="space-y-6">
        <div className="mb-8">
          <h2 className="text-2xl font-display font-bold mb-2">
            {t("dashboard.welcomeNoTenant", { name: profile?.first_name || "Admin" })}
          </h2>
          <p className="text-muted-foreground">
            {t("dashboard.noTenantDesc")}
          </p>
        </div>

        <Card className="border-primary/50 bg-primary/5">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-primary">
              <Building2 className="w-5 h-5" />
              {t("dashboard.createTenantTitle")}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-muted-foreground">
              {t("dashboard.createTenantDesc")}
            </p>
            <Link to={getTenantUrl("/admin/create-tenant")}>
              <Button size="lg">
                <Building2 className="w-4 h-4 mr-2" />
                {t("dashboard.createTenantBtn")}
              </Button>
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  const admissionsUrl = pageUrl("/admin/admissions", "admissions:read");
  const attendanceUrl = pageUrl("/admin/live-attendance", "attendance:read");
  const financesUrl = pageUrl("/admin/finances", "fees:read");
  const classesUrl = pageUrl("/admin/classrooms", "classrooms:manage");
  const enrolUrl = pageUrl("/admin/students", "students:create");

  const missing = stats?.classesWithoutRollCall ?? [];
  const missingNames = missing.slice(0, NAMED_CLASSES).map((c) => c.name).join(", ");
  const todo: TodoItem[] = [];
  if (stats?.pendingAdmissions && admissionsUrl) {
    todo.push({
      id: "admissions", count: stats.pendingAdmissions, href: admissionsUrl,
      label: t("home.admin.admissions"), detail: t("home.admin.admissionsDetail"), action: t("home.admin.review"),
    });
  }
  if (missing.length > 0 && attendanceUrl) {
    todo.push({
      id: "roll-call", count: missing.length, href: attendanceUrl, label: t("home.admin.rollCall"),
      detail: missing.length > NAMED_CLASSES
        ? t("home.admin.andOthers", { names: missingNames, count: missing.length - NAMED_CLASSES })
        : missingNames,
      action: t("home.admin.seeAttendance"),
    });
  }
  if (stats && stats.finance.overdueCount > 0 && financesUrl) {
    todo.push({
      id: "overdue", count: stats.finance.overdueCount, href: financesUrl,
      label: t("home.admin.overdue", { days: stats.finance.overdueDays }),
      detail: t("home.admin.overdueDetail", { amount: formatCurrencyCompact(stats.finance.overdueAmount) }),
      action: t("home.admin.remind"),
    });
  }

  const today = new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(new Date());

  return (
    <div className="space-y-8">
      <HomeHeader
        title={t("home.hello", { name: profile?.first_name || "Admin" })}
        subtitle={currentAcademicYear ? t("home.admin.dateAndYear", { date: today, year: currentAcademicYear }) : today}
      >
        <AnalyticsReportButton />
        {enrolUrl && (
          <Button asChild>
            <Link to={`${enrolUrl}?new=1`}>{t("home.admin.addStudent", { label: studentLabel })}</Link>
          </Button>
        )}
      </HomeHeader>

      {statsUnavailable || !stats ? (
        <AnalyticsUnavailable onRetry={() => refetchStats()} />
      ) : (
        <>
          <TodoPanel title={t("home.admin.todo")} empty={t("home.admin.nothingToDo")} items={todo} />

          <FigureStrip
            figures={[
              {
                icon: Users, label: t("dashboard.statStudents", { label: StudentsLabel }),
                value: new Intl.NumberFormat(intlLocale()).format(stats.totalStudents),
                hint: currentAcademicYear ? t("home.admin.year", { year: currentAcademicYear }) : undefined,
              },
              {
                icon: ClipboardCheck, label: t("home.admin.attendanceToday"), value: percent(stats.attendanceToday),
                hint: stats.attendanceToday == null
                  ? t("home.admin.noRollCallYet")
                  : missing.length > 0 ? t("home.admin.missingRollCalls", { count: missing.length }) : undefined,
              },
              {
                icon: Wallet, label: t("home.admin.collected"), value: formatCurrencyCompact(stats.finance.collected),
                hint: stats.finance.invoiced > 0
                  ? t("home.admin.shareOfInvoiced", { share: percent((stats.finance.collected / stats.finance.invoiced) * 100) })
                  : undefined,
              },
              {
                icon: CreditCard, label: t("dashboard.statPendingInvoices"), value: formatCurrencyCompact(stats.finance.outstanding),
                hint: stats.finance.overdueAmount > 0
                  ? t("home.admin.ofWhichOverdue", {
                    amount: formatCurrencyCompact(stats.finance.overdueAmount), days: stats.finance.overdueDays,
                  })
                  : undefined,
              },
            ]}
          />

          <div className="grid gap-10 lg:grid-cols-2">
            <HomeSection
              title={t("home.admin.monthly")}
              link={financesUrl ? { href: financesUrl, label: t("home.admin.openFinances") } : undefined}
            >
              {stats.finance.invoiced === 0 && stats.finance.collected === 0 ? (
                <HomeEmpty icon={Wallet}>{t("home.admin.noInvoice")}</HomeEmpty>
              ) : (
                <MonthlyCollections
                  months={stats.finance.collectedByMonth} collected={stats.finance.collected} invoiced={stats.finance.invoiced}
                />
              )}
            </HomeSection>

            <HomeSection
              title={t("home.admin.watch")}
              link={classesUrl ? { href: classesUrl, label: t("home.admin.allClasses") } : undefined}
            >
              {stats.classesToWatch.length === 0 ? (
                <HomeEmpty icon={CheckCircle2}>{t("home.admin.nothingToWatch")}</HomeEmpty>
              ) : (
                <>
                  <HomeTable
                    label={t("home.admin.watch")}
                    rows={stats.classesToWatch}
                    columns={[
                      { header: t("home.class"), cell: (row) => row.name },
                      { header: t("home.admin.headcount"), cell: (row) => row.students },
                      { header: t("home.attendance"), cell: (row) => percent(row.attendanceRate) },
                      { header: t("home.average"), cell: (row) => decimal(row.average) },
                    ]}
                  />
                  <p className="mt-3 text-xs text-muted-foreground">{t("home.admin.watchRule")}</p>
                </>
              )}
            </HomeSection>
          </div>
        </>
      )}

      <SecurityAlerts onlyWhenNeeded />

      {/* Setup reminder if no academic year */}
      {yearsLoaded && !currentAcademicYear && (
        <Card className="border-info/50 bg-info/5">
          <CardContent className="p-6">
            <div className="flex items-start gap-4">
              <div className="w-12 h-12 rounded-xl bg-info/20 flex items-center justify-center">
                <Calendar className="w-6 h-6 text-info" />
              </div>
              <div className="flex-1">
                <h3 className="font-semibold mb-1">{t("dashboard.setupAcademicYearTitle")}</h3>
                <p className="text-sm text-muted-foreground mb-4">
                  {t("dashboard.setupAcademicYearDesc")}
                </p>
                <Link to={getTenantUrl("/admin/academic-years")}>
                  <Button variant="default" size="sm">
                    {t("dashboard.setupAcademicYearBtn")}
                  </Button>
                </Link>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      <OnboardingTour />
    </div>
  );
};

export default Dashboard;
