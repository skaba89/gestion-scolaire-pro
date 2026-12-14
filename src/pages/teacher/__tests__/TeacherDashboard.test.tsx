import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const data = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/features/staff/hooks/useStaff", () => ({ useTeacherData: () => data.value }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ profile: { first_name: "Lamine" } }) }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => `/uls${path}` }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ StudentLabel: "Étudiant", StudentsLabel: "Étudiants" }) }));
vi.mock("@/components/announcements/RecentAnnouncements", () => ({ RecentAnnouncements: () => null }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));

import TeacherDashboard from "../TeacherDashboard";

const lesson = (id: string, roll_call: string) => ({
  id, class_id: `c-${id}`, start_time: "08:00", end_time: "10:00", subject: `Cours ${id}`, class_name: "L1", room: "B12", roll_call,
});
const base = { lessonsToday: [], assessmentsToGrade: [], studentsToFollow: [], isLoading: false, isError: false, refetch: vi.fn() };
const show = () => render(<MemoryRouter><TeacherDashboard /></MemoryRouter>);

beforeEach(() => { data.value = { ...base }; });

it("ne propose « Faire l'appel » que pour un cours commencé et sans appel", () => {
  data.value = { ...base, lessonsToday: [lesson("1", "done"), lesson("2", "to_call"), lesson("3", "upcoming")] };
  show();
  expect(screen.getByRole("link", { name: "home.teacher.takeRollCall" })).toHaveAttribute("href", "/uls/teacher/attendance?class=c-2");
  expect(screen.getByText("home.teacher.rollCallDone")).toBeInTheDocument();
  expect(screen.getByText("home.teacher.upcoming")).toBeInTheDocument();
});

it("liste les copies à noter et les étudiants à suivre", () => {
  data.value = {
    ...base,
    assessmentsToGrade: [{ id: "a", name: "Contrôle 2", class_name: "L1", graded: 18, expected: 60 }],
    studentsToFollow: [{ id: "s", first_name: "Mamadou", last_name: "Camara", absences: 5, average: null }],
  };
  show();
  expect(screen.getByRole("cell", { name: "18 / 60" })).toBeInTheDocument();
  const row = screen.getByRole("rowheader", { name: "Mamadou Camara" }).closest("tr")!;
  expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["5", "—"]);
});

it("signale une panne au lieu d'annoncer une journée sans cours", () => {
  data.value = { ...base, isError: true };
  show();
  expect(screen.getByRole("alert")).toBeInTheDocument();
  expect(screen.queryByText("teacherPortal.today.none")).not.toBeInTheDocument();
});
