/**
 * PAGES-WIPE-01 : la liste des pages ne contient ni sections, ni SEO, ni couleurs. L'éditeur et la
 * duplication doivent lire la page complète : enregistrer ne doit jamais effacer le contenu.
 */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet, apiPost, apiPut, toastError } = vi.hoisted(() => ({
  apiGet: vi.fn(), apiPost: vi.fn(), apiPut: vi.fn(), toastError: vi.fn(),
}));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: apiPost, put: apiPut, delete: vi.fn() } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: toastError } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { slug: "ecole", type: "primary" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ hasRole: () => true }) }));

import PublicPagesManager from "../PublicPagesManager";

// Forme réelle de PublicPageListItem (backend/app/schemas/public_pages.py).
const item = (id: string, title: string) => ({
  id, title, slug: `${id}-slug`, page_type: "ABOUT", template: "default", is_published: true, sort_order: 0,
  show_in_nav: true, nav_label: title, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z",
});
const full = (id: string, title: string) => ({
  ...item(id, title), tenant_id: "t1",
  content: [{ type: "hero", title: `Bannière ${id}` }, { type: "text", content: "<p>Texte</p>" }],
  meta_title: `SEO ${id}`, meta_description: `Description ${id}`,
  primary_color: "#112233", secondary_color: "#445566",
});

let details: Record<string, () => Promise<unknown>>;

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  render(<PublicPagesManager />, { wrapper });
}
const open = async (title: string) => fireEvent.click(await screen.findByText(title));
const save = async () => fireEvent.click(await screen.findByRole("button", { name: "publicPages.save" }));
const titleField = () => screen.findByLabelText("publicPages.fieldTitle") as Promise<HTMLInputElement>;

describe("Pages publiques — le contenu existant est conservé", () => {
  beforeEach(() => {
    [apiGet, apiPost, apiPut, toastError].forEach((m) => m.mockReset());
    details = {
      p1: async () => ({ data: full("p1", "Présentation") }),
      p2: async () => ({ data: full("p2", "Campus") }),
    };
    apiGet.mockImplementation((url: string) => {
      const id = url.match(/^\/public-pages\/([^/]+)\/$/)?.[1];
      return id ? details[id]() : Promise.resolve({ data: [item("p1", "Présentation"), item("p2", "Campus")] });
    });
    apiPut.mockResolvedValue({ data: {} });
    apiPost.mockResolvedValue({ data: {} });
  });

  it("enregistrer sans rien changer renvoie sections, SEO et couleurs intacts", async () => {
    setup();
    await open("Présentation");
    await save();
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    const [url, payload] = apiPut.mock.calls[0];
    const page = full("p1", "Présentation");
    expect(url).toBe("/public-pages/p1/");
    expect(payload).toMatchObject({
      content: page.content, meta_title: page.meta_title, meta_description: page.meta_description,
      primary_color: page.primary_color, secondary_color: page.secondary_color, slug: page.slug,
    });
  });

  it("une page sans couleur propre garde celles de l'établissement", async () => {
    details.p1 = async () => ({ data: { ...full("p1", "Présentation"), primary_color: null, secondary_color: null } });
    setup();
    await open("Présentation");
    await save();
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    expect(apiPut.mock.calls[0][1]).toMatchObject({ primary_color: null, secondary_color: null });
  });

  it("changer le titre d'une page existante ne change pas son adresse", async () => {
    setup();
    await open("Présentation");
    fireEvent.change(await titleField(), { target: { value: "Nouveau titre" } });
    await save();
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    expect(apiPut.mock.calls[0][1]).toMatchObject({ title: "Nouveau titre", slug: "p1-slug" });
  });

  it("n'ouvre pas l'éditeur si la page ne peut pas être lue", async () => {
    details.p1 = async () => { throw new Error("réseau"); };
    setup();
    await open("Présentation");
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.loadError"));
    expect(screen.queryByRole("button", { name: "publicPages.save" })).not.toBeInTheDocument();
  });

  it("une lecture lente ne remplace pas la page ouverte ensuite", async () => {
    let release: (v: unknown) => void = () => {};
    details.p1 = () => new Promise((resolve) => { release = resolve; });
    setup();
    await open("Présentation");
    await open("Campus");
    await waitFor(async () => expect((await titleField()).value).toBe("Campus"));
    await act(async () => { release({ data: full("p1", "Présentation") }); });
    expect((await titleField()).value).toBe("Campus");
    await save();
    await waitFor(() => expect(apiPut).toHaveBeenCalledTimes(1));
    expect(apiPut.mock.calls[0][0]).toBe("/public-pages/p2/");
  });

  it("une lecture lente ne remplace pas une nouvelle page en cours de saisie", async () => {
    let release: (v: unknown) => void = () => {};
    details.p1 = () => new Promise((resolve) => { release = resolve; });
    setup();
    await open("Présentation");
    fireEvent.click(screen.getByRole("button", { name: "publicPages.newPage" }));
    fireEvent.change(await titleField(), { target: { value: "Ma page" } });
    await act(async () => { release({ data: full("p1", "Présentation") }); });
    expect((await titleField()).value).toBe("Ma page");
  });

  it("dupliquer copie les sections, le SEO et les couleurs, en brouillon", async () => {
    setup();
    await screen.findByText("Présentation");
    fireEvent.keyDown(screen.getAllByRole("button", { name: "Actions" })[0], { key: "Enter" });
    fireEvent.click(await screen.findByText("publicPages.duplicate"));
    await waitFor(() => expect(apiPost).toHaveBeenCalledTimes(1));
    const page = full("p1", "Présentation");
    expect(apiPost.mock.calls[0][1]).toMatchObject({
      content: page.content, meta_title: page.meta_title, primary_color: page.primary_color, is_published: false,
    });
  });

  it("ne duplique rien si la page ne peut pas être lue", async () => {
    details.p1 = async () => { throw new Error("réseau"); };
    setup();
    await screen.findByText("Présentation");
    fireEvent.keyDown(screen.getAllByRole("button", { name: "Actions" })[0], { key: "Enter" });
    fireEvent.click(await screen.findByText("publicPages.duplicate"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.duplicateError"));
    expect(apiPost).not.toHaveBeenCalled();
  });

  it("une nouvelle page garde l'adresse calculée depuis son titre", async () => {
    setup();
    await screen.findByText("Présentation");
    fireEvent.click(screen.getByRole("button", { name: "publicPages.newPage" }));
    fireEvent.change(await titleField(), { target: { value: "Vie à l'école" } });
    fireEvent.click(screen.getByRole("button", { name: "publicPages.createPage" }));
    await waitFor(() => expect(apiPost).toHaveBeenCalledTimes(1));
    expect(apiPost.mock.calls[0][1]).toMatchObject({ slug: "vie-a-l-ecole" });
  });
});
