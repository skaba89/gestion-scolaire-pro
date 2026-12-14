import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const data = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock("@/features/students/hooks/useStudentData", () => ({ useStudentData: () => data.value }));
vi.mock("@/hooks/useTenantUrl", () => ({ useTenantUrl: () => ({ getTenantUrl: (path: string) => `/uls${path}` }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ StudentLabel: "Étudiant" }) }));
vi.mock("@/components/student/StudentDigitalBadge", () => ({ StudentDigitalBadge: () => null }));
vi.mock("@/components/student/StudentGradeTrend", () => ({ StudentGradeTrend: () => null }));
vi.mock("@/components/reminders/ReminderSystem", () => ({ ReminderSystem: () => null }));
vi.mock("@/components/collaboration/SharedNotes", () => ({ SharedNotes: () => null }));
vi.mock("@/components/collaboration/CollaborativeTools", () => ({ CollaborativeTools: () => null }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));

import StudentDashboard from "../StudentDashboard";

const figure = (label: string) => screen.getByText(label).parentElement!.querySelector("dd")!.textContent;
const show = () => render(<MemoryRouter><StudentDashboard /></MemoryRouter>);
const query = (error: unknown = null) => ({ dashboard: { isError: !!error, error, refetch: vi.fn() } });

beforeEach(() => {
  data.value = {
    student: { id: "s", first_name: "Aissatou" }, enrollment: { class_name: "L1" }, grades: [], homework: [], schedule: [],
    checkInHistory: [], summary: { average: null, attendanceRate: null, absences: 0 }, isLoading: false, queries: query(),
  };
});

it("affiche « — » sans note ni appel, jamais 0", () => {
  show();
  expect(figure("home.average")).toBe("—");
  expect(figure("home.attendance")).toBe("—");
});

it("reprend la moyenne du serveur et nomme la matière et l'enseignant du cours du jour", () => {
  data.value = {
    ...data.value, summary: { average: 9, attendanceRate: 82, absences: 5 },
    grades: [{ id: "g", score: 19, created_at: "2026-12-12T10:00:00", assessments: { name: "Contrôle 1", max_score: 20, subjects: { name: "Droit" } } }],
    schedule: [
      { id: "1", day_of_week: new Date().getDay(), start_time: "08:00:00", end_time: "10:00:00", room: "B12", subject_name: "Statistiques", teacher_first: "Lamine", teacher_last: "Cisse" },
      { id: "2", day_of_week: (new Date().getDay() + 1) % 7, start_time: "08:00:00", end_time: "10:00:00", room: null, subject_name: "Demain", teacher_first: null, teacher_last: null },
    ],
  };
  show();
  expect(figure("home.average")).toBe("9 / 20");
  expect(screen.getByText("home.student.absences 5")).toBeInTheDocument();
  expect(screen.getByText("Statistiques")).toBeInTheDocument();
  expect(screen.getByText("Lamine Cisse, home.student.room B12")).toBeInTheDocument();
  expect(screen.queryByText("Demain")).not.toBeInTheDocument();
});

it("distingue une panne d'un compte sans fiche", () => {
  data.value = { ...data.value, student: null, queries: query({ response: { status: 500 } }) };
  const { unmount } = show();
  expect(screen.getByRole("alert")).toBeInTheDocument();
  unmount();
  data.value = { ...data.value, queries: query({ response: { status: 404 } }) };
  show();
  expect(screen.getByText("studentPortal.dashboard.noProfile étudiant")).toBeInTheDocument();
});
