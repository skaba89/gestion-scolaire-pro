/** CMS-1d (D4) : filtre « Archivées », restauration d'une page archivée, page archivée non modifiable. */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet, apiPost, apiDelete, toastError } = vi.hoisted(() => ({
  apiGet: vi.fn(), apiPost: vi.fn(), apiDelete: vi.fn(), toastError: vi.fn(),
}));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: apiPost, put: vi.fn(), delete: apiDelete } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: toastError } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { slug: "ecole", type: "primary" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ hasRole: () => true }) }));

import PublicPagesManager from "../PublicPagesManager";

const item = (id: string, title: string, archived_at: string | null) => ({
  id, title, slug: id, page_type: "ABOUT", template: "default", is_published: false, sort_order: 0, show_in_nav: true,
  nav_label: title, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", archived_at,
});
let rows: unknown[];

async function open(title: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  render(<PublicPagesManager />, { wrapper });
  return (await screen.findByText(title)).closest("tr") as HTMLElement;
}
const menu = (row: HTMLElement) => fireEvent.keyDown(within(row).getByRole("button", { name: "Actions" }), { key: "Enter" });

describe("Pages publiques — archivage", () => {
  beforeEach(() => {
    [apiGet, apiPost, apiDelete, toastError].forEach((m) => m.mockReset());
    rows = [item("a1", "Page archivée", "2026-11-30T10:00:00Z")];
    apiGet.mockImplementation(async () => ({ data: rows }));
    apiPost.mockResolvedValue({ data: {} });
    apiDelete.mockResolvedValue({ data: {} });
  });

  it("remet une page archivée en service", async () => {
    menu(await open("Page archivée"));
    fireEvent.click(await screen.findByText("publicPages.unarchive"));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/public-pages/a1/unarchive/"));
  });

  it("signale une adresse déjà reprise par une autre page", async () => {
    apiPost.mockRejectedValue({ response: { status: 409 } });
    menu(await open("Page archivée"));
    fireEvent.click(await screen.findByText("publicPages.unarchive"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.unarchiveConflict"));
  });

  it("ne propose ni modification, ni copie, ni archivage d'une page archivée", async () => {
    const row = await open("Page archivée");
    expect(within(row).getByRole("switch")).toBeDisabled();
    fireEvent.click(row);
    menu(row);
    await screen.findByText("publicPages.unarchive");
    for (const key of ["edit", "duplicate", "history", "delete"]) {
      expect(screen.queryByText(`publicPages.${key}`)).not.toBeInTheDocument();
    }
    expect(apiGet.mock.calls.every(([url]) => url === "/public-pages/")).toBe(true);
  });

  it("une page active s'archive après confirmation", async () => {
    rows = [item("p1", "Page active", null)];
    menu(await open("Page active"));
    expect(screen.queryByText("publicPages.unarchive")).not.toBeInTheDocument();
    fireEvent.click(await screen.findByText("publicPages.delete"));
    expect(apiDelete).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "publicPages.delete" }));
    await waitFor(() => expect(apiDelete).toHaveBeenCalledWith("/public-pages/p1/"));
  });
});
