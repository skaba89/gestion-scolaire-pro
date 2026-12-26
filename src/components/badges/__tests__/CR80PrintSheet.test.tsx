import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));
vi.mock("qrcode.react", () => ({
  QRCodeSVG: ({ value }: { value: string }) => <svg data-testid="qr" data-value={value} />,
}));

import CR80PrintSheet, { type PrintableCard } from "../CR80PrintSheet";

// Données fictives uniquement.
const cards: PrintableCard[] = Array.from({ length: 12 }, (_, i) => ({
  id: `s${i}`,
  firstName: `Prénom${i}`,
  lastName: `Fictif${i}`,
  registrationNumber: `REG-${i}`,
  classroomName: "6e A",
  cardUid: `SF-FICTIF${String(i).padStart(14, "0")}`,
}));

function sheet(props: Partial<Parameters<typeof CR80PrintSheet>[0]> = {}) {
  return render(
    <CR80PrintSheet cards={cards} format="a4" orientation="landscape" duplex={false}
      tenantName="École fictive" academicYear="2026-2027" validUntil="30/06/2027" {...props} />,
  );
}

describe("CR80PrintSheet (P15-L4)", () => {
  it("planche A4 : 12 cartes paysage sur 2 pages, avec repères de coupe", () => {
    sheet();
    expect(screen.getAllByTestId("cr80-page")).toHaveLength(2);
    expect(screen.getAllByTestId("cr80-recto")).toHaveLength(12);
    // (3 colonnes + 6 rangées) × 2 côtés × 2 pages
    expect(screen.getAllByTestId("cut-mark")).toHaveLength(36);
    expect(screen.getByTestId("cr80-sheet").querySelector("style")?.textContent).toContain("A4 portrait");
  });

  it("le QR porte le code de carte révocable, jamais le matricule", () => {
    sheet({ cards: cards.slice(0, 1) });
    const qr = screen.getByTestId("qr");
    expect(qr.getAttribute("data-value")).toBe(cards[0].cardUid);
    expect(qr.getAttribute("data-value")).not.toBe(cards[0].registrationNumber);
  });

  it("recto verso : une page verso par page recto, avec la date de validité", () => {
    sheet({ duplex: true });
    const faces = screen.getAllByTestId("cr80-page").map((p) => p.getAttribute("data-face"));
    expect(faces).toEqual(["recto", "verso", "recto", "verso"]);
    expect(screen.getAllByTestId("cr80-verso")).toHaveLength(12);
    expect(screen.getAllByText("badges.print.validUntil 30/06/2027").length).toBe(12);
  });

  it("imprimante PVC : une carte par page aux cotes CR80, sans repère de coupe", () => {
    sheet({ format: "pvc", duplex: true, cards: cards.slice(0, 3) });
    expect(screen.getAllByTestId("cr80-page")).toHaveLength(6);
    expect(screen.queryAllByTestId("cut-mark")).toHaveLength(0);
    expect(screen.getByTestId("cr80-sheet").querySelector("style")?.textContent).toContain("85.6mm 53.98mm");
  });

  it("portrait : 9 cartes par planche et page aux cotes portrait en PVC", () => {
    sheet({ orientation: "portrait" });
    expect(screen.getAllByTestId("cr80-page")).toHaveLength(2);
    const { container } = render(
      <CR80PrintSheet cards={cards.slice(0, 1)} format="pvc" orientation="portrait" duplex={false} tenantName="X" />,
    );
    expect(container.querySelector("style")?.textContent).toContain("53.98mm 85.6mm");
  });

  it("sans photo, affiche les initiales", () => {
    sheet({ cards: cards.slice(0, 1) });
    expect(screen.getByTestId("cr80-initials").textContent).toBe("PF");
  });
});
