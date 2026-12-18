import { beforeAll, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { EnrollmentManager } from "@/components/enrollments/EnrollmentManager";

/**
 * Liste « Inscrits » virtualisée (recette RC4, 18-12) : au-delà d'une fenêtre
 * (~17 lignes), les élèves suivants n'étaient jamais atteignables, faute de
 * hauteur réservée pour les lignes non dessinées.
 */

const ROW = 50;
// Fenêtre simulée : jsdom ne mesure aucun layout. On reproduit ce que fait le
// navigateur (320 px visibles + 10 lignes de marge ≈ 17 lignes dessinées).
let windowStart = 0;
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count }: { count: number }) => {
    const end = Math.min(count, windowStart + 17);
    const items = Array.from({ length: Math.max(0, end - windowStart) }, (_, i) => {
      const index = windowStart + i;
      return { index, key: index, start: index * ROW, end: (index + 1) * ROW, size: ROW, lane: 0 };
    });
    return { getVirtualItems: () => items, getTotalSize: () => count * ROW, measureElement: () => undefined };
  },
}));

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ tenant: { id: "t1" } }) }));
vi.mock("@/hooks/useStudentLabel", () => ({
  useStudentLabel: () => ({ getLabel: () => "élèves", studentLabel: "élève", studentsLabel: "élèves", StudentLabel: "Élève", StudentsLabel: "Élèves" }),
}));
vi.mock("@/queries/academic-years", () => ({ academicYearQueries: { all: () => ({ queryKey: ["years"] }) } }));
vi.mock("@/queries/classrooms", () => ({ classroomQueries: { all: () => ({ queryKey: ["classes"] }) } }));
vi.mock("@tanstack/react-query", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-query")>()),
  useQuery: ({ queryKey }: { queryKey: string[] }) => ({
    data: queryKey[0] === "years"
      ? [{ id: "y1", name: "2024-2025", is_current: true }]
      : [{ id: "c1", name: "L1 Économie", academic_year_id: "y1" }],
  }),
}));
vi.mock("@/hooks/queries/useStudents", () => ({ useStudents: () => ({ students: [] }) }));

const enrollments = Array.from({ length: 30 }, (_, i) => ({
  id: `e${i}`, student_id: `s${i}`, class_id: "c1", status: "ACTIVE",
  student: { id: `s${i}`, first_name: "Élève", last_name: `N${i}`, registration_number: `MAT-${i}` },
}));
vi.mock("@/hooks/queries/useEnrollments", () => ({
  useEnrollments: (_t: string, _y?: string, classId?: string) => ({
    enrollments: classId === "c1" ? enrollments : [],
    enrollStudents: vi.fn(), removeEnrollment: vi.fn(), transferEnrollment: vi.fn(),
    isTransferring: false, isLoading: false,
  }),
}));

// Select natif : on choisit la classe sans dépendre du portail Radix.
vi.mock("@/components/ui/select", () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (v: string) => void; children: ReactNode }) => (
    <select data-testid="select" value={value} onChange={(e) => onValueChange(e.target.value)}>
      <option value="" />
      {children}
    </select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: ReactNode }) => <option value={value}>{children}</option>,
}));

beforeAll(() => {
  Element.prototype.scrollIntoView ??= () => undefined;
});

function openClass() {
  render(<EnrollmentManager />);
  const selects = screen.getAllByTestId("select");
  fireEvent.change(selects[selects.length - 1], { target: { value: "c1" } });
}

describe("EnrollmentManager — liste des inscrits virtualisée", () => {
  it("réserve la hauteur des lignes non dessinées pour pouvoir défiler jusqu'au dernier élève", () => {
    windowStart = 0;
    openClass();
    expect(screen.getByText("MAT-0")).toBeInTheDocument();
    expect(screen.queryByText("MAT-29")).not.toBeInTheDocument();
    const spacer = document.querySelector<HTMLElement>('[data-testid="enrolled-spacer-bottom"] td');
    expect(spacer?.style.height).toBe(`${(30 - 17) * ROW}px`);
  });

  it("garde la hauteur des lignes déjà passées quand la fenêtre descend", () => {
    windowStart = 13;
    openClass();
    expect(screen.getByText("MAT-29")).toBeInTheDocument();
    const top = document.querySelector<HTMLElement>('[data-testid="enrolled-spacer-top"] td');
    expect(top?.style.height).toBe(`${13 * ROW}px`);
    expect(document.querySelector('[data-testid="enrolled-spacer-bottom"]')).toBeNull();
  });
});
