import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/api/client";
import { FamilyAccountDialog } from "../FamilyAccountDialog";

let nextKey = 0;
vi.mock("@/api/client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
  IDEMPOTENCY_HEADER: "X-Idempotency-Key",
  newIdempotencyKey: () => `cle-${++nextKey}`,
}));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const invoice = (id: string, remaining: number, due_date: string) =>
  ({ id, invoice_number: `F-${id}`, currency: "GNF", remaining, overdue: 0, due_date });
const account = {
  parent_id: "p1",
  children: [
    { student_id: "s1", name: "Awa", registration_number: "R1", invoices: [invoice("1", 60, "2026-11-01")] },
    { student_id: "s2", name: "Binta", registration_number: "R2", invoices: [invoice("2", 50, "2026-12-01")] },
  ],
  totals: [{ currency: "GNF", remaining: 110, overdue: 60 }],
};

const openAccount = async (data: unknown = account) => {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => ({
    data: url === "/payments/families/" ? { items: [{ parent_id: "p1", name: "Parent Fictif", children: ["Awa", "Binta"] }] } : data,
  }) as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <FamilyAccountDialog />
    </QueryClientProvider>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Compte famille" }));
  await userEvent.type(screen.getByLabelText(/nom du parent/i), "awa");
  await userEvent.click(screen.getByRole("button", { name: "Rechercher" }));
  await userEvent.click(await screen.findByRole("button", { name: /Parent Fictif/ }));
};
const collectButton = () => screen.getByRole("button", { name: /^Encaisser/ });

describe("FamilyAccountDialog", () => {
  beforeEach(() => { vi.clearAllMocks(); nextKey = 0; });

  it("répartit, encaisse et affiche le reçu", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ data: {
      receipt_number: "REC-1", amount: 75, currency: "GNF", lines: [{ invoice_number: "F-1", amount: 60 }, { invoice_number: "F-2", amount: 15 }],
    } });
    await openAccount();
    await userEvent.type(await screen.findByLabelText(/somme reçue/i), "75");
    expect(screen.getByLabelText("À encaisser pour F-1")).toHaveValue(60);
    expect(screen.getByLabelText("À encaisser pour F-2")).toHaveValue(15);
    await userEvent.click(collectButton());
    expect(await screen.findByText("REC-1")).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledExactlyOnceWith("/payments/families/p1/register/", {
      amount: 75, method: "CASH", reference: undefined,
      allocations: [{ invoice_id: "1", amount: 60 }, { invoice_id: "2", amount: 15 }],
    }, { headers: { "X-Idempotency-Key": "cle-1" } });
  });

  it("refuse un trop-perçu ou une répartition inexacte", async () => {
    await openAccount();
    const amount = await screen.findByLabelText(/somme reçue/i);
    expect(collectButton()).toBeDisabled();
    await userEvent.type(amount, "500");
    expect(collectButton()).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("doivent être égaux");
    await userEvent.clear(amount);
    await userEvent.type(amount, "75");
    expect(collectButton()).toBeEnabled();
    await userEvent.clear(screen.getByLabelText("À encaisser pour F-2"));
    expect(collectButton()).toBeDisabled();
  });

  it("après une réponse perdue, ne peut que répéter exactement le même encaissement", async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error("réseau")).mockRejectedValueOnce({ response: { status: 503 } })
      .mockResolvedValueOnce({ data: { receipt_number: "REC-9", amount: 60, currency: "GNF", lines: [] } });
    await openAccount();
    await userEvent.type(await screen.findByLabelText(/somme reçue/i), "60");
    await userEvent.click(collectButton());
    const verify = await screen.findByRole("button", { name: /vérifier l'encaissement/i });
    expect(screen.queryByLabelText(/somme reçue/i)).toBeNull();
    await userEvent.click(verify);
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByRole("button", { name: /vérifier l'encaissement/i })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: /vérifier l'encaissement/i }));
    expect(await screen.findByText("REC-9")).toBeInTheDocument();
    const [first, ...retries] = vi.mocked(apiClient.post).mock.calls;
    expect(retries).toEqual([first, first]);
  });

  it("après un refus certain, recharge les soldes et change de clé", async () => {
    vi.mocked(apiClient.post).mockRejectedValue({ response: { status: 409, data: { detail: "Le solde a changé." } } });
    await openAccount();
    await userEvent.type(await screen.findByLabelText(/somme reçue/i), "60");
    for (const calls of [1, 2]) {
      await waitFor(() => expect(collectButton()).toBeEnabled());
      await userEvent.click(collectButton());
      await waitFor(() => expect(apiClient.post).toHaveBeenCalledTimes(calls));
    }
    const keys = vi.mocked(apiClient.post).mock.calls.map((call) => (call[2] as { headers: Record<string, string> }).headers["X-Idempotency-Key"]);
    expect(keys).toEqual(["cle-1", "cle-2"]);
    expect(vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === "/payments/families/p1/").length).toBeGreaterThan(1);
  });

  it("annonce une famille à jour", async () => {
    await openAccount({ ...account, children: [], totals: [] });
    expect(await screen.findByText("Cette famille est à jour.")).toBeInTheDocument();
  });
});
