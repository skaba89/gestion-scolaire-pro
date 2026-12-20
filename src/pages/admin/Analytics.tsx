import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTenant } from "@/contexts/TenantContext";
import { useCurrency } from "@/hooks/useCurrency";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { format, subMonths, eachMonthOfInterval, startOfMonth, endOfMonth, subDays } from "date-fns";
import { useTranslation } from "react-i18next";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { adminQueries } from "@/queries/admin";
import { apiClient } from "@/api/client";

// Modular components
import { AnalyticsHeader } from "@/components/admin/analytics/AnalyticsHeader";
import { AnalyticsKPIs } from "@/components/admin/analytics/AnalyticsKPIs";
import { AnalyticsSecondaryStats } from "@/components/admin/analytics/AnalyticsSecondaryStats";
import { AnalyticsAttendanceTab } from "@/components/admin/analytics/AnalyticsAttendanceTab";
import { AnalyticsGradesTab } from "@/components/admin/analytics/AnalyticsGradesTab";
import { AnalyticsFinancesTab } from "@/components/admin/analytics/AnalyticsFinancesTab";
import { AnalyticsAITab } from "@/components/admin/analytics/AnalyticsAITab";
import { dateFnsLocale } from "@/lib/locale";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";

export default function Analytics() {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const { formatCurrency, formatCurrencyCompact } = useCurrency();
  const { StudentsLabel } = useStudentLabel();

  const [selectedPeriod, setSelectedPeriod] = useState<string>("month");

  // Centralized KPIs query
  const { data: stats, isLoading: isKpisLoading, isError: kpiError, refetch: kpiRefetch } = useQuery({
    ...adminQueries.analyticsKPIs(tenant?.id || ""),
    enabled: !!tenant?.id,
  });

  // Attendance trend
  const { data: attendanceTrend, isError: atError, refetch: atRefetch } = useQuery({
    queryKey: ["analytics-attendance-trend", tenant?.id, selectedPeriod],
    queryFn: async () => {
      if (!tenant?.id) return [];
      const response = await apiClient.get('/analytics/attendance-trend/', {
        params: { period: selectedPeriod }
      });
      // Format the date for display (e.g. from "YYYY-MM-DD" to "DD/MM")
      const items = Array.isArray(response.data) ? response.data : [];
      return items.map((item: any) => ({
        ...item,
        date: format(new Date(item.date), "dd/MM", { locale: dateFnsLocale() })
      }));
    },
    enabled: !!tenant?.id,
  });

  // Grades distribution
  const { data: gradesDistribution, isError: gdError, refetch: gdRefetch } = useQuery({
    queryKey: ["analytics-grades-distribution", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];
      const response = await apiClient.get('/analytics/grades-distribution/');
      const data = Array.isArray(response.data) ? response.data : [];
      return data.map((item: any) => ({
        range: item.range,
        count: item.count,
        fill: item.range === "16-20" ? "hsl(142, 76%, 36%)"
          : item.range === "14-16" ? "hsl(160, 60%, 45%)"
            : item.range === "12-14" ? "hsl(199, 89%, 48%)"
              : item.range === "10-12" ? "hsl(38, 92%, 50%)"
                : item.range === "5-10" ? "hsl(25, 95%, 53%)"
                  : "hsl(0, 84%, 60%)",
      }));
    },
    enabled: !!tenant?.id,
  });

  // Monthly revenue
  const { data: revenueData, isError: rvError, refetch: rvRefetch } = useQuery({
    queryKey: ["analytics-revenue", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];
      const response = await apiClient.get('/analytics/revenue-trend/', {
        params: { months: 12 }
      });

      // Response gives { period: "YYYY-MM", revenue: X, paid: Y, pending: Z }
      // We want to format "period" into "MMM" (ex: "janv.")
      const data = Array.isArray(response.data) ? response.data : [];
      return data.map((item: any) => ({
        month: format(new Date(item.period + "-01"), "MMM", { locale: dateFnsLocale() }),
        montant: item.revenue
      }));
    },
    enabled: !!tenant?.id,
  });

  // Subjects performance
  const { data: subjectPerformance, isError: spError, refetch: spRefetch } = useQuery({
    queryKey: ["analytics-subjects", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];
      const response = await apiClient.get('/analytics/academic-stats/');
      // Returns { bySubject: [...], byClass: [...] }
      // We want name and moyenne
      const bySubject = Array.isArray(response.data?.bySubject) ? response.data.bySubject : [];
      return bySubject
        .map((s: any) => ({
          name: s.subject_name,
          moyenne: s.average_grade
        }))
        .sort((a: any, b: any) => b.moyenne - a.moyenne)
        .slice(0, 10);
    },
    enabled: !!tenant?.id,
  });

  // ANALYTICS-ZERO-01 : indicateurs indisponibles signalés, jamais affichés à zéro.
  const validStats = stats && [
    stats.totalStudents, stats.teacherCount, stats.classroomCount, stats.attendanceRate,
    stats.avgGrade, stats.collectionRate, stats.totalRevenue, stats.collectedRevenue,
    stats.pendingRevenue,
  ].every(Number.isFinite);
  const showStats = !!tenant?.id && !isKpisLoading && !kpiError && !!validStats;
  const failedStats = !!tenant?.id && !isKpisLoading && !showStats;
  const unavailable = failedStats || atError || gdError || rvError || spError;
  const retryUnavailable = () => {
    for (const [failed, retry] of [[failedStats, kpiRefetch], [atError, atRefetch], [gdError, gdRefetch],
      [rvError, rvRefetch], [spError, spRefetch]] as const) {
      if (failed) void retry();
    }
  };

  return (
    <div className="space-y-6">
      <AnalyticsHeader
        title={t("analytics.title", "Analytics Avancés")}
        subtitle={t("analytics.subtitle", "Vue d'ensemble complète de votre établissement")}
        selectedPeriod={selectedPeriod}
        onPeriodChange={setSelectedPeriod}
      />

      {unavailable && <AnalyticsUnavailable onRetry={retryUnavailable} />}

      {showStats && (
        <>
          <AnalyticsKPIs
            totalStudents={stats.totalStudents}
            attendanceRate={stats.attendanceRate}
            avgGrade={String(stats.avgGrade)}
            collectionRate={stats.collectionRate}
            studentsLabel={StudentsLabel}
          />

          <AnalyticsSecondaryStats
            teacherCount={stats.teacherCount}
            classroomCount={stats.classroomCount}
            collectedRevenue={stats.collectedRevenue}
            pendingRevenue={stats.pendingRevenue}
            formatCurrency={formatCurrency}
          />
        </>
      )}

      <Tabs defaultValue="attendance" className="space-y-6">
        <TabsList className="bg-muted/50 p-1">
          <TabsTrigger value="attendance" className="px-6">{t("adminAnalytics.tabs.attendance")}</TabsTrigger>
          <TabsTrigger value="grades" className="px-6">{t("adminAnalytics.tabs.grades")}</TabsTrigger>
          <TabsTrigger value="finances" className="px-6">{t("adminAnalytics.tabs.finances")}</TabsTrigger>
          <TabsTrigger value="ai" className="px-6">
            {t("adminAnalytics.tabs.ai")}
          </TabsTrigger>
        </TabsList>

        <TabsContent value="attendance" className="space-y-6 focus-visible:outline-none">
          <AnalyticsAttendanceTab data={attendanceTrend || []} />
        </TabsContent>

        <TabsContent value="grades" className="space-y-6 focus-visible:outline-none">
          <AnalyticsGradesTab
            gradesDistribution={gradesDistribution || []}
            subjectPerformance={subjectPerformance || []}
          />
        </TabsContent>

        <TabsContent value="finances" className="space-y-6 focus-visible:outline-none">
          {showStats && (
            <AnalyticsFinancesTab
              revenueData={revenueData || []}
              totalRevenue={stats.totalRevenue}
              collectedRevenue={stats.collectedRevenue}
              pendingRevenue={stats.pendingRevenue}
              formatCurrency={formatCurrency}
              formatCurrencyCompact={formatCurrencyCompact}
            />
          )}
        </TabsContent>

        <TabsContent value="ai" className="space-y-6 focus-visible:outline-none">
          <AnalyticsAITab />
        </TabsContent>
      </Tabs>
    </div>
  );
}
