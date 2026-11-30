/** CMS-1d (écran) : soumettre, relire, demander des corrections, valider, et activer la relecture. */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiGet, apiPost, apiPut, toastError, auth } = vi.hoisted(() => ({
  apiGet: vi.fn(), apiPost: vi.fn(), apiPut: vi.fn(), toastError: vi.fn(), auth: { roles: ["DIRECTOR"] as string[] },
}));
vi.mock("@/api/client", () => ({ apiClient: { get: apiGet, post: apiPost, put: apiPut, delete: vi.fn() } }));
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: "fr" } }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: toastError } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { slug: "ecole", type: "primary" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ hasRole: (r: string) => auth.roles.includes(r) }) }));
vi.mock("@/pages/public/PublicPageView", () => ({
  RenderSection: ({ section }: { section: { title?: string } }) => <p>section : {section.title}</p>,
}));

import PublicPagesManager from "../PublicPagesManager";

const item = {
  id: "p1", title: "Présentation", slug: "presentation", page_type: "ABOUT", template: "default", is_published: true,
  sort_order: 0, show_in_nav: true, nav_label: "Menu", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z",
};
const DRAFT_URL = "/public-pages/p1/draft/";
const SETTING = "/public-pages/editorial-workflow/";
let status: string;
let note: string | null;
let enabled: boolean;
let live: boolean;
let draftSlug: string;

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  render(<PublicPagesManager />, { wrapper });
}
async function history() {
  setup();
  const row = (await screen.findByText("Présentation")).closest("tr") as HTMLElement;
  fireEvent.keyDown(within(row).getByRole("button", { name: "Actions" }), { key: "Enter" });
  fireEvent.click(await screen.findByText("publicPages.history"));
  await screen.findByText("Brouillon en cours");
}
const click = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const button = (name: string) => screen.queryByRole("button", { name });

describe("Pages publiques — relecture", () => {
  beforeEach(() => {
    [apiGet, apiPost, apiPut, toastError].forEach((m) => m.mockReset());
    auth.roles = ["DIRECTOR"];
    [status, note, enabled, live, draftSlug] = ["DRAFT", null, true, true, "presentation"];
    const version = () => ({ id: "v2", number: 2, status, title: "Brouillon en cours", author_name: "Ana", created_at: item.created_at });
    apiGet.mockImplementation(async (url: string) => {
      const data: Record<string, unknown> = {
        "/public-pages/": [item],
        "/public-pages/p1/": live && { ...item, content: [{ type: "text", title: "Contenu en ligne" }], meta_title: "SEO" },
        "/public-pages/p1/versions/": [version()],
        [DRAFT_URL]: {
          ...version(), snapshot: { title: "Brouillon en cours", slug: draftSlug, meta_title: "SEO", content: [{ type: "text", title: "Contenu relu" }] },
          revision: "r2", is_stale: false, note },
        [SETTING]: { enabled },
      };
      if (!data[url]) throw { response: { status: 500 } };
      return { data: data[url] };
    });
    apiPost.mockResolvedValue({ data: {} });
    apiPut.mockResolvedValue({ data: {} });
  });

  it("un brouillon se soumet et ne se publie pas directement", async () => {
    await history();
    await click("publicPages.submitReview");
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith(`${DRAFT_URL}submit/`, { revision: "r2" }));
    expect(button("publicPages.publishDraft")).not.toBeInTheDocument();
  });

  it("relire montre le contenu exact avant de valider cette révision", async () => {
    status = "IN_REVIEW";
    await history();
    await click("publicPages.review");
    expect(await screen.findByText("section : Contenu relu")).toBeInTheDocument();
    await click("publicPages.approve");
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith(`${DRAFT_URL}approve/`, { revision: "r2" }));
  });

  it("montre les changements que l'aperçu ne montre pas, avant de valider", async () => {
    [status, draftSlug] = ["IN_REVIEW", "nouvelle-adresse"];
    await history();
    await click("publicPages.review");
    const changes = await screen.findByRole("region", { name: "publicPages.changesTitle" });
    expect(within(changes).getByText("publicPages.changeAddress")).toBeInTheDocument();
    expect(within(changes).getByText("nouvelle-adresse")).toBeInTheDocument();
    expect(within(changes).getByText("publicPages.changeSections")).toBeInTheDocument();
    expect(within(changes).queryByText("publicPages.metaTitle")).not.toBeInTheDocument();
  });

  it("montre aussi les changements avant de publier", async () => {
    [status, draftSlug] = ["APPROVED", "nouvelle-adresse"];
    await history();
    await click("publicPages.publishDraft");
    const changes = await screen.findByRole("region", { name: "publicPages.changesTitle" });
    expect(within(changes).getByText("nouvelle-adresse")).toBeInTheDocument();
  });

  it("ne propose pas de valider si la page en ligne ne peut pas être comparée", async () => {
    [status, live] = ["IN_REVIEW", false];
    await history();
    await click("publicPages.review");
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.reviewError"));
    expect(button("publicPages.approve")).not.toBeInTheDocument();
  });

  it("explique pourquoi la dernière personne à modifier ne peut pas valider", async () => {
    status = "IN_REVIEW";
    apiPost.mockRejectedValue({ response: { status: 403 } });
    await history();
    await click("publicPages.review");
    await click("publicPages.approve");
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.approveForbidden"));
  });

  it("demander des corrections exige une explication", async () => {
    status = "IN_REVIEW";
    await history();
    await click("publicPages.review");
    expect(await screen.findByRole("button", { name: "publicPages.requestChanges" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("publicPages.reviewNote"), { target: { value: "  Corriger l'adresse " } });
    await click("publicPages.requestChanges");
    await waitFor(() => expect(apiPost).toHaveBeenCalledWith(
      `${DRAFT_URL}request-changes/`, { revision: "r2", note: "Corriger l'adresse" }));
  });

  it("affiche l'explication reçue", async () => {
    note = "Corriger l'adresse";
    await history();
    expect(await screen.findByText(/Corriger l'adresse/)).toBeInTheDocument();
  });

  it("un brouillon validé se publie", async () => {
    status = "APPROVED";
    await history();
    expect(await screen.findByRole("button", { name: "publicPages.publishDraft" })).toBeInTheDocument();
    expect(button("publicPages.submitReview")).not.toBeInTheDocument();
  });

  it.each(["DRAFT", "IN_REVIEW", "APPROVED"])("relecture désactivée : un brouillon %s se publie directement", async (value) => {
    [status, enabled] = [value, false];
    await history();
    expect(await screen.findByRole("button", { name: "publicPages.publishDraft" })).toBeInTheDocument();
    expect(button("publicPages.submitReview")).not.toBeInTheDocument();
    expect(button("publicPages.restoreVersion")).not.toBeInTheDocument();
  });

  it("le personnel ne voit aucune action de relecture", async () => {
    auth.roles = ["STAFF"];
    status = "IN_REVIEW";
    await history();
    for (const name of ["review", "submitReview", "publishDraft"]) expect(button(`publicPages.${name}`)).not.toBeInTheDocument();
  });

  it("un enregistrement direct refusé est expliqué", async () => {
    apiPut.mockRejectedValue({ response: { status: 409 } });
    setup();
    fireEvent.click(await screen.findByRole("switch"));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith("publicPages.directChangeRefused"));
  });

  it("l'administration active la relecture après avoir lu ses conséquences", async () => {
    auth.roles = ["TENANT_ADMIN"];
    enabled = false;
    setup();
    await click("publicPages.workflowSetting");
    expect(await screen.findByText("publicPages.workflowTwoPeople")).toBeInTheDocument();
    expect(apiPut).not.toHaveBeenCalled();
    await click("publicPages.workflowEnable");
    await waitFor(() => expect(apiPut).toHaveBeenCalledWith(SETTING, { enabled: true }));
  });

  it("l'administration peut la désactiver", async () => {
    auth.roles = ["TENANT_ADMIN"];
    setup();
    await click("publicPages.workflowSetting");
    await click("publicPages.workflowDisable");
    await waitFor(() => expect(apiPut).toHaveBeenCalledWith(SETTING, { enabled: false }));
  });

  it.each(["DIRECTOR", "STAFF"])("%s ne voit pas le réglage", async (role) => {
    auth.roles = [role];
    setup();
    await screen.findByText("Présentation");
    expect(button("publicPages.workflowSetting")).not.toBeInTheDocument();
  });
});
