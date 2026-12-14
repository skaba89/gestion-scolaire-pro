import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/contexts/TenantContext", () => ({
  useTenant: () => ({ tenant: { name: "École témoin", type: "mixed", slug: "temoin", email: "" } }),
}));
vi.mock("@/components/settings/EducationModuleSettings", () => ({ EducationModuleSettings: () => null }));
vi.mock("@/components/settings/EducationCycleSettings", () => ({ EducationCycleSettings: () => <p>contenu cycles</p> }));
vi.mock("@/components/settings/EducationStaffCycleSettings", () => ({ EducationStaffCycleSettings: () => null }));
vi.mock("@/components/settings/EstablishmentSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/NotificationSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/GradingSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/AttendanceSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/FinanceSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/RoleManagement", () => ({ default: () => null }));
vi.mock("@/components/settings/ScheduleSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/MatriculeSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/PushNotificationSettings", () => ({ PushNotificationSettings: () => null }));
vi.mock("@/components/settings/SignatureSettings", () => ({ default: () => null }));
vi.mock("@/components/accessibility/AccessibilitySettings", () => ({ AccessibilitySettings: () => null }));
vi.mock("@/components/settings/SaaSSettings", () => ({ default: () => null }));
vi.mock("@/components/settings/BrandingSettings", () => ({ BrandingSettings: () => null }));
vi.mock("@/components/settings/SystemSettings", () => ({ SystemSettings: () => null }));
vi.mock("@/components/settings/LanguageSwitcher", () => ({ LanguageSwitcher: () => null }));
vi.mock("@/components/settings/MenuSettings", () => ({ MenuSettings: () => null }));
vi.mock("@/components/settings/SecuritySettings", () => ({ SecuritySettings: () => null }));
vi.mock("@/components/settings/PrivacySettings", () => ({ PrivacySettings: () => null }));
vi.mock("../Users", () => ({ default: () => null }));

import "@/i18n/config";
import { SETTINGS_GROUPS } from "@/lib/settings-sections";
import Settings from "../Settings";

const open = (path = "/ecole/admin/settings") =>
  render(<MemoryRouter initialEntries={[path]}><Settings /></MemoryRouter>);

describe("paramètres", () => {
  it("range les 21 réglages en 6 groupes, chacun avec un nom accessible", () => {
    open();
    const groups = screen.getAllByRole("region").slice(0, SETTINGS_GROUPS.length);
    expect(groups.flatMap((group) => within(group).getAllByRole("link"))).toHaveLength(21);
    expect(screen.getByRole("link", { name: "Cycles pédagogiques" })).toHaveAccessibleDescription(
      "Niveaux et personnel par cycle",
    );
  });

  it("cherche sans tenir compte des accents ni des majuscules", () => {
    open();
    const search = screen.getByRole("searchbox", { name: "Chercher un réglage" });
    fireEvent.change(search, { target: { value: "SECURITE" } });
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("aria-label"))).toEqual(["Sécurité"]);
    fireEvent.change(search, { target: { value: "zzz" } });
    fireEvent.click(screen.getByRole("button", { name: "Voir tous les réglages" }));
    expect(screen.getByRole("link", { name: "Cycles pédagogiques" })).toBeInTheDocument();
  });

  it("ouvre un réglage puis revient à la liste", () => {
    open();
    fireEvent.click(screen.getByRole("link", { name: "Cycles pédagogiques" }));
    expect(screen.getByText("contenu cycles")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Paramètres" }));
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
  });

  it("ouvre directement le réglage de l'adresse et ignore un nom inconnu", () => {
    const { unmount } = open("/ecole/admin/settings?section=cycles");
    expect(screen.getByRole("heading", { level: 1, name: "Cycles pédagogiques" })).toBeInTheDocument();
    unmount();
    open("/ecole/admin/settings?section=constructor");
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
  });
});
