import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1", name: "École fictive", settings: {} } }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ StudentLabel: "Élève", StudentsLabel: "Élèves" }) }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, o?: Record<string, unknown>) => (o ? `${key} ${Object.values(o).join("|")}` : key) }),
}));
// Le QR rendu expose sa valeur : c'est elle qu'on vérifie.
vi.mock("qrcode.react", () => ({
  QRCodeSVG: ({ value, id }: { value: string; id?: string }) => <svg id={id} data-testid="qr" data-value={value} />,
}));

import { StudentDigitalBadge } from "../StudentDigitalBadge";

const base = { id: "7f1c2a9e-0000-4000-8000-000000000001", first_name: "Awa", last_name: "Fictive", registration_number: "REG-001" };

function open(student: Parameters<typeof StudentDigitalBadge>[0]["student"]) {
  render(<StudentDigitalBadge student={student} />);
  fireEvent.click(screen.getByRole("button", { name: /studentPortal.badge.mine/ }));
}

describe("StudentDigitalBadge (P15-C)", () => {
  it("encode le code de carte révocable, jamais l'identifiant permanent ni le matricule", () => {
    open({ ...base, card_uid: "SF-0123456789ABCDEF0123" });
    const qr = screen.getByTestId("qr");
    expect(qr.getAttribute("data-value")).toBe("SF-0123456789ABCDEF0123");
    expect(qr.getAttribute("data-value")).not.toContain(base.id);
    expect(qr.getAttribute("data-value")).not.toBe(base.registration_number);
  });

  it("sans carte émise, n'affiche aucun QR et désactive l'enregistrement et l'impression", () => {
    open({ ...base, card_uid: null });
    expect(screen.queryByTestId("qr")).toBeNull();
    expect(screen.getByTestId("badge-no-card").textContent).toBe("studentPortal.badge.noCard");
    expect(screen.getByRole("button", { name: /studentPortal.badge.save/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /studentPortal.badge.print/ })).toBeDisabled();
  });
});
