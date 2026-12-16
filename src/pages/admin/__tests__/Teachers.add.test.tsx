import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const addStaff = vi.fn().mockResolvedValue(undefined);

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (k: string) => k }) }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
vi.mock("@/queries/subjects", () => ({ useSubjects: () => ({ data: [] }) }));
vi.mock("@/queries/classrooms", () => ({ classroomQueries: { all: () => ({ queryKey: ["classrooms"], queryFn: async () => [] }) } }));
vi.mock("@/features/staff/hooks/useStaff", () => ({
  useStaff: () => ({ staff: [], totalCount: 0, isLoading: false, addStaff, isAdding: false, removeStaffRole: vi.fn(), isRemoving: false }),
  useTeacherSchedule: () => ({ schedule: [] }),
}));
vi.mock("@/components/admin/teachers/TeacherTable", () => ({ TeacherTable: () => null }));
vi.mock("@/components/teachers/TeacherAssignmentsDialog", () => ({ default: () => null }));
vi.mock("@/components/teachers/TeacherStats", () => ({ TeacherStats: () => null }));
vi.mock("@/components/teachers/TeacherViewDialog", () => ({ TeacherViewDialog: () => null }));
vi.mock("@/components/teachers/TeacherDeleteDialog", () => ({ TeacherDeleteDialog: () => null }));

import TeachersPage from "../Teachers";

describe("Ajout d'un professeur (V27)", () => {
  beforeEach(() => addStaff.mockClear());

  it("envoie prénom et nom au format de l'API (first_name / last_name)", async () => {
    render(<QueryClientProvider client={new QueryClient()}><TeachersPage /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "teachingAdmin.ajouterUnProfesseur" }));
    fireEvent.change(screen.getByPlaceholderText("teachingAdmin.professeurEmailCom"), { target: { value: " prof@ecole.example " } });
    fireEvent.change(screen.getByPlaceholderText("teachingAdmin.prenom"), { target: { value: "Ibrahima " } });
    fireEvent.change(screen.getByPlaceholderText("teachingAdmin.nom"), { target: { value: "Camara" } });
    fireEvent.click(screen.getByRole("button", { name: "teachingAdmin.ajouterLeProfesseur" }));

    await waitFor(() => expect(addStaff).toHaveBeenCalledTimes(1));
    expect(addStaff).toHaveBeenCalledWith({
      email: "prof@ecole.example", first_name: "Ibrahima", last_name: "Camara", phone: undefined, role: "TEACHER",
    });
  });

  it("n'envoie rien tant que prénom et nom sont vides", () => {
    render(<QueryClientProvider client={new QueryClient()}><TeachersPage /></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "teachingAdmin.ajouterUnProfesseur" }));
    fireEvent.change(screen.getByPlaceholderText("teachingAdmin.professeurEmailCom"), { target: { value: "prof@ecole.example" } });
    expect(screen.getByRole("button", { name: "teachingAdmin.ajouterLeProfesseur" })).toBeDisabled();
    expect(addStaff).not.toHaveBeenCalled();
  });
});
