/** PAGES-LINK-01 : aucun lien saisi par un établissement n'est affiché, ni suivi d'office, sans filtre. */
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, waitFor } from "@testing-library/react";
import { HelmetProvider } from "react-helmet-async";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const { state } = vi.hoisted(() => ({ state: { website: "" } }));
vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn().mockResolvedValue({ data: [] }), post: vi.fn() } }));
vi.mock("axios", () => ({ default: { get: vi.fn(async () => ({ data: school() })) } }));
vi.mock("@/hooks/usePublicTenant", () => ({
  usePublicTenant: () => ({ data: school(), isLoading: false, isError: false }),
  useTenantByDomain: () => ({ data: undefined, isLoading: false, isError: false }),
}));

import { PublicFooter, RenderSection } from "@/pages/public/PublicPageView";
import Contact from "@/pages/public/Contact";
import EnrollmentHub from "@/pages/public/EnrollmentHub";
import TenantLanding from "@/pages/public/TenantLanding";
import { DefaultLandingTemplate } from "@/pages/public/landing/DefaultLandingTemplate";
import { PrimarySchoolTemplate } from "@/pages/public/landing/PrimarySchoolTemplate";
import { UniversityTemplate } from "@/pages/public/landing/UniversityTemplate";
import type { TenantLandingSettings, TenantPublicResponse } from "@/types/tenant";

const DANGEROUS = [
  "javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "java\nscript:alert(1)", "\u0001javascript:alert(1)",
  "data:text/html,<script>alert(1)</script>", "vbscript:x", "//evil.example", "/\\evil.example", "\\\\evil.example",
];

const settings = (link: string) => ({
  primary_color: "#1e3a5f", gallery: [], announcements: [], show_stats: true, show_programs: true, show_contact: true,
  facebook: link, instagram: link, youtube: link, twitter: link,
} as unknown as TenantLandingSettings);
function school(): TenantPublicResponse {
  return {
    id: "t1", name: "École Test", slug: "ecole", type: "primary", is_active: true, website: state.website, address: "Conakry",
    landing: settings(""),
  } as unknown as TenantPublicResponse;
}
const show = (children: ReactNode, path = "/") => render(
  <HelmetProvider>
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
    </QueryClientProvider>
  </HelmetProvider>,
);
const hrefs = (root: HTMLElement) => [...root.querySelectorAll("a")].map((a) => a.getAttribute("href") ?? "");
// Adresse telle que la comprendrait le navigateur.
const isDangerous = (href: string) => {
  const url = new URL(href, "https://plateforme.example/ecole");
  return !["http:", "https:", "mailto:", "tel:"].includes(url.protocol) || url.hostname === "evil.example";
};
const section = (type: string, link: string) => (
  <RenderSection
    section={{ type, title: "Titre", settings: { cta_label: "Un", cta_url: link, cta_label_2: "Deux", cta_url_2: link } }}
    primaryColor="#1e3a5f"
    secondaryColor="#3b82f6"
    tenantSlug="ecole"
  />
);

const PLACES: Array<[string, (link: string) => ReactNode]> = [
  ["bannière d'une page libre", (link) => section("hero", link)],
  ["appel à l'action d'une page libre", (link) => section("cta", link)],
  ["pied de page d'une page libre", (link) => (
    <PublicFooter
      tenantName="É"
      tenantSlug="ecole"
      primaryColor="#000000"
      secondaryColor="#000000"
      website={link}
      settings={settings("")}
    />
  )],
  ["modèle par défaut", () => <DefaultLandingTemplate tenant={school()} settings={settings("")} />],
  ["modèle université", () => <UniversityTemplate tenant={school()} settings={settings("")} />],
  ["modèle primaire", (link) => <PrimarySchoolTemplate tenant={school()} settings={settings(link)} />],
  ["page contact", () => <Routes><Route path="/contact/:tenantSlug" element={<Contact />} /></Routes>],
];

describe.each(PLACES)("Liens — %s", (_name, element) => {
  it.each(DANGEROUS)("neutralise %j", (link) => {
    state.website = link;
    const { container } = show(element(link), "/contact/ecole");
    expect(hrefs(container).filter(isDangerous)).toEqual([]);
  });

  it("garde un lien légitime", () => {
    state.website = "https://ecole.example/accueil";
    const { container } = show(element(state.website), "/contact/ecole");
    expect(hrefs(container)).toContain("https://ecole.example/accueil");
  });
});

describe("Portail d'inscription", () => {
  const visit = async (website: string) => {
    state.website = website;
    const { container } = show(
      <Routes><Route path="/inscription/:tenantSlug" element={<EnrollmentHub />} /></Routes>, "/inscription/ecole");
    await waitFor(() => expect(container.querySelector('a[target="_blank"]')).not.toBeNull());
    return hrefs(container);
  };

  it.each(DANGEROUS)("neutralise %j", async (link) => {
    expect((await visit(link)).filter(isDangerous)).toEqual([]);
  });

  it("garde un lien légitime", async () => {
    expect(await visit("https://ecole.example/accueil")).toContain("https://ecole.example/accueil");
  });
});

describe("Sections — liens internes et coordonnées conservés", () => {
  it.each(["/ecole/pages/campus", "/ecole#contact", "#contact", "?onglet=2", "mailto:a@b.gn", "tel:+224600000000"])("%s", (link) => {
    const { container } = show(section("hero", link));
    expect(hrefs(container).filter((h) => h === link)).toHaveLength(2);
  });
});

describe("Accueil d'école — redirection automatique vers le site externe", () => {
  const original = window.location;
  afterEach(() => Object.defineProperty(window, "location", { configurable: true, value: original }));

  function visit(website: string) {
    const visited: string[] = [];
    state.website = website;
    const location = {
      hostname: "localhost", pathname: "/ecole/ecole", origin: "http://localhost", search: "", hash: "",
      get href() { return "http://localhost/ecole/ecole"; },
      set href(value: string) { visited.push(value); },
    };
    Object.defineProperty(window, "location", { configurable: true, value: location });
    const { container } = show(<Routes><Route path="/ecole/:tenantSlug" element={<TenantLanding />} /></Routes>, "/ecole/ecole");
    return { visited, container };
  }

  it.each(DANGEROUS)("ne suit jamais %j", async (link) => {
    const { visited, container } = visit(link);
    await new Promise((done) => setTimeout(done, 50));
    expect(visited).toEqual([]);
    expect(hrefs(container).filter(isDangerous)).toEqual([]);
  });

  it.each([
    ["https://ecole.example", "https://ecole.example"],
    ["www.ecole.example/accueil", "https://www.ecole.example/accueil"],
  ])("suit un site légitime : %s", async (website, expected) => {
    const { visited } = visit(website);
    await waitFor(() => expect(visited).toContain(expected));
  });
});
