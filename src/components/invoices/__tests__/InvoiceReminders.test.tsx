import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/api/client";
import { InvoiceReminders } from "../InvoiceReminders";

vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const preview = {
  families: 2, already_sent: 1, invoices: 3, amounts: [{ currency: "GNF", amount: 130000 }],
  students_without_parent: 1, opted_out: 0,
  items: [{ parent_id: "p1", parent_name: "Parent Fictif", students: ["Awa", "Binta"], invoices: 2,
            amount_label: "130 000 GNF", oldest_due_date: "2026-12-01" }],
};

const openDialog = async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <InvoiceReminders />
    </QueryClientProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: /relancer les familles/i }));
};

describe("InvoiceReminders", () => {
  beforeEach(() => vi.clearAllMocks());

  it("montre qui sera relancé et n'envoie qu'après confirmation", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ data: preview });
    vi.mocked(apiClient.post).mockResolvedValue({ data: { sent: 2 } });
    await openDialog();

    expect(await screen.findByText("Awa, Binta")).toBeInTheDocument();
    expect(screen.getByText("01/12/2026")).toBeInTheDocument();
    expect(screen.getByText(/1 élève\(s\) sans parent lié/)).toBeInTheDocument();
    expect(screen.getByText(/Toutes seront relancées/)).toBeInTheDocument();
    expect(apiClient.post).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Envoyer 2 relance(s)" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("2 famille(s) relancée(s)"));
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/payments/send-reminders/", {}, { timeout: 120_000 });
  });

  it("interdit l'envoi quand aucune famille n'est en retard", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ data: { ...preview, families: 0, invoices: 0, amounts: [], items: [] } });
    await openDialog();
    expect(await screen.findByRole("button", { name: "Envoyer 0 relance(s)" })).toBeDisabled();
  });

  it("n'affiche jamais un aperçu en échec comme « aucun impayé »", async () => {
    vi.mocked(apiClient.get).mockRejectedValue(new Error("500"));
    await openDialog();
    expect(await screen.findByRole("alert")).toHaveTextContent("Aucune relance n'a été envoyée");
    expect(screen.queryByRole("button", { name: /^Envoyer/ })).toBeNull();
  });

  it("affiche le refus du serveur quand un envoi est déjà en cours", async () => {
    vi.mocked(apiClient.get).mockResolvedValue({ data: preview });
    vi.mocked(apiClient.post).mockRejectedValue({ response: { data: { detail: "Un envoi de relances est déjà en cours." } } });
    await openDialog();
    await userEvent.click(await screen.findByRole("button", { name: "Envoyer 2 relance(s)" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Un envoi de relances est déjà en cours."));
  });
});
