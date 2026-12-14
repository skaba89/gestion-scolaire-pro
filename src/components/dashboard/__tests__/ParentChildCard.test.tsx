import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: { get } }));
vi.mock("react-router-dom", () => ({ Link: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => path }) }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: { count?: number }) => (o?.count === undefined ? key : `${key}:${o.count}`) }),
}));

import { ParentChildCard } from "../ParentChildCard";

const student = { id: "s1", first_name: "Awa", last_name: "Bah", registration_number: null, photo_url: null };
const grade = (score: number, max: number) => ({ id: `${score}`, score, max_score: max, assessments: { subjects: { name: "Maths" } } });

function setup(grades: unknown[], attendance: unknown[]) {
  get.mockImplementation((url: string) => {
    if (url === "/parents/grades/") return Promise.resolve({ data: { items: grades, page: 1, pages: 1 } });
    if (url === "/attendance/") return Promise.resolve({ data: { items: attendance, total: attendance.length } });
    return Promise.reject({ response: { status: 404 } });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><ParentChildCard student={student} tenantId="t1" /></QueryClientProvider>);
}

beforeEach(() => vi.clearAllMocks());

it("affiche la moyenne sur 20 et le taux de présence réels", async () => {
  setup([grade(15, 20), grade(5, 10)], ["PRESENT", "PRESENT", "PRESENT", "ABSENT"].map((status) => ({ status })));
  expect(await screen.findByText("12.5/20")).toBeInTheDocument();
  expect(screen.getByText("parentPortal.childCard.assessments:2")).toBeInTheDocument();
  expect(await screen.findByText("75%")).toBeInTheDocument();
  expect(screen.getByText("parentPortal.childCard.absentCount:1")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/attendance/", { params: { student_id: "s1", limit: 500 } });
  expect(get.mock.calls.some(([url]) => url === "/enrollments/")).toBe(false);
});

it("un élève à 0 de moyenne n'est pas présenté comme sans note", async () => {
  setup([grade(0, 20)], [{ status: "ABSENT" }]);
  expect(await screen.findByText("0.0/20")).toBeInTheDocument();
  expect(await screen.findByText("0%")).toBeInTheDocument();
});

it("sans note ni pointage, n'invente aucun chiffre", async () => {
  setup([], []);
  expect(await screen.findAllByText("—")).toHaveLength(2);
  expect(screen.queryByText("100%")).not.toBeInTheDocument();
});
