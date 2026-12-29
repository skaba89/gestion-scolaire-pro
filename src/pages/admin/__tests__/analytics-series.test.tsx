import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import Analytics from "../Analytics";

const tenant = vi.hoisted(() => ({ id: "demo" }));
const get = vi.hoisted(() => vi.fn());
vi.mock("@/api/client", () => ({ apiClient: { get } }));
vi.mock("@/queries/admin", () => ({
  adminQueries: { analyticsKPIs: () => ({ queryKey: ["kpis"], queryFn: async () => ({
    totalStudents: 0, teacherCount: 0, classroomCount: 0, attendanceRate: 0,
    avgGrade: 0, collectionRate: 0, totalRevenue: 0, collectedRevenue: 0, pendingRevenue: 0,
  }) }) },
}));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant }) }));
vi.mock("@/hooks/useCurrency", () => ({ useCurrency: () => ({ formatCurrency: String }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({}) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/components/ui/tabs", () => ({
  Tabs: "div", TabsList: "div", TabsContent: "div", TabsTrigger: "span",
}));
vi.mock("@/components/admin/analytics/AnalyticsHeader", () => ({ AnalyticsHeader: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsAITab", () => ({ AnalyticsAITab: () => null }));
vi.mock("@/components/admin/analytics/AnalyticsKPIs", () => ({ AnalyticsKPIs: () => "KPIs" }));
vi.mock("@/components/admin/analytics/AnalyticsSecondaryStats", () => ({ AnalyticsSecondaryStats: () => null }));

afterEach(() => { cleanup(); get.mockReset(); tenant.id = "demo"; });

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  render(<QueryClientProvider client={client}><Analytics /></QueryClientProvider>);
  return client;
}

const empty = (url: string) => url.endsWith("academic-stats/") ? { bySubject: [] } : [];

describe("Analytics series", () => {
  it.each([
    ["attendance-trend", 3],
    ["grades-distribution", 3],
    ["academic-stats", 3],
    ["revenue-trend", 4],
  ] as const)("distinguishes malformed %s from an empty series and retries", async (path, count) => {
    let invalid = true;
    get.mockImplementation(async (url: string) => ({
      data: invalid && url.endsWith(path + "/") ? {} : empty(url),
    }));
    const client = mount();
    await waitFor(() => expect(client.isFetching()).toBe(0));
    const alert = await screen.findByRole("alert");
    expect(screen.getAllByText("adminAnalytics.noData")).toHaveLength(count);
    invalid = false;
    fireEvent.click(alert.querySelector("button")!);
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getAllByText("adminAnalytics.noData")).toHaveLength(5);
    expect(get).toHaveBeenCalledTimes(5);
  });

  it("does not show empty charts while pending or after a network error", async () => {
    let reject!: (error: Error) => void;
    const pending = new Promise((_, fail) => { reject = fail; });
    get.mockReturnValue(pending);
    mount();
    const before = screen.queryAllByText("adminAnalytics.noData").length;
    reject(new Error("Service unavailable"));
    await screen.findByRole("alert");
    expect(screen.queryAllByText("adminAnalytics.noData")).toHaveLength(0);
    expect(before).toBe(0);
  });
});

it("accepts measured zeros in all four server payloads", async () => {
  const values: Record<string, unknown> = {
    "/analytics/attendance-trend/": [{ date: "2026-01-01", taux: 0, présents: 0, absents: 2 }],
    "/analytics/grades-distribution/": [{ range: "0-5", count: 0 }],
    "/analytics/academic-stats/": { bySubject: [{ subject_name: "Test", average_grade: 0 }] },
    "/analytics/revenue-trend/": [{ period: "2026-01", revenue: 0 }],
  };
  get.mockImplementation(async (url: string) => ({ data: values[url] }));
  const client = mount();
  await waitFor(() => expect(client.isFetching()).toBe(0));
  await screen.findByText("adminAnalytics.finances.revenue");
  expect(client.getQueryCache().getAll().map(q => q.state.status)).toEqual(Array(5).fill("success"));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryAllByText("adminAnalytics.noData")).toHaveLength(0);
});

it("does not request series or wait forever without a tenant", () => {
  tenant.id = "";
  mount();
  expect(screen.getByRole("alert")).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
  expect(get).not.toHaveBeenCalled();
});
