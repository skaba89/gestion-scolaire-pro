import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ patch: vi.fn(), post: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: api }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import CheckInCorrectionDialog from "../CheckInCorrectionDialog";

const checkedAt = new Date(2026, 11, 1, 8, 0, 0).toISOString();
const onDone = vi.fn();
const onClose = vi.fn();

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <CheckInCorrectionDialog checkIn={{ id: "c1", name: "Awa Fictive", direction: "IN", checkedAt }} onClose={onClose} onDone={onDone} />
    </QueryClientProvider>,
  );
}
const button = (name: string) => screen.getByRole("button", { name: `badges.correction.${name}` }) as HTMLButtonElement;
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(`badges.correction.${label}`), { target: { value } });

beforeEach(() => {
  vi.clearAllMocks();
  api.patch.mockResolvedValue({ data: {} });
  api.post.mockResolvedValue({ data: {} });
});

describe("CheckInCorrectionDialog (P15-L6)", () => {
  it("exige un motif et une modification", () => {
    show();
    expect(button("save").disabled && button("cancelCheckIn").disabled).toBe(true);
    type("reason", "erreur");
    expect(button("cancelCheckIn").disabled).toBe(false);
    expect(button("save").disabled).toBe(true);
  });

  it("n'envoie que ce qui change", async () => {
    show();
    type("reason", "mauvaise heure");
    type("time", "09:30");
    fireEvent.click(button("save"));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(api.patch).toHaveBeenCalledWith("/school-life/check-ins/c1/", {
      reason: "mauvaise heure", checked_at: new Date(2026, 11, 1, 9, 30, 0).toISOString(),
    });
  });

  it("annule le pointage avec son motif", async () => {
    show();
    type("reason", "carte prêtée");
    fireEvent.click(button("cancelCheckIn"));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith("/school-life/check-ins/c1/cancel/", { reason: "carte prêtée" }));
  });
});
