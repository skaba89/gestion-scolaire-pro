import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: api }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }) }));
vi.mock("../QRScanner", () => ({ default: ({ onScan }: { onScan: (v: string) => void }) => <button onClick={() => onScan(" SF-CAM ")}>scan</button> }));

import { replaceLostCard } from "@/features/students/utils/studentCards";
import BadgeVerify from "../BadgeVerify";
import CardHistory from "../CardHistory";

const show = (ui: ReactNode) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
);
const badge = {
  valid: true, status: "ACTIVE", holder_type: "STUDENT", category: null, name: "Awa Fictive", detail: "M-1",
  photo_url: "/uploads/fictif.png", expires_on: null,
};
const verify = (code: string) => {
  fireEvent.change(screen.getByLabelText("badges.verify.code"), { target: { value: code } });
  fireEvent.click(screen.getByRole("button", { name: "badges.verify.submit" }));
};

beforeEach(() => { api.get.mockReset(); api.post.mockReset(); });

describe("BadgeVerify (P15-L8)", () => {
  it("montre la photo et le nom d'un badge valable, sans enregistrer de passage", async () => {
    api.post.mockResolvedValue({ data: badge });
    show(<BadgeVerify />);
    verify("SF-1");
    expect(await screen.findByText("Awa Fictive")).toBeInTheDocument();
    expect(screen.getByAltText("badges.verify.photoAlt")).toBeInTheDocument();
    expect(api.post.mock.calls).toEqual([["/id-badges/verify/", { code: "SF-1" }]]);
  });

  it("n'affiche plus le badge précédent quand le suivant est inconnu", async () => {
    api.post.mockResolvedValueOnce({ data: badge });
    show(<BadgeVerify />);
    verify("SF-1");
    await screen.findByText("Awa Fictive");
    api.post.mockRejectedValueOnce({ response: { status: 404 } });
    verify("SF-X");
    expect(await screen.findByText("badges.verify.unknown")).toBeInTheDocument();
    expect(screen.queryByText("Awa Fictive")).toBeNull();
  });

  it("distingue une panne d'un badge inconnu, et lit la caméra", async () => {
    api.post.mockRejectedValue({ response: { status: 500 } });
    show(<BadgeVerify />);
    fireEvent.click(screen.getByRole("button", { name: "badges.verify.camera" }));
    fireEvent.click(screen.getByText("scan"));
    expect(await screen.findByText("badges.verify.failed")).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith("/id-badges/verify/", { code: "SF-CAM" });
  });
});

describe("cartes émises (P15-L8)", () => {
  it("filtre les cartes perdues côté serveur", async () => {
    api.get.mockResolvedValue({ data: [] });
    show(<CardHistory />);
    fireEvent.click(screen.getByRole("button", { name: "badges.cardHistory.status.LOST" }));
    await waitFor(() => expect(api.get).toHaveBeenLastCalledWith("/school-life/student-cards/history/",
      { params: { status: "LOST", skip: 0, limit: 51 } }));
  });

  it("déclare la carte perdue au lieu de la dire seulement remplacée", async () => {
    api.post.mockResolvedValue({ data: { card_uid: "SF-2" } });
    await replaceLostCard("s1");
    expect(api.post).toHaveBeenCalledWith("/school-life/student-cards/s1/lost/", { reissue: true });
  });
});
