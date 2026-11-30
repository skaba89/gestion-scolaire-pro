/**
 * CMS-1b (écran) : « Enregistrer en brouillon » ne modifie jamais la page en ligne, n'envoie que les
 * champs modifiés, et n'écrase jamais le brouillon d'une autre personne.
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet, apiPost, apiPut, toastError, toastSuccess } = vi.hoisted(() => ({
  apiGet: vi.fn(), apiPost: vi.fn(), apiPut: vi.fn(), toastError: vi.fn(), toastSuccess: vi.fn(),
}));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: apiPost, put: apiPut, delete: vi.fn() } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { slug: "ecole", type: "primary" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ hasRole: () => true }) }));

import PublicPagesManager from "../PublicPagesManager";

const item = {
  id: "p1", title: "Présentation", slug: "presentation", page_type: "ABOUT", template: "default", is_published: true,
  sort_order: 0, show_in_nav: true, nav_label: "Menu", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z",
};
const page = {
  ...item, tenant_id: "t1", content: [{ type: "text", content: "<p>En ligne</p>" }], meta_title: "SEO",
  meta_description: null, primary_color: null, secondary_color: "#445566",
};
const snapshot = { ...page, title: "Titre du brouillon", content: [{ type: "text", content: "<p>Brouillon</p>" }] };
const draft = { id: "v2", number: 2, status: "DRAFT", title: snapshot.title, author_name: null, created_at: item.created_at, snapshot, revision: "r2", is_stale: false };

let getDraft: () => Promise<unknown>;
const titleField = () => screen.findByLabelText("publicPages.fieldTitle") as Promise<HTMLInputElement>;
const click = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const saveDraft = () => click("publicPages.saveDraft");

async function edit() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  render(<PublicPagesManager />, { wrapper });
  fireEvent.click(await screen.findByText("Présentation"));
  await titleField();
}

describe("Pages publiques — enregistrer en brouillon", () => {
  beforeEach(() => {
    [apiGet, apiPost, apiPut, toastError, toastSuccess].forEach((m) => m.mockReset());
    getDraft = async () => { throw { response: { status: 404 } }; };
    apiGet.mockImplementation((url: string) => {
      if (url === "/public-pages/p1/draft/") return getDraft();
      return Promise.resolve({ data: url === "/public-pages/p1/" ? page : [item] });
    });
    apiPut.mockResolvedValue({ data: {} });
  });

  it("enregistre seulement les champs modifiés, dans le brouillon", async () => {
    await edit();
    fireEvent.change(await titleField(), { target: { value: "Nouveau titre" } });
    await saveDraft();
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    expect(apiPut).toHaveBeenCalledWith("/public-pages/p1/draft/", { title: "Nouveau titre", revision: null });
    expect(toastSuccess).toHaveBeenCalledWith("publicPages.draftSaved");
  });

  it("le bouton « Enregistrer » agit toujours sur la page en ligne", async () => {
    await edit();
    await click("publicPages.save");
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    expect(apiPut.mock.calls[0][0]).toBe("/public-pages/p1/");
  });

  it("propose de reprendre un brouillon existant, sans le charger d'office", async () => {
    getDraft = async () => ({ data: draft });
    await edit();
    expect(await screen.findByText("publicPages.draftExists")).toBeInTheDocument();
    expect((await titleField()).value).toBe("Présentation");
    await click("publicPages.resumeDraft");
    expect((await titleField()).value).toBe("Titre du brouillon");
  });

  it("un brouillon repris s'enregistre avec sa révision et ne peut pas partir en ligne par « Enregistrer »", async () => {
    getDraft = async () => ({ data: draft });
    await edit();
    await click("publicPages.resumeDraft");
    expect(screen.queryByRole("button", { name: "publicPages.save" })).not.toBeInTheDocument();
    fireEvent.change(await titleField(), { target: { value: "Encore" } });
    await saveDraft();
    await waitFor(() => expect(apiPut).toHaveBeenCalledWith("/public-pages/p1/draft/", { title: "Encore", revision: "r2" }));
  });

  it("en cas de conflit, garde la saisie et prévient", async () => {
    apiPut.mockRejectedValue({ response: { status: 409 } });
    await edit();
    fireEvent.change(await titleField(), { target: { value: "Ma saisie" } });
    await saveDraft();
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.draftConflict"));
    expect((await titleField()).value).toBe("Ma saisie");
  });

  it("en cas d'erreur, garde la saisie et prévient", async () => {
    apiPut.mockRejectedValue({ response: { status: 500 } });
    await edit();
    fireEvent.change(await titleField(), { target: { value: "Ma saisie" } });
    await saveDraft();
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.draftSaveError"));
    expect((await titleField()).value).toBe("Ma saisie");
  });

  it("refuse un titre vide", async () => {
    await edit();
    fireEvent.change(await titleField(), { target: { value: " " } });
    await saveDraft();
    expect(toastError).toHaveBeenCalledWith("publicPages.titleRequired");
    expect(apiPut).not.toHaveBeenCalled();
  });

  it("une nouvelle page n'a pas de brouillon séparé", async () => {
    const client = new QueryClient();
    render(<QueryClientProvider client={client}><PublicPagesManager /></QueryClientProvider>);
    await screen.findByText("Présentation");
    await click("publicPages.newPage");
    await titleField();
    expect(screen.queryByRole("button", { name: "publicPages.saveDraft" })).not.toBeInTheDocument();
  });
});
