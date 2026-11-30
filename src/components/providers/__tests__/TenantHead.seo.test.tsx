/**
 * SEO-CANONICAL-01 / A11Y-ZOOM-01 : chaque page déclare sa propre adresse, et la page reste
 * agrandissable sur mobile.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, render } from "@testing-library/react";
import { HelmetProvider } from "react-helmet-async";
import { MemoryRouter, useNavigate, type NavigateFunction } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: null }) }));
vi.mock("@/hooks/useSettings", () => ({ useSettings: () => ({ settings: null }) }));

vi.mock("@/hooks/usePublicTenant", () => ({ usePublicTenant: () => ({ data: undefined }) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import { TenantHead } from "../TenantHead";

const html = readFileSync(resolve(process.cwd(), "index.html"), "utf-8");
const origin = window.location.origin;
const canonicals = () =>
  [...document.head.querySelectorAll<HTMLLinkElement>('link[rel="canonical"]')].map((l) => l.getAttribute("href"));
const ogUrls = () =>
  [...document.head.querySelectorAll<HTMLMetaElement>('meta[property="og:url"]')].map((m) => m.content);

let go: NavigateFunction;
const Nav = () => {
  go = useNavigate();
  return null;
};
const show = (path: string) =>
  render(
    <HelmetProvider>
      <MemoryRouter initialEntries={[path]}>
        <TenantHead />
        <Nav />
      </MemoryRouter>
    </HelmetProvider>,
  );

describe("En-tête des pages publiques", () => {
  afterEach(() => {
    document.head.querySelectorAll('link[rel="canonical"], meta[property="og:url"]').forEach((n) => n.remove());
  });

  it.each([
    ["/", "/"],
    ["/annuaire", "/annuaire"],
    ["/ecole/uls", "/ecole/uls"],
    ["/uls/pages/a-propos", "/uls/pages/a-propos"],
    ["/ecole/uls/", "/ecole/uls"],
  ])("%s déclare sa propre adresse", (path, expected) => {
    show(path);
    expect(canonicals()).toEqual([origin + expected]);
    expect(ogUrls()).toEqual([origin + expected]);
  });

  it("ne reprend ni les paramètres ni l'ancre (jetons, suivi)", () => {
    show("/ecole/uls?token=secret&utm_source=x#contact");
    expect(canonicals()).toEqual([`${origin}/ecole/uls`]);
    expect(ogUrls()).toEqual([`${origin}/ecole/uls`]);
  });

  it("suit la navigation sans créer de doublon", () => {
    show("/ecole/uls");
    act(() => go("/annuaire"));
    expect(canonicals()).toEqual([`${origin}/annuaire`]);
    expect(ogUrls()).toEqual([`${origin}/annuaire`]);
  });

  it("index.html ne fige pas l'adresse de toutes les pages", () => {
    expect(html).not.toMatch(/<link[^>]+rel="canonical"/);
    expect(html).not.toMatch(/property="og:url"/);
  });

  it("index.html laisse agrandir la page", () => {
    const viewport = html.match(/<meta\s+name="viewport"\s+content="([^"]*)"/)?.[1];
    expect(viewport).toContain("width=device-width");
    expect(viewport).not.toMatch(/user-scalable|maximum-scale/);
  });
});
