import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { BadgeTable } from "../BadgeTable";
import { BadgeDetailDialog } from "../BadgeDetailDialog";
import { BadgeRenderer } from "@/components/badges/BadgeTemplates";
import { cardToBadge, type CardBadge } from "@/features/students/utils/studentCards";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (k: string) => k }) }));

// Forme réelle renvoyée par /school-life/student-cards/ (photo relative d'upload + classe).
const badge = cardToBadge({
  student_id: "s1", first_name: "Awa", last_name: "Camara", registration_number: "M-1",
  photo_url: "/uploads/students/s1.jpg", card_uid: "SF-ABC", classroom_name: "6e B", level_name: "Sixième",
}) as CardBadge;

afterEach(() => { delete (window as any).__SCHOOLFLOW_CONFIG__; });

describe("badges : photo et classe de l'élève", () => {
  it("le tableau affiche la photo (URL d'upload résolue) et la classe", () => {
    (window as any).__SCHOOLFLOW_CONFIG__ = { API_URL: "https://api.exemple.org" };
    render(
      <BadgeTable badges={[badge]} onSelect={() => {}} onUpdateStatus={() => {}} onDelete={() => {}}
        statusLabels={{ ACTIVE: "Actif" }} statusColors={{ ACTIVE: "" }} />,
    );
    expect(screen.getByRole("img", { name: "Awa Camara" })).toHaveAttribute("src", "https://api.exemple.org/uploads/students/s1.jpg");
    expect(screen.getByText("6e B")).toBeInTheDocument();
    expect(screen.getByText("Sixième")).toBeInTheDocument();
  });

  it("le détail affiche la photo, la classe et le niveau", () => {
    render(
      <BadgeDetailDialog badge={badge} onClose={() => {}} onUpdateStatus={() => {}} onDelete={() => {}}
        onDownload={() => {}} statusLabels={{ ACTIVE: "Actif" }} statusColors={{ ACTIVE: "" }} />,
    );
    expect(screen.getByRole("img", { name: "Awa Camara" })).toHaveAttribute("src", "/uploads/students/s1.jpg");
    expect(screen.getByText("6e B")).toBeInTheDocument();
    expect(screen.getByText("Sixième")).toBeInTheDocument();
  });

  it("la carte imprimée porte la photo et la classe", () => {
    render(
      <BadgeRenderer templateId="standard"
        student={{ first_name: "Awa", last_name: "Camara", photo_url: badge.student.photo_url ?? null,
                   registration_number: "M-1", classroomName: badge.classroomName, levelName: badge.levelName }}
        badge={{ badge_code: badge.badge_code, qr_code_data: badge.qr_code_data }}
        tenant={{ name: "École Test" }} academicYear="2026-2027" />,
    );
    expect(screen.getByRole("img", { name: "Student" })).toHaveAttribute("src", "/uploads/students/s1.jpg");
    expect(screen.getByText(/6e B/)).toBeInTheDocument();
  });

  it("sans inscription active : le tableau affiche un tiret, pas de classe inventée", () => {
    const sans = cardToBadge({ student_id: "s2", first_name: "Binta", last_name: "Diallo", registration_number: null,
      card_uid: "SF-DEF", classroom_name: null, level_name: null }) as CardBadge;
    render(
      <BadgeTable badges={[sans]} onSelect={() => {}} onUpdateStatus={() => {}} onDelete={() => {}}
        statusLabels={{ ACTIVE: "Actif" }} statusColors={{ ACTIVE: "" }} />,
    );
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getAllByText("-").length).toBeGreaterThanOrEqual(2);
  });
});
