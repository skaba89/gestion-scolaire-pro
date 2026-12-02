/**
 * TENANT-CONTEXT-01 : après un passage par l'adresse d'une autre école, les écrans ne reçoivent que
 * l'établissement de l'adresse, avec ses réglages quand c'est celui du compte connecté.
 */
import React, { useEffect, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { TenantRoute } from "@/components/TenantRoute";

const state = vi.hoisted(() => ({
  auth: { tenant: null as unknown },
  initial: null as unknown,
  context: null as unknown as React.Context<unknown>,
}));

vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => state.auth }));
vi.mock("@/contexts/TenantContext", async () => {
  const react = await vi.importActual<typeof import("react")>("react");
  state.context = react.createContext<unknown>(null);
  return { useTenant: () => react.useContext(state.context) };
});
vi.mock("@/hooks/usePublicTenant", () => ({
  usePublicTenant: (slug?: string) => ({ data: PUBLIC.find((school) => school.slug === slug), isLoading: false }),
}));
vi.mock("@/components/SubscriptionGate", () => ({
  SubscriptionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

// Les fiches publiques n'ont pas de réglages.
const PUBLIC = [{ id: "t-own", slug: "temoin" }, { id: "t-other", slug: "autre" }];
const OWN = { id: "t-own", slug: "temoin", settings: { onboarding_completed: true, theme: "x" } };

interface Seen { url?: string; slug?: string; hasSettings: boolean }
let seen: Seen[] = [];
let go: (path: string) => void = () => undefined;

// Comme AdminLayout : lit l'établissement dans un effet.
function Screen() {
  const { tenantSlug } = useParams();
  const { tenant } = React.useContext(state.context) as { tenant: typeof OWN | null };
  useEffect(() => {
    seen.push({ url: tenantSlug, slug: tenant?.slug, hasSettings: Boolean(tenant?.settings) });
  }, [tenantSlug, tenant]);
  return <p>Écran {tenantSlug}</p>;
}

function App() {
  const [tenant, setCurrentTenant] = useState<unknown>(state.initial);
  go = useNavigate();
  return (
    <state.context.Provider value={{ tenant, setCurrentTenant, isLoading: false }}>
      <Routes>
        <Route path="/:tenantSlug/admin" element={<TenantRoute><Screen /></TenantRoute>} />
      </Routes>
    </state.context.Provider>
  );
}

const open = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
const visit = (path: string) => act(async () => { go(path); });

beforeEach(() => {
  seen = [];
  state.auth = { tenant: OWN };
  state.initial = OWN;
});

describe("TenantRoute — retour sur son établissement", () => {
  it("rend la fiche complète, avec les réglages", async () => {
    open("/autre/admin");
    await visit("/temoin/admin");
    expect(await screen.findByText("Écran temoin")).toBeInTheDocument();
    expect(seen.at(-1)).toEqual({ url: "temoin", slug: "temoin", hasSettings: true });
  });

  it("ne montre jamais à un écran l'établissement d'une autre adresse, même un instant", async () => {
    open("/autre/admin");
    await visit("/temoin/admin");
    await visit("/autre/admin");
    expect(await screen.findByText("Écran autre")).toBeInTheDocument();
    expect(seen.filter((s) => s.url !== s.slug)).toEqual([]);
  });

  it("ne montre jamais son établissement sans réglages, même un instant", async () => {
    open("/autre/admin");
    await visit("/temoin/admin");
    expect(seen.filter((s) => s.slug === "temoin" && !s.hasSettings)).toEqual([]);
  });
});

describe("TenantRoute — comportement conservé", () => {
  it("un visiteur non connecté reçoit la fiche publique", async () => {
    state.auth = { tenant: null };
    state.initial = null;
    open("/temoin/admin");
    expect(await screen.findByText("Écran temoin")).toBeInTheDocument();
    expect(seen.at(-1)).toEqual({ url: "temoin", slug: "temoin", hasSettings: false });
  });

  it("un compte sur une autre école n'y reçoit que la fiche publique", async () => {
    open("/autre/admin");
    expect(await screen.findByText("Écran autre")).toBeInTheDocument();
    expect(seen.at(-1)).toEqual({ url: "autre", slug: "autre", hasSettings: false });
  });

  it("une visite directe de son établissement garde le contexte en place", async () => {
    open("/temoin/admin");
    expect(await screen.findByText("Écran temoin")).toBeInTheDocument();
    expect(seen).toEqual([{ url: "temoin", slug: "temoin", hasSettings: true }]);
  });

  it("une adresse inconnue n'affiche pas l'écran", () => {
    state.initial = null;
    open("/inconnue/admin");
    expect(screen.queryByText("Écran inconnue")).not.toBeInTheDocument();
    expect(seen).toEqual([]);
  });
});
