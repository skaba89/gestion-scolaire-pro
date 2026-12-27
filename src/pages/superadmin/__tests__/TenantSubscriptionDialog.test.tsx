import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import i18n from "@/i18n/config";
import { TenantSubscriptionDialog } from "@/pages/superadmin/TenantSubscriptionDialog";

const patch = vi.fn();
vi.mock("@/api/client", () => ({ apiClient: { patch: (...args: unknown[]) => patch(...args) } }));

const LAPSED = {
  id: "t1", name: "Université fictive", subscription_plan: "premium",
  subscription_status: "trialing", trial_ends_at: "2020-01-15T09:55:29.200489",
};
const day = (offset: number) => new Date(Date.now() + offset * 86400000).toISOString().slice(0, 10);

function openDialog(tenant = LAPSED) {
  const onSuccess = vi.fn();
  render(<TenantSubscriptionDialog tenant={tenant} onSuccess={onSuccess} />);
  fireEvent.click(screen.getByTitle("Changer l'abonnement"));
  return onSuccess;
}

beforeEach(async () => {
  patch.mockReset().mockResolvedValue({ data: {} });
  await i18n.changeLanguage("fr");
});

describe("TenantSubscriptionDialog", () => {
  it("signale l'essai terminé et le prolonge de 30 jours à partir d'aujourd'hui", async () => {
    const onSuccess = openDialog();
    expect(screen.getByRole("alert")).toHaveTextContent("L'essai est terminé");
    fireEvent.click(screen.getByRole("button", { name: "Prolonger de 30 jours" }));
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(patch).toHaveBeenCalledWith("/platform/tenants/t1/subscription/", { expires_at: `${day(30)}T23:59:59Z` });
  });

  it("refuse une date de fin passée", () => {
    openDialog();
    fireEvent.change(screen.getByLabelText("Fin de l'essai (UTC)"), { target: { value: day(-1) } });
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeDisabled();
  });

  it("n'envoie rien sans changement et ne montre pas de date hors essai", () => {
    openDialog({ ...LAPSED, subscription_status: "active" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Fin de l'essai (UTC)")).not.toBeInTheDocument();
    expect(screen.getByText(/À n'utiliser qu'après paiement/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(patch).not.toHaveBeenCalled();
  });
});
