import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const { get, auth } = vi.hoisted(() => ({ get: vi.fn(), auth: { roles: ["TENANT_ADMIN"], profile: { first_name: "Aminata" } } }));
vi.mock("@/api/client", () => ({ apiClient: { get } }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => auth }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1", name: "ULS", currency: "GNF" }, isLoading: false }) }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => `/uls${path}` }) }));
vi.mock("@/hooks/useEducationModules", () => ({ useEducationModules: () => ({ isPathEnabled: () => true }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ studentLabel: "étudiant", StudentsLabel: "Étudiants" }) }));
vi.mock("@/queries/academic-years", () => ({
  academicYearQueries: { all: () => ({ queryKey: ["years"], queryFn: async () => [{ name: "2026-2027", is_current: true }] }) },
}));
vi.mock("@/components/onboarding/OnboardingTour", () => ({ OnboardingTour: () => null }));
vi.mock("@/components/dashboard/AnalyticsReportButton", () => ({ AnalyticsReportButton: () => null }));
vi.mock("@/components/admin/security/SecurityAlerts", () => ({ SecurityAlerts: () => null }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));

import Dashboard from "../Dashboard";

const home = {
  finance: {
    invoiced: 1000, collected: 250, outstanding: 750, overdueCount: 2, overdueAmount: 300, overdueDays: 30,
    collectedByMonth: [{ month: "2026-11", amount: 100 }, { month: "2026-12", amount: 150 }],
  },
  attendanceToday: 91.2,
  classesWithoutRollCall: ["A", "B", "C", "D", "E"].map((name) => ({ id: name, name })),
  classesToWatch: [{ id: "c1", name: "L2 Droit", students: 58, attendanceRate: 74, average: null }],
};

function show(body: unknown, admissions: unknown = { SUBMITTED: 3, UNDER_REVIEW: 1, REJECTED: 9 }) {
  get.mockImplementation((url: string) => {
    if (url === "/analytics/home/") return body ? Promise.resolve({ data: body }) : Promise.reject(new Error("503"));
    if (url === "/analytics/academic-kpis/") return Promise.resolve({ data: { totalStudents: 1248 } });
    if (url === "/admissions/stats/") return admissions ? Promise.resolve({ data: admissions }) : Promise.reject(new Error("403"));
    throw new Error(url);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><Dashboard /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => { vi.clearAllMocks(); auth.roles = ["TENANT_ADMIN"]; });

it("présente ce qui attend une action, avec un lien vers la bonne page", async () => {
  show(home);
  const todo = within((await screen.findByRole("heading", { name: "home.admin.todo" })).closest("section")!);
  expect(todo.getAllByRole("listitem").map((li) => li.querySelector("span")?.textContent)).toEqual(["4", "5", "2"]);
  expect(todo.getByText("home.admin.andOthers A, B, C, D|1")).toBeInTheDocument();
  expect(todo.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(
    ["/uls/admin/admissions", "/uls/admin/live-attendance", "/uls/admin/finances"]);
});

it("ne propose pas à un comptable les actions hors de ses droits", async () => {
  auth.roles = ["ACCOUNTANT"];
  show(home, null);
  const todo = within((await screen.findByRole("heading", { name: "home.admin.todo" })).closest("section")!);
  expect(todo.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/uls/admin/finances"]);
  expect(get).not.toHaveBeenCalledWith("/admissions/stats/");
  expect(screen.queryByText(/home.admin.addStudent/)).not.toBeInTheDocument();
});

it("affiche « — » pour une présence non mesurée et une moyenne absente, jamais 0", async () => {
  show({ ...home, attendanceToday: null, classesWithoutRollCall: null });
  expect(await screen.findByText("home.admin.noRollCallYet")).toBeInTheDocument();
  const row = screen.getByRole("rowheader", { name: "L2 Droit" }).closest("tr")!;
  expect(within(row).getAllByRole("cell").at(-1)).toHaveTextContent("—");
  expect(screen.queryByText("home.admin.rollCall")).not.toBeInTheDocument();
});

it("annonce l'indisponibilité au lieu d'un tableau vide", async () => {
  show(null);
  expect(await screen.findByText("dashboard.analyticsUnavailable.title")).toBeInTheDocument();
  expect(screen.queryByText("home.admin.nothingToDo")).not.toBeInTheDocument();
});
