import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: api }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1", name: "École fictive" } }) }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("qrcode.react", () => ({ QRCodeSVG: ({ value }: { value: string }) => <svg data-testid="qr" data-value={value} /> }));

import StaffBadges from "../StaffBadges";
import VisitorBadges from "../VisitorBadges";
import { staffToCard, visitorToCard, type StaffBadge, type VisitorBadge } from "../peopleBadges";

const staff: StaffBadge = {
  employee_id: "e1", first_name: "Sékou", last_name: "Fictif", employee_number: "E-1", job_title: "Gardien",
  badge_id: "b1", card_uid: "SP-FICTIF", category: "SECURITY", expires_on: "2027-06-30", expired: false,
};
const visitor: VisitorBadge = {
  badge_id: "v1", visitor_name: "Fanta Fictive", visitor_company: null, visitor_host: "Direction",
  card_uid: "SV-FICTIF", status: "ACTIVE", issued_at: null, expires_on: "2026-12-26",
};

function show(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  api.get.mockReset();
  api.post.mockReset();
});

describe("cartes imprimables (P15-L5)", () => {
  it("n'imprime ni badge absent, ni expiré, ni terminé", () => {
    expect(staffToCard(staff, "Sécurité")).toMatchObject({ cardUid: "SP-FICTIF", roleLabel: "Sécurité", details: ["Gardien"] });
    expect(staffToCard({ ...staff, expired: true }, "x")).toBeNull();
    expect(staffToCard({ ...staff, card_uid: null }, "x")).toBeNull();
    expect(visitorToCard(visitor, "Visiteur")).toMatchObject({ lastName: "Fanta Fictive", details: ["Direction"] });
    expect(visitorToCard({ ...visitor, status: "EXPIRED" }, "x")).toBeNull();
  });
});

describe("StaffBadges", () => {
  it("émet les badges sélectionnés avec la catégorie, sans réémission", async () => {
    api.get.mockResolvedValue({ data: [{ ...staff, card_uid: null, badge_id: null }] });
    api.post.mockResolvedValue({ data: {} });
    show(<StaffBadges canWrite />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Sékou Fictif" }));
    fireEvent.click(screen.getByRole("button", { name: "badges.people.issue" }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith("/id-badges/staff/issue/",
      { employee_ids: ["e1"], category: "ADMIN", reissue: false }));
  });

  it("en lecture seule, ne propose aucune action d'écriture", async () => {
    api.get.mockResolvedValue({ data: [staff] });
    show(<StaffBadges canWrite={false} />);
    await screen.findByText("Sékou Fictif");
    for (const name of ["badges.people.issue", "badges.people.lost", "badges.people.revoke"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
  });

  it("monte l'aperçu directement sous <body>, avec le code révocable dans le QR", async () => {
    api.get.mockResolvedValue({ data: [staff] });
    show(<StaffBadges canWrite />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Sékou Fictif" }));
    fireEvent.click(screen.getByRole("button", { name: /badges.people.print/ }));
    expect(screen.getByTestId("qr").getAttribute("data-value")).toBe("SP-FICTIF");
    // Imbriqué dans la page, il serait décalé à l'impression.
    expect(document.getElementById("print-badges-root")?.parentElement).toBe(document.body);
  });

  it("signale une erreur de chargement", async () => {
    api.get.mockRejectedValue(new Error("500"));
    show(<StaffBadges canWrite />);
    expect((await screen.findByRole("alert")).textContent).toBe("badges.loadError");
  });
});

describe("VisitorBadges", () => {
  it("crée le badge puis ouvre l'impression", async () => {
    api.get.mockResolvedValue({ data: [] });
    api.post.mockResolvedValue({ data: visitor });
    show(<VisitorBadges />);
    fireEvent.change(screen.getByLabelText("badges.people.visitor_name"), { target: { value: "Fanta Fictive" } });
    fireEvent.click(screen.getByRole("button", { name: "badges.people.createVisitor" }));
    expect((await screen.findByTestId("qr")).getAttribute("data-value")).toBe("SV-FICTIF");
    expect(api.post.mock.calls[0][0]).toBe("/id-badges/visitors/");
  });

  it("enregistre le départ", async () => {
    api.get.mockResolvedValue({ data: [visitor] });
    api.post.mockResolvedValue({ data: {} });
    show(<VisitorBadges />);
    fireEvent.click(await screen.findByRole("button", { name: "badges.people.departure" }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith("/id-badges/visitors/v1/end/", { status: "REVOKED" }));
  });
});
