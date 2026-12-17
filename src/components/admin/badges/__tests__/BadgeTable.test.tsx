import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { BadgeTable } from "../BadgeTable";
import { cardToBadge, type CardBadge } from "@/features/students/utils/studentCards";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (k: string) => k }) }));

describe("BadgeTable", () => {
  it("affiche une carte élève sans date d'émission au lieu de planter", () => {
    // Forme réelle renvoyée par /school-life/student-cards/ : aucune date.
    const badge = cardToBadge({
      student_id: "s1", first_name: "Awa", last_name: "Camara",
      registration_number: "DEMO-0001", card_uid: "CARTE-DEMO-0001",
    }) as CardBadge;
    render(
      <BadgeTable badges={[badge]} onSelect={() => {}} onUpdateStatus={() => {}} onDelete={() => {}}
        statusLabels={{ ACTIVE: "Actif" }} statusColors={{ ACTIVE: "" }} />,
    );
    expect(screen.getByText("Awa Camara")).toBeInTheDocument();
    expect(screen.getByText("CARTE-DEMO-0001")).toBeInTheDocument();
  });
});

describe("BadgeTable — libellé de l'établissement", () => {
  it("affiche le libellé reçu (« Élève » par défaut) et « Matricule »", () => {
    const { rerender } = render(
      <BadgeTable badges={[]} onSelect={() => {}} onUpdateStatus={() => {}} onDelete={() => {}} statusLabels={{}} statusColors={{}} />,
    );
    expect(screen.getByRole("columnheader", { name: "Élève" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Matricule" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Étudiant/ })).toBeNull();
    rerender(
      <BadgeTable badges={[]} onSelect={() => {}} onUpdateStatus={() => {}} onDelete={() => {}} statusLabels={{}} statusColors={{}} studentLabel="Étudiant" />,
    );
    expect(screen.getByRole("columnheader", { name: "Étudiant" })).toBeInTheDocument();
  });
});
