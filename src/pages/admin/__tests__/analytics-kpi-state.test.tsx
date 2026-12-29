import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import Analytics from "../Analytics";

const state = vi.hoisted(() => ({ data: undefined as unknown, isError: false, isLoading: false }));
vi.mock("@tanstack/react-query", () => ({
  useQuery: ({ queryKey }: { queryKey: string[] }) => queryKey[0] === "kpis" ? state : { data: [] },
}));
vi.mock("@/queries/admin", () => ({ adminQueries: { analyticsKPIs: () => ({ queryKey: ["kpis"] }) } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "demo" } }) }));
vi.mock("@/hooks/useCurrency", () => ({ useCurrency: () => ({}) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({}) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/api/client", () => ({ apiClient: {} }));
vi.mock("@/lib/locale", () => ({ dateFnsLocale: {} }));
vi.mock("@/components/ui/tabs", () => ({
  Tabs: "div", TabsList: "div", TabsContent: "div", TabsTrigger: "span",
}));
vi.mock("@/components/analytics/AnalyticsUnavailable", () => ({ AnalyticsUnavailable: () => "unavailable" }));
vi.mock("@/components/admin/analytics/AnalyticsHeader", () => ({ AnalyticsHeader: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsAttendanceTab", () => ({ AnalyticsAttendanceTab: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsGradesTab", () => ({ AnalyticsGradesTab: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsAITab", () => ({ AnalyticsAITab: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsKPIs", () => ({ AnalyticsKPIs: () => "KPIs" }));
vi.mock("@/components/admin/analytics/AnalyticsSecondaryStats", () => ({ AnalyticsSecondaryStats: () => "SecondaryStats" }));
vi.mock("@/components/admin/analytics/AnalyticsFinancesTab", () => ({ AnalyticsFinancesTab: () => "FinancesTab" }));

const zero = {
  totalStudents: 0, teacherCount: 0, classroomCount: 0, attendanceRate: 0, avgGrade: 0,
  collectionRate: 0, totalRevenue: 0, collectedRevenue: 0, pendingRevenue: 0,
};

describe("Analytics KPI state", () => {
  it.each([
    [undefined, true, false, false, true],
    [zero, true, false, false, true],
    [undefined, false, true, false, false],
    [{ ...zero, teacherCount: null }, false, false, false, true],
    [zero, false, false, true, false],
  ] as const)("data=%j error=%s loading=%s", (data, isError, isLoading, visible, alert) => {
    Object.assign(state, { data, isError, isLoading });
    const html = renderToStaticMarkup(<Analytics />);
    for (const section of ["KPIs", "SecondaryStats", "FinancesTab"]) {
      expect(html.includes(section)).toBe(visible);
    }
    expect(html.includes("unavailable")).toBe(alert);
  });
});
