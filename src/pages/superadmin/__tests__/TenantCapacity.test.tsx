import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import i18n from "@/i18n/config";
import TenantCapacity from "@/pages/superadmin/TenantCapacity";

const get = vi.fn();
const patch = vi.fn();
vi.mock("@/api/client", () => ({
  apiClient: { get: (...args: unknown[]) => get(...args), patch: (...args: unknown[]) => patch(...args) },
}));

const limit = (over = {}) => ({ plan: null, custom: false, limit: null, used: 0, reached: false, ...over });
const DATA = {
  tenant_id: "t1", name: "École fictive", subscription_plan: "standard", subscription_status: "active",
  limits: {
    max_students: limit({ plan: 500, custom: true, limit: 700, used: 600 }),
    max_teachers: limit({ used: 12 }), max_staff: limit(), max_ai_requests: limit({ plan: 500, limit: 500, used: 3 }),
  },
  ai_enabled: true, ai_period: "2026-12",
  services: {
    whatsapp: { ready: false, missing: ["whatsappAccessToken"] }, platform_email: { ready: true, missing: [] },
    school_email: { ready: false, missing: ["provider"] }, ai: { ready: false, missing: ["provider"], provider: null },
  },
};

async function open() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={["/super-admin/tenants/t1/capacity"]}>
        <Routes><Route path="/super-admin/tenants/:tenantId/capacity" element={<TenantCapacity />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const save = () => screen.getByRole("button", { name: "Enregistrer" });

beforeEach(async () => {
  get.mockReset().mockResolvedValue({ data: DATA });
  patch.mockReset().mockResolvedValue({ data: DATA });
  await i18n.changeLanguage("fr");
});

describe("TenantCapacity", () => {
  it("prévient quand la limite baisse sous l'usage et n'envoie que le changement", async () => {
    await open();
    const input = await screen.findByLabelText("Nouvelle limite : Élèves");
    expect(save()).toBeDisabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: "550" } });
    expect(screen.getByRole("alert")).toHaveTextContent("dépasse déjà cette limite (600 pour 550)");
    fireEvent.click(save());
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/platform/tenants/t1/capacity/", {
      limits: { max_students: { custom: true, value: 550 } },
    }));
  });

  it("revient aux limites du forfait et coupe l'IA", async () => {
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Revenir aux limites du forfait" }));
    expect(screen.getByRole("alert")).toHaveTextContent("600 pour 500");
    fireEvent.click(screen.getByRole("switch"));
    fireEvent.click(save());
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/platform/tenants/t1/capacity/", {
      limits: { max_students: { custom: false, value: null } }, ai_enabled: false,
    }));
  });

  it("refuse une valeur invalide et dit ce qui manque aux services", async () => {
    await open();
    fireEvent.change(await screen.findByLabelText("Nouvelle limite : Élèves"), { target: { value: "-1" } });
    expect(save()).toBeDisabled();
    expect(screen.getByText("Jeton d'accès Meta")).toBeInTheDocument();
    expect(screen.getByText("Aucun fournisseur d'IA configuré sur le serveur")).toBeInTheDocument();
  });

  it("affiche une erreur de chargement avec un nouvel essai", async () => {
    get.mockRejectedValueOnce(new Error("réseau"));
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));
    expect(await screen.findByText(/École fictive/)).toBeInTheDocument();
  });
});
