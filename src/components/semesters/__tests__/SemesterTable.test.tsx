/**
 * V2-021 (2026-12-22) : la colonne « Année » des semestres était vide. L'API ne renvoie
 * que academic_year_id ; le tableau retrouve le nom dans les années de l'établissement.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-i18next")>()),
  useTranslation: () => ({ t: (key: string, fallback?: string) => fallback ?? key }),
}));

import { SemesterTable } from "@/components/semesters/SemesterTable";
import type { Semester } from "@/queries/semesters";

const semester = (over: Partial<Semester>): Semester => ({
  id: "s1", academic_year_id: "y1", name: "Semestre 1", number: 1,
  start_date: "2026-09-15", end_date: "2027-01-31", is_active: true,
  credits_required_to_advance: null, ...over,
} as Semester);

const props = {
  searchTerm: "", onSearchChange: vi.fn(), onEdit: vi.fn(), onDelete: vi.fn(),
  currentPage: 1, onPageChange: vi.fn(), pageSize: 10, onPageSizeChange: vi.fn(),
};

describe("SemesterTable — colonne Année", () => {
  it("affiche le nom de l'année à partir de academic_year_id", () => {
    render(<SemesterTable {...props} semesters={[semester({})]}
      academicYears={[{ id: "y0", name: "2025-2026" }, { id: "y1", name: "2026-2027" }]} />);
    expect(screen.getByText("2026-2027")).toBeInTheDocument();
    expect(screen.queryByText("2025-2026")).not.toBeInTheDocument();
  });

  it("garde l'objet imbriqué s'il est fourni et affiche « — » si l'année est inconnue", () => {
    render(<SemesterTable {...props} academicYears={[]} semesters={[
      semester({ id: "a", academic_year: { name: "Imbriquée" } }),
      semester({ id: "b", name: "Semestre 2", number: 2, academic_year_id: "inconnue" }),
    ]} />);
    expect(screen.getByText("Imbriquée")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});
