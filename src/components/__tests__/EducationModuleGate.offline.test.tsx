import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EducationModuleGate } from "@/components/EducationModuleGate";

const state = vi.hoisted(() => ({ loading: false, error: null as Error | null, data: undefined as unknown, enabled: false, refetch: vi.fn() }));
vi.mock("@/hooks/useEducationModules", () => ({ useEducationModules: () => ({
  isLoading: state.loading, error: state.error, data: state.data, refetch: state.refetch,
  isModuleEnabled: () => state.enabled, isPathInScope: () => true,
}) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const visit = (path: string) => render(<MemoryRouter initialEntries={[path]}><EducationModuleGate><p>Contenu de la page</p></EducationModuleGate></MemoryRouter>);
const setOnline = (v: boolean) => Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => v });

describe("EducationModuleGate sans réseau (V15)", () => {
  beforeEach(() => { state.loading = true; state.error = null; state.data = undefined; state.enabled = false; state.refetch.mockReset(); });
  afterEach(() => setOnline(true));

  it("ouvre la page Présences hors ligne quand la configuration n'a jamais été reçue", () => {
    setOnline(false);
    visit("/ecole/teacher/attendance");
    expect(screen.getByText("Contenu de la page")).toBeVisible();
  });

  it("affiche un message clair (pas de chargement sans fin) pour les autres modules hors ligne", () => {
    setOnline(false);
    visit("/ecole/admin/library");
    expect(screen.getByRole("alert")).toHaveTextContent("educationModules.offlineUnavailable");
    expect(screen.queryByText("Contenu de la page")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("n'ouvre pas les autres pages du module Présences (badges, scan) hors ligne", () => {
    setOnline(false);
    visit("/ecole/admin/badges");
    expect(screen.getByRole("alert")).toHaveTextContent("educationModules.offlineUnavailable");
    expect(screen.queryByText("Contenu de la page")).toBeNull();
  });

  it("reste fermé en ligne tant que la configuration charge, même pour Présences", () => {
    setOnline(true);
    visit("/ecole/teacher/attendance");
    expect(screen.getByRole("status")).toBeVisible();
    expect(screen.queryByText("Contenu de la page")).toBeNull();
  });

  it("applique la configuration reçue, même hors ligne (module désactivé = bloqué)", () => {
    setOnline(false); state.loading = false; state.data = { enabled_modules: [] }; state.enabled = false;
    visit("/ecole/teacher/attendance");
    expect(screen.getByRole("alert")).toHaveTextContent("educationModules.disabledTitle");
    expect(screen.queryByText("Contenu de la page")).toBeNull();
  });

  it("redemande la configuration au retour du réseau quand elle n'a jamais été reçue", () => {
    setOnline(false); state.loading = false; state.error = new Error("Network Error");
    visit("/ecole/teacher/attendance");
    expect(state.refetch).not.toHaveBeenCalled();
    setOnline(true);
    act(() => { window.dispatchEvent(new Event("online")); });
    expect(state.refetch).toHaveBeenCalledTimes(1);
  });

  it("ne relance pas la requête au premier affichage en ligne", () => {
    setOnline(true);
    visit("/ecole/teacher/attendance");
    expect(state.refetch).not.toHaveBeenCalled();
  });
});
