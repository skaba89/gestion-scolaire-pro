/**
 * P0-01 (FINAL99 V2) : le Super Admin qui ouvre l'adresse d'un établissement
 * (/<slug>/admin) recevait « Tenant introuvable » (400) sur toutes les API de
 * l'établissement : le contexte React changeait, mais pas `last_tenant_id`,
 * d'où le client tire l'en-tête X-Tenant-ID. Après un établissement visité,
 * l'en-tête restait même celui de l'établissement précédent.
 *
 * Contrat : un écran ne s'affiche jamais avant que l'en-tête désigne
 * l'établissement de l'adresse.
 */
import React, { useEffect, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { TenantRoute } from "@/components/TenantRoute";

const state = vi.hoisted(() => ({
  auth: {} as Record<string, unknown>,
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

const PUBLIC = [
  { id: "11111111-1111-4111-8111-111111111111", slug: "ecole-a" },
  { id: "22222222-2222-4222-8222-222222222222", slug: "ecole-b" },
];

interface Seen { url?: string; slug?: string; header: string | null }
let seen: Seen[] = [];
let go: (path: string) => void = () => undefined;

// Comme un écran qui lance ses requêtes au montage : l'en-tête doit déjà être le bon.
function Screen() {
  const { tenantSlug } = useParams();
  const { tenant } = React.useContext(state.context) as { tenant: { slug: string } | null };
  seen.push({ url: tenantSlug, slug: tenant?.slug, header: localStorage.getItem("last_tenant_id") });
  useEffect(() => undefined, [tenantSlug]);
  return <p>Écran {tenantSlug}</p>;
}

function App() {
  const [tenant, setCurrentTenant] = useState<unknown>(null);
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
const idOf = (slug: string) => PUBLIC.find((s) => s.slug === slug)!.id;

// vitest.setup.ts remplace localStorage par des fonctions vides : stockage réel en mémoire ici.
const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.mocked(localStorage.getItem).mockImplementation((k: string) => store.get(k) ?? null);
  vi.mocked(localStorage.setItem).mockImplementation((k: string, v: string) => { store.set(k, String(v)); });
  vi.mocked(localStorage.removeItem).mockImplementation((k: string) => { store.delete(k); });
  seen = [];
  state.auth = { user: { id: "plateforme" }, tenant: null, isLoading: false, isSuperAdmin: () => true };
});

describe("TenantRoute — Super Admin sur l'adresse d'un établissement", () => {
  it("l'en-tête X-Tenant-ID désigne l'établissement de l'adresse dès le premier rendu de l'écran", async () => {
    open("/ecole-a/admin");
    expect(await screen.findByText("Écran ecole-a")).toBeInTheDocument();
    expect(seen.length).toBeGreaterThan(0);
    expect(seen.filter((s) => s.header !== idOf("ecole-a"))).toEqual([]);
  });

  it("un en-tête resté sur l'établissement précédent n'atteint jamais l'écran", async () => {
    localStorage.setItem("last_tenant_id", idOf("ecole-b"));
    open("/ecole-a/admin");
    expect(await screen.findByText("Écran ecole-a")).toBeInTheDocument();
    await visit("/ecole-b/admin");
    expect(await screen.findByText("Écran ecole-b")).toBeInTheDocument();
    expect(seen.filter((s) => s.header !== idOf(s.url!))).toEqual([]);
  });
});

describe("TenantRoute — les autres comptes ne touchent pas à l'en-tête", () => {
  it("un compte d'établissement sur une autre école ne réécrit pas last_tenant_id", async () => {
    state.auth = { user: { id: "u" }, tenant: null, isLoading: false, isSuperAdmin: () => false };
    localStorage.setItem("last_tenant_id", idOf("ecole-b"));
    open("/ecole-a/admin");
    await act(async () => undefined);
    expect(localStorage.getItem("last_tenant_id")).toBe(idOf("ecole-b"));
  });
});
