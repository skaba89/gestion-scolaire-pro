import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

const query = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/features/departments/hooks/useDepartment", () => ({ useDepartmentDashboard: () => query.value }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => `/uls${path}` }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ StudentsLabel: "Étudiants" }) }));
vi.mock("@/components/dashboard/DepartmentDashboardCharts", () => ({ DepartmentDashboardCharts: () => null }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import DepartmentDashboard from "../DepartmentDashboard";

const show = (attendanceRate: number | null, upcomingExams = 0) => {
  query.value = {
    isLoading: false, isError: false, refetch: vi.fn(),
    data: {
      department: { id: "d", name: "Économie" }, recent_activities: [],
      stats: { totalStudents: 1, totalTeachers: 1, totalSubjects: 1, attendanceRate, upcomingExams, pendingGrades: 0 },
    },
  };
  render(<MemoryRouter><DepartmentDashboard /></MemoryRouter>);
};

it("sans appel enregistré, n'affiche ni 0 % ni alerte d'assiduité", () => {
  show(null);
  expect(screen.getByText("home.department.noRollCall")).toBeInTheDocument();
  expect(screen.getByText("—")).toBeInTheDocument();
  expect(screen.queryByText("departmentPortal.dashboard.lowAttendance")).not.toBeInTheDocument();
});

it("signale une assiduité réellement nulle et les examens à venir", () => {
  show(0, 2);
  expect(screen.getByText("departmentPortal.dashboard.lowAttendance")).toBeInTheDocument();
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/uls/department/attendance", "/uls/department/exams"]);
});

it("annonce une panne au lieu de « aucun département »", () => {
  query.value = { isLoading: false, isError: true, error: { response: { status: 500 } }, refetch: vi.fn() };
  render(<MemoryRouter><DepartmentDashboard /></MemoryRouter>);
  expect(screen.getByRole("alert")).toBeInTheDocument();
});
