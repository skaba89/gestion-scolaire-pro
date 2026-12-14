import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const service = vi.hoisted(() => ({
  getStudentEnrollment: vi.fn(), getStudentAllGradesDetailed: vi.fn(), getStudentAllAttendance: vi.fn(),
}));
vi.mock("@/features/parents/services/parentsService", () => ({ parentsService: service }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => path }) }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));

import { ParentChildOverview } from "../ParentChildOverview";
import { PaymentDue } from "../PaymentDue";

const kids = [
  { student_id: "s1", first_name: "Aissatou", last_name: "Diallo" },
  { student_id: "s2", first_name: "Ousmane", last_name: "Diallo" },
];
const grade = (id: string, score: number | null, date: string) => ({
  id, score, max_score: 20, assessments: { name: `Contrôle ${id}`, date, subjects: { name: `Matière ${id}` } },
});
const show = (childrenList = kids) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><ParentChildOverview childrenList={childrenList} tenantId="t1" /></MemoryRouter>
  </QueryClientProvider>,
);

beforeEach(() => {
  vi.clearAllMocks();
  service.getStudentEnrollment.mockResolvedValue({ classrooms: { name: "L1 Économie" } });
  service.getStudentAllAttendance.mockResolvedValue([{ status: "PRESENT" }, { status: "ABSENT" }]);
  service.getStudentAllGradesDetailed.mockImplementation(async (id: string) => id === "s1"
    ? [grade("a", 10, "2026-12-01"), grade("b", 14, "2026-12-10"), grade("c", null, "2026-12-11"), grade("d", 12, "2026-12-04"), grade("e", 8, "2026-11-01")]
    : []);
});

it("montre les trois dernières notes de l'enfant, la plus récente d'abord", async () => {
  show();
  await screen.findByText("Matière b");
  expect(screen.getAllByText(/^Matière/).map((e) => e.textContent)).toEqual(["Matière b", "Matière d", "Matière a"]);
  expect(await screen.findByText("L1 Économie")).toBeInTheDocument();
});

it("change d'enfant sans mélanger les données", async () => {
  show();
  await screen.findByText("Matière b");
  await userEvent.click(screen.getByRole("button", { name: "Ousmane" }));
  expect(screen.getByRole("heading", { name: "Ousmane Diallo" })).toBeInTheDocument();
  expect(await screen.findByText("parentDashboard.noRecentGrade")).toBeInTheDocument();
  expect(screen.queryByText("Matière b")).not.toBeInTheDocument();
  expect(screen.getByText("—")).toBeInTheDocument();
});

it("explique quoi faire quand aucun enfant n'est rattaché", () => {
  show([]);
  expect(screen.getByText(/parentPortal.grid.noneHint/)).toBeInTheDocument();
  expect(service.getStudentAllGradesDetailed).not.toHaveBeenCalled();
});

it("annonce l'échéance la plus proche, ou le retard", () => {
  const { rerender } = render(<MemoryRouter><PaymentDue total="300 000 FG" href="/f" invoices={[{ due_date: "2999-12-20" }, { due_date: "2999-11-05" }]} /></MemoryRouter>);
  expect(screen.getByText(/home.parent.toPayBefore .*5/)).toBeInTheDocument();
  rerender(<MemoryRouter><PaymentDue total="300 000 FG" href="/f" invoices={[{ due_date: "2020-01-02" }]} /></MemoryRouter>);
  expect(screen.getByText(/home.parent.lateSince/)).toBeInTheDocument();
});
