/**
 * CMS-1c : aperçu privé d'une page non publiée (PAGES-PREVIEW-01), historique, restauration et
 * publication d'un brouillon depuis « Pages publiques ».
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet, apiPost, toastError, auth } = vi.hoisted(() => ({
  apiGet: vi.fn(), apiPost: vi.fn(), toastError: vi.fn(), auth: { roles: ["DIRECTOR"] as string[] },
}));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: apiPost, put: vi.fn(), delete: vi.fn() } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: toastError } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { slug: "ecole", type: "primary" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ hasRole: (r: string) => auth.roles.includes(r) }) }));
vi.mock("@/pages/public/PublicPageView", () => ({
  RenderSection: ({ section }: { section: { title?: string } }) => (
    <form><p>section : {section.title}</p><button type="submit">Envoyer</button></form>
  ),
}));

import PublicPagesManager from "../PublicPagesManager";

const DRAFT_PAGE = "Page cachée";
const item = (id: string, title: string, is_published: boolean) => ({
  id, title, slug: `${id}-slug`, page_type: "ABOUT", template: "default", is_published, sort_order: 0,
  show_in_nav: true, nav_label: title, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z",
});
const version = (number: number, status: string, title: string) => ({
  id: `v${number}`, number, status, title, base_number: null, author_name: "Aïcha Camara", created_at: "2026-11-30T10:00:00Z",
});
const snapshot = (title: string) => ({ title, slug: "s", content: [{ type: "text", title: `Contenu ${title}` }] });

let responses: Record<string, () => unknown>;
const fail = (status: number) => () => { throw { response: { status } }; };

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  render(<PublicPagesManager />, { wrapper });
}
async function menu(title: string, action: string) {
  const row = (await screen.findByText(title)).closest("tr") as HTMLElement;
  fireEvent.keyDown(within(row).getByRole("button", { name: "Actions" }), { key: "Enter" });
  fireEvent.click(await screen.findByText(action));
}
const button = (name: string) => screen.findByRole("button", { name });

describe("Pages publiques — aperçu privé et historique", () => {
  const open = vi.fn();

  beforeEach(() => {
    [apiGet, apiPost, toastError, open].forEach((m) => m.mockReset());
    auth.roles = ["DIRECTOR"];
    vi.stubGlobal("open", open);
    responses = {
      "/public-pages/": () => [item("p1", "Présentation", true), item("p2", DRAFT_PAGE, false)],
      "/public-pages/p2/": () => ({ ...item("p2", DRAFT_PAGE, false), ...snapshot(DRAFT_PAGE) }),
      "/public-pages/p1/": () => ({ ...item("p1", "Présentation", true), ...snapshot("En ligne") }),
      "/public-pages/p1/versions/": () => [version(2, "DRAFT", "Brouillon"), version(1, "ARCHIVED", "Ancienne")],
      "/public-pages/p1/versions/v1/": () => ({ ...version(1, "ARCHIVED", "Ancienne"), snapshot: snapshot("Ancienne") }),
      "/public-pages/p1/draft/": () => ({
        ...version(2, "DRAFT", "Brouillon"), snapshot: snapshot("Brouillon"), revision: "r2", is_stale: false }),
    };
    apiGet.mockImplementation(async (url: string) => ({ data: responses[url]() }));
    apiPost.mockResolvedValue({ data: {} });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("prévisualise une page non publiée dans l'administration, sans adresse publique", async () => {
    setup();
    await menu(DRAFT_PAGE, "publicPages.preview");
    expect(await screen.findByText(`section : Contenu ${DRAFT_PAGE}`)).toBeInTheDocument();
    expect(open).not.toHaveBeenCalled();
  });

  it("une page publiée s'ouvre toujours à son adresse publique", async () => {
    setup();
    await menu("Présentation", "publicPages.preview");
    expect(open).toHaveBeenCalledWith("/ecole/pages/p1-slug", "_blank");
  });

  it("l'aperçu est inerte : aucun formulaire ni lien n'y est utilisable", async () => {
    setup();
    await menu(DRAFT_PAGE, "publicPages.preview");
    const section = await screen.findByText(`section : Contenu ${DRAFT_PAGE}`);
    expect(section.closest("[inert]")).not.toBeNull();
  });

  it("signale un aperçu impossible", async () => {
    responses["/public-pages/p2/"] = fail(500);
    setup();
    await menu(DRAFT_PAGE, "publicPages.preview");
    expect(await screen.findByText("publicPages.previewError")).toBeInTheDocument();
  });

  it("liste les versions avec leur titre et leur auteur", async () => {
    setup();
    await menu("Présentation", "publicPages.history");
    expect(await screen.findByText("Ancienne")).toBeInTheDocument();
    expect(screen.getAllByText(/Aïcha Camara/)).toHaveLength(2);
  });

  it("indique une erreur plutôt qu'un historique vide", async () => {
    responses["/public-pages/p1/versions/"] = fail(500);
    setup();
    await menu("Présentation", "publicPages.history");
    expect(await screen.findByText("publicPages.historyError")).toBeInTheDocument();
    expect(screen.queryByText("publicPages.historyEmpty")).not.toBeInTheDocument();
  });

  it("prévisualise une ancienne version", async () => {
    setup();
    await menu("Présentation", "publicPages.history");
    const row = (await screen.findByText("Ancienne")).closest("li") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "publicPages.preview" }));
    expect(await screen.findByText("section : Contenu Ancienne")).toBeInTheDocument();
  });

  it("restaure une version vers un brouillon", async () => {
    setup();
    await menu("Présentation", "publicPages.history");
    fireEvent.click(await button("publicPages.restoreVersion"));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/public-pages/p1/versions/v1/restore/"));
  });

  it("publie le brouillon avec la révision lue, après confirmation", async () => {
    setup();
    await menu("Présentation", "publicPages.history");
    fireEvent.click(await button("publicPages.publishDraft"));
    expect(apiPost).not.toHaveBeenCalled();
    fireEvent.click(await button("publicPages.publishDraftConfirm"));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/public-pages/p1/publish/", { revision: "r2", replace_newer: false }));
  });

  it("avertit et demande un remplacement explicite si la page a changé", async () => {
    responses["/public-pages/p1/draft/"] = () => ({
      ...version(2, "DRAFT", "Brouillon"), snapshot: snapshot("Brouillon"), revision: "r2", is_stale: true });
    setup();
    await menu("Présentation", "publicPages.history");
    fireEvent.click(await button("publicPages.publishDraft"));
    expect(await screen.findByText("publicPages.draftStale")).toBeInTheDocument();
    fireEvent.click(await button("publicPages.publishDraftConfirm"));
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith("/public-pages/p1/publish/", { revision: "r2", replace_newer: true }));
  });

  it("signale un conflit de publication", async () => {
    apiPost.mockRejectedValue({ response: { status: 409 } });
    setup();
    await menu("Présentation", "publicPages.history");
    fireEvent.click(await button("publicPages.publishDraft"));
    fireEvent.click(await button("publicPages.publishDraftConfirm"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.draftConflict"));
  });

  it("le personnel consulte mais ne restaure ni ne publie", async () => {
    auth.roles = ["STAFF"];
    setup();
    await menu("Présentation", "publicPages.history");
    expect(await screen.findByText("Ancienne")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "publicPages.restoreVersion" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "publicPages.publishDraft" })).not.toBeInTheDocument();
  });
});
