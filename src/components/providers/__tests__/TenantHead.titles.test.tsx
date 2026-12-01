/** SEO-2 : un seul titre et une seule description par page, et rien de privé dans les moteurs. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, render, waitFor } from "@testing-library/react";
import { Helmet, HelmetProvider } from "react-helmet-async";
import { MemoryRouter, useNavigate, type NavigateFunction } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { state } = vi.hoisted(() => ({ state: { tenant: null as null | { slug: string; name?: string } } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: state.tenant }) }));
vi.mock("@/hooks/useSettings", () => ({ useSettings: () => ({ settings: null }) }));
vi.mock("@/hooks/usePublicTenant", () => ({
  usePublicTenant: (slug?: string) => ({ data: slug === "uls" ? { name: "Université La Source" } : undefined }),
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import { isPrivatePath, titledRoute } from "@/lib/pageHead";
import { TenantHead } from "../TenantHead";

const html = readFileSync(resolve(process.cwd(), "index.html"), "utf-8");
const contents = (selector: string) =>
  [...document.head.querySelectorAll<HTMLMetaElement>(selector)].map((m) => m.getAttribute("content"));
const title = (expected: string) => waitFor(() => expect(document.title).toBe(expected));

let go: NavigateFunction;
const Nav = () => {
  go = useNavigate();
  return null;
};
const show = (path: string, page?: React.ReactNode) =>
  render(
    <HelmetProvider>
      <MemoryRouter initialEntries={[path]}>
        <TenantHead />
        <Nav />
        {page}
      </MemoryRouter>
    </HelmetProvider>,
  );

describe("Titres et descriptions", () => {
  beforeEach(() => {
    state.tenant = null;
    document.title = "";
    // En-tête réel de la page servie.
    document.head.innerHTML = new DOMParser().parseFromString(html, "text/html").head.innerHTML;
  });

  it("une page d'école porte le nom de l'école, pas son identifiant technique", async () => {
    state.tenant = { slug: "uls", name: "Université La Source" };
    show("/contact/uls");
    await title("pageHead.contact — Université La Source");
  });

  it("une page qui déclare son titre l'emporte, même établissement connecté", async () => {
    state.tenant = { slug: "uls", name: "Université La Source" };
    show("/uls/pages/campus", (
      <Helmet>
        <title>Notre campus</title>
        <meta name="description" content="Description du campus" />
        <meta property="og:title" content="Notre campus" />
        <meta property="og:image" content="https://exemple.gn/logo.png" />
      </Helmet>
    ));
    await title("Notre campus");
    await waitFor(() => expect(contents('meta[name="description"]')).toEqual(["Description du campus"]));
    expect(contents('meta[property="og:title"]')).toEqual(["Notre campus"]);
    expect(contents('meta[property="og:image"]')).toEqual(["https://exemple.gn/logo.png"]);
    expect(contents('meta[property="og:image:width"]')).toEqual([]);
  });

  it.each(["/", "/annuaire", "/contact/uls", "/uls/admin"])("%s a un seul titre et une seule description", async (path) => {
    show(path);
    await waitFor(() => expect(document.title).not.toBe(""));
    for (const selector of ['meta[name="description"]', 'meta[property="og:title"]', 'meta[property="og:description"]']) {
      await waitFor(() => expect(contents(selector)).toHaveLength(1));
    }
    expect(document.head.querySelectorAll("title")).toHaveLength(1);
  });

  it("suit la navigation", async () => {
    show("/contact/uls");
    await title("pageHead.contact — Université La Source");
    act(() => go("/annuaire"));
    await title("pageHead.directory — Academy Guinée");
    act(() => go("/"));
    await title("Academy Guinée");
  });

  it("une école introuvable garde un titre lisible", async () => {
    show("/contact/inconnue");
    await title("pageHead.contact — Academy Guinée");
  });

  it("l'espace connecté porte le nom de l'école et n'est pas indexable", async () => {
    state.tenant = { slug: "uls", name: "Université La Source" };
    show("/uls/admin/students");
    await title("Université La Source");
    expect(contents('meta[name="robots"]')).toEqual(["noindex"]);
  });

  it("une page publique reste indexable après un passage par l'espace connecté", async () => {
    show("/uls/admin");
    await waitFor(() => expect(contents('meta[name="robots"]')).toEqual(["noindex"]));
    act(() => go("/ecole/uls"));
    await waitFor(() => expect(contents('meta[name="robots"]')).toEqual([]));
  });
});

describe("Adresses", () => {
  it.each([
    "/super-admin", "/super-admin/tenants", "/auth", "/app", "/reset-password", "/bootstrap", "/kiosk/uls", "/uls/admin",
    "/uls/parent/x", "/uls/teacher", "/uls/student", "/uls/alumni", "/uls/department", "/uls/login", "/uls/auth",
    "/inscription/uls/statut", "/inscription/uls/reinscription",
  ])("%s n'est pas indexable", (path) => expect(isPrivatePath(path)).toBe(true));

  it.each([
    "/", "/annuaire", "/ecole/uls", "/uls", "/ecole/uls/offre", "/uls/pages/admin", "/inscription", "/inscription/uls",
    "/contact/uls", "/app-ecole", "/authentique", "/admissions/uls",
  ])("%s est indexable", (path) => expect(isPrivatePath(path)).toBe(false));

  it.each([
    ["/ecole/uls/offre", "offer", "uls"], ["/inscription", "register", undefined], ["/inscription/uls", "enrollment", "uls"],
    ["/inscription/uls/statut", "applicationStatus", "uls"], ["/contact/uls/", "contact", "uls"],
  ])("%s → %s", (path, key, slug) => expect(titledRoute(path)).toEqual({ key, slug }));

  it.each(["/", "/ecole/uls", "/uls", "/uls/pages/contact", "/uls/admin"])("%s garde son propre titre", (path) =>
    expect(titledRoute(path)).toBeNull());
});
