/** CONSENT-WITHDRAW-01 : l'écran affiche le dernier choix, jamais un ancien accord retiré depuis. */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet } = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: vi.fn() } }));
vi.mock("@/hooks/useConsentCheck", () => ({ useConsentCheck: () => ({}) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ConsentManager } from "../ConsentManager";

const row = (consent_given: boolean, created_at: string, withdrawal_date: string | null = null) => ({
  id: created_at, consent_type: "MARKETING", consent_given, withdrawal_date, created_at,
});

async function marketing(rows: unknown[]) {
  apiGet.mockResolvedValue({ data: rows });
  render(<ConsentManager open onOpenChange={() => {}} />);
  await waitFor(() => expect(apiGet).toHaveBeenCalledWith("/consent/"));
  await new Promise((done) => setTimeout(done, 20));
  return screen.getByRole("checkbox", { name: /^Marketing/ });
}

describe("Gestion des consentements", () => {
  beforeEach(() => apiGet.mockReset());

  // L'API renvoie les lignes de la plus récente à la plus ancienne.
  it("un retrait récent l'emporte sur un ancien accord", async () => {
    expect(await marketing([row(false, "2026-11-30"), row(true, "2026-11-01")])).not.toBeChecked();
  });

  it("un accord retiré n'est jamais affiché comme valable", async () => {
    expect(await marketing([row(true, "2026-11-01", "2026-11-30")])).not.toBeChecked();
  });

  it("un nouvel accord l'emporte sur un ancien retrait", async () => {
    expect(await marketing([row(true, "2026-11-30"), row(false, "2026-11-01")])).toBeChecked();
  });

  it("l'ordre de réception ne change pas le résultat", async () => {
    expect(await marketing([row(true, "2026-11-01"), row(false, "2026-11-30")])).not.toBeChecked();
  });
});
