import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/api/client";
import { parseStages, PaymentReminderAutomation } from "../PaymentReminderAutomation";

vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn(), put: vi.fn() } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const state = {
  enabled: false, stages: [-3, 3, 15], sms_fallback: false, sms_monthly_cap: 0, sms_used_this_month: 2,
  activated_on: null, next_days: [{ date: "2026-12-14", families: 12 }],
};
const show = (data: unknown = state) => {
  vi.mocked(apiClient.get).mockResolvedValue({ data });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PaymentReminderAutomation />
    </QueryClientProvider>,
  );
};

describe("PaymentReminderAutomation", () => {
  beforeEach(() => vi.clearAllMocks());

  it("est arrêté par défaut et montre l'aperçu avant d'activer", async () => {
    vi.mocked(apiClient.put).mockResolvedValue({ data: { ...state, enabled: true, activated_on: "2026-12-14" } });
    show();
    expect(await screen.findByText(/Relances automatiques : arrêtées/)).toBeInTheDocument();
    expect(await screen.findByText("14/12/2026 : 12")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Activer les relances" }));
    expect(await screen.findByText(/Relances automatiques : activées/)).toBeInTheDocument();
    expect(apiClient.put).toHaveBeenCalledExactlyOnceWith("/payments/reminders/automation/",
      { enabled: true, stages: [-3, 3, 15], sms_fallback: false, sms_monthly_cap: 0 });
  });

  it("exige un nouvel aperçu quand les étapes changent", async () => {
    show();
    const input = await screen.findByLabelText(/jours par rapport/i);
    await waitFor(() => expect(screen.getByRole("button", { name: "Activer les relances" })).toBeEnabled());
    await userEvent.clear(input);
    await userEvent.type(input, "5, 20");
    expect(screen.getByRole("button", { name: "Activer les relances" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Aperçu" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Activer les relances" })).toBeEnabled());
    expect(apiClient.get).toHaveBeenCalledWith("/payments/reminders/automation/?stages=5&stages=20");
  });

  it("exige un plafond pour les SMS", async () => {
    show();
    await userEvent.click(await screen.findByRole("switch"));
    expect(screen.getByRole("button", { name: "Activer les relances" })).toBeDisabled();
    const cap = screen.getByLabelText(/nombre maximal de sms/i);
    await userEvent.clear(cap);
    await userEvent.type(cap, "100");
    await waitFor(() => expect(screen.getByRole("button", { name: "Activer les relances" })).toBeEnabled());
  });

  it("n'annonce pas un arrêt qui a échoué", async () => {
    vi.mocked(apiClient.put).mockRejectedValue(new Error("500"));
    show({ ...state, enabled: true, activated_on: "2026-12-01" });
    await userEvent.click(await screen.findByRole("button", { name: "Arrêter les relances" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(screen.getByText(/Relances automatiques : activées/)).toBeInTheDocument();
  });

  it.each([["-3, 3, 15", [-3, 3, 15]], ["15 3", [3, 15]], ["3,3", null], ["1.5", null], ["91", null], ["abc", null], ["", null]])(
    "lit « %s »", (text, expected) => expect(parseStages(text)).toEqual(expected));
});
