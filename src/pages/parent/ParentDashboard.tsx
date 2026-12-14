import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { useCurrency } from "@/hooks/useCurrency";
import { ReminderSystem } from "@/components/reminders/ReminderSystem";
import { Calendar } from "lucide-react";
import { formatDistanceToNow } from "date-fns";
import { RecentAnnouncements } from "@/components/announcements/RecentAnnouncements";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { Badge } from "@/components/ui/badge";
import { TableSkeleton } from "@/components/ui/TableSkeleton";

import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { HomeSection } from "@/components/dashboard/home/HomeBlocks";
import { ParentChildOverview } from "@/components/parent/ParentChildOverview";
import { PaymentDue } from "@/components/parent/PaymentDue";
import { AnalyticsRecommendations } from "@/components/dashboard/parent/AnalyticsRecommendations";
import { recommendationEngine } from "@/utils/recommendationEngine";
import { useEffect, useState } from "react";

import { useParentData } from "@/features/parents/hooks/useParentData";
import { intlLocale, dateFnsLocale } from "@/lib/locale";

const ParentDashboard = () => {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const { formatCurrency } = useCurrency();
  const { getTenantUrl } = useTenantUrl();

  const {
    children,
    unpaidInvoices,
    upcomingEvents,
    notifications,
    attendanceAlerts,
    latestScans,
    totalUnpaid,
    isLoading: dataLoading,
    studentIds,
    queries,
  } = useParentData();

  // 9. Risk Scores & Recommendations
  const { data: riskScores, isLoading: riskLoading } = useQuery({
    queryKey: ['risk-scores', studentIds],
    queryFn: async () => {
      if (studentIds.length === 0) return [];
      const { data } = await apiClient.get('/parents/risk-scores/', {
        params: { student_ids: studentIds.join(',') },
      });
      return Array.isArray(data) ? data : [];
    },
    enabled: studentIds.length > 0,
  });

  const [recommendations, setRecommendations] = useState<any[]>([]);

  useEffect(() => {
    const loadRecommendations = async () => {
      if (!riskScores || riskScores.length === 0) return;

      const allRecs = [];
      for (const score of riskScores) {
        const recs = await recommendationEngine.generateParentRecommendations(
          score.student_id,
          score
        );
        allRecs.push(...recs);
      }

      setRecommendations(allRecs.sort((a, b) => b.priority - a.priority).slice(0, 5));
    };

    loadRecommendations();
  }, [riskScores]);

  const isLoading = dataLoading || riskLoading;
  const isError = queries.dashboard.isError;

  if (isLoading) {
    return <TableSkeleton columns={4} rows={10} />;
  }

  const hasNothing = notifications.length === 0 && attendanceAlerts.length === 0 && latestScans.length === 0;
  const dayOf = (value: string) => new Date(value).toLocaleDateString(intlLocale(), { weekday: "long", day: "numeric", month: "long" });
  const ago = (value: string) => formatDistanceToNow(new Date(value), { addSuffix: true, locale: dateFnsLocale() });

  return (
    <div className="space-y-8">
      {isError ? (
        <AnalyticsUnavailable onRetry={() => queries.dashboard.refetch()} />
      ) : (
        <ParentChildOverview
          childrenList={children}
          tenantId={tenant?.id || ""}
          payment={totalUnpaid > 0 && (
            <PaymentDue invoices={unpaidInvoices} total={formatCurrency(totalUnpaid)} href={getTenantUrl("/parent/invoices")} />
          )}
        />
      )}

      <RecentAnnouncements />

      {recommendations.length > 0 && <AnalyticsRecommendations recommendations={recommendations} />}

      {upcomingEvents.length > 0 && (
        <HomeSection title={t("parentDashboard.upcomingEvents")}>
          <ul className="space-y-2.5">
            {upcomingEvents.map((event: any) => (
              <li key={event.id} className="flex items-start gap-4 rounded-xl bg-muted p-4">
                <Calendar className="mt-0.5 h-5 w-5 shrink-0 text-accent" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="font-semibold">{event.title}</p>
                  <p className="text-sm text-muted-foreground first-letter:uppercase">{dayOf(event.start_date)}</p>
                  {event.description && <p className="mt-1 line-clamp-2 text-sm">{event.description}</p>}
                </div>
              </li>
            ))}
          </ul>
        </HomeSection>
      )}

      {!hasNothing && (
        <div className="grid gap-10 lg:grid-cols-2">
          {attendanceAlerts.length > 0 && (
            <HomeSection title={t("parentDashboard.recentAbsences")}>
              <ul>
                {attendanceAlerts.map((alert: any) => (
                  <li key={alert.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{alert.students?.first_name} {alert.students?.last_name}</p>
                      <p className="text-sm text-muted-foreground first-letter:uppercase">{dayOf(alert.date)}</p>
                    </div>
                    <Badge variant="outline" className={alert.status === "ABSENT" ? "text-destructive" : "text-warning"}>
                      {alert.status === "ABSENT" ? t("parentDashboard.absent") : t("parentDashboard.late")}
                    </Badge>
                  </li>
                ))}
              </ul>
            </HomeSection>
          )}

          {latestScans.length > 0 && (
            <HomeSection title={t("parentDashboard.lastBadgeScans")}>
              <ul className="max-h-80 overflow-y-auto">
                {latestScans.map((scan: any) => (
                  <li key={scan.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{scan.students?.first_name} {scan.students?.last_name}</p>
                      <p className="text-sm text-muted-foreground">
                        {scan.check_in_type === "ENTRY" ? t("parentDashboard.entry") : t("parentDashboard.exit")} · {ago(scan.checked_at)}
                      </p>
                    </div>
                    <Badge variant="outline">
                      {scan.check_in_type === "ENTRY" ? t("parentReportCards.atSchool") : t("parentReportCards.left")}
                    </Badge>
                  </li>
                ))}
              </ul>
            </HomeSection>
          )}

          {notifications.length > 0 && (
            <HomeSection title={t("parentDashboard.recentNotifications")}>
              <ul>
                {notifications.map((notif: any) => (
                  <li key={notif.id} className="border-b border-border py-3">
                    <p className="font-semibold">{notif.title}</p>
                    <p className="line-clamp-2 text-sm text-muted-foreground">{notif.message}</p>
                    <p className="mt-1 text-xs text-muted-foreground">{ago(notif.created_at)}</p>
                  </li>
                ))}
              </ul>
            </HomeSection>
          )}
        </div>
      )}

      <ReminderSystem />
    </div>
  );
};

export default ParentDashboard;
