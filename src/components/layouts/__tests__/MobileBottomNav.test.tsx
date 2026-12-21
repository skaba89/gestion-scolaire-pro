import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Home } from "lucide-react";
import { MobileBottomNav } from "@/components/layouts/MobileBottomNav";

const policy = vi.hoisted(() => ({ isPathEnabled: vi.fn<(path: string) => boolean>() }));
vi.mock("@/hooks/useEducationModules", () => ({ useEducationModules: () => policy }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "school-1" } }) }));

const items = [
  { href: "/ecole/teacher", label: "Accueil", icon: Home },
  { href: "/ecole/teacher/classes", label: "Classes", icon: Home },
];

const visit = () => render(
  <MemoryRouter initialEntries={["/ecole/teacher/classes/123"]}>
    <MobileBottomNav items={items} />
  </MemoryRouter>,
);

describe("navigation mobile accessible", () => {
  beforeEach(() => policy.isPathEnabled.mockReset().mockReturnValue(true));

  it("annonce uniquement le lien actif le plus précis au lecteur d'écran", () => {
    visit();
    const active = screen.getByRole("link", { name: "Classes", current: "page" });
    expect(active).toBeVisible();
    expect(screen.getByRole("link", { name: "Accueil" })).not.toHaveAttribute("aria-current");
    expect(screen.getAllByRole("link", { current: "page" })).toHaveLength(1);
  });

  it("ne crée pas de barre de navigation fixe vide lorsque tous les liens sont masqués", () => {
    policy.isPathEnabled.mockReturnValue(false);
    visit();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("conserve le filtrage existant des liens", () => {
    policy.isPathEnabled.mockImplementation((path) => path === items[0].href);
    visit();
    expect(screen.getByRole("link", { name: "Accueil", current: "page" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Classes" })).not.toBeInTheDocument();
  });
});
