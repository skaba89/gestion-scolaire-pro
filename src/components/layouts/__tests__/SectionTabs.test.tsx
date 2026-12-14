import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Home } from "lucide-react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import type { NavArea } from "@/lib/admin-nav";
import { SectionTabs } from "../SectionTabs";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string, o?: { section: string }) => (o ? `${key} ${o.section}` : key) }) }));

const item = (label: string) => ({ href: `/e/admin/${label}`, label, icon: Home });
const area: NavArea = { id: "teaching", title: "Enseignement", icon: Home, groups: [
  { id: "main", configId: "main", title: "Principal", asTabs: true, items: [item("notes"), item("bulletins")] },
  { id: "structure", configId: "structure", title: "Structure", items: [item("classes"), item("niveaux")] },
  { id: "one", configId: "one", title: "Apprentissage", items: [item("cours")] },
] };
const show = (shown: NavArea, href?: string) => render(<MemoryRouter><SectionTabs area={shown} currentHref={href} /></MemoryRouter>);

it("affiche les pages principales en onglets et les autres dans une liste", async () => {
  show(area, "/e/admin/classes");
  const nav = screen.getByRole("navigation", { name: "nav.sectionPages Enseignement" });
  expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(["notes", "bulletins", "cours"]);
  await userEvent.click(within(nav).getByRole("button", { name: /Structure.*classes/ }));
  expect(screen.getByRole("menuitem", { name: "classes" })).toHaveAttribute("aria-current", "page");
  expect(screen.getByRole("menuitem", { name: "niveaux" })).toHaveAttribute("href", "/e/admin/niveaux");
});

it("ne s'affiche pas pour une rubrique d'une seule page", () => {
  const { container } = show({ ...area, groups: [area.groups[2]] });
  expect(container).toBeEmptyDOMElement();
});
