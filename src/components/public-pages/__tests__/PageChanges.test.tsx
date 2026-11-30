import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import { PageChanges, changedFields, sectionsChanged } from "../PageChanges";

const live = {
  title: "T", slug: "s", page_type: "ABOUT", template: "default", show_in_nav: true, nav_label: null, meta_title: "SEO",
  meta_description: "", primary_color: null, secondary_color: "#445566", content: [{ type: "text", content: "a" }],
};

describe("Différences d'une page publique", () => {
  it.each([
    ["title", "X"], ["slug", "x"], ["page_type", "CUSTOM"], ["template", "modern"], ["show_in_nav", false], ["nav_label", "X"],
    ["meta_title", null], ["meta_description", "X"], ["primary_color", "#112233"], ["secondary_color", null],
  ])("signale le champ %s", (field, value) => {
    expect(changedFields(live, { ...live, [field]: value })).toEqual([field]);
  });

  it("ne distingue pas vide, null et absent", () => {
    expect(changedFields(live, { ...live, nav_label: "", meta_description: null, primary_color: undefined })).toEqual([]);
  });

  it("ne signale pas un champ que le brouillon ne contient pas", () => {
    expect(changedFields(live, { title: "T" })).toEqual([]);
    expect(sectionsChanged(live, { title: "T" })).toBe(false);
  });

  it("signale un changement de sections, même à nombre égal", () => {
    expect(sectionsChanged(live, { ...live, content: [{ type: "text", content: "b" }] })).toBe(true);
    expect(sectionsChanged(live, live)).toBe(false);
    expect(sectionsChanged({ content: {} }, { content: [] })).toBe(false);
  });

  it("indique qu'il n'y a aucun changement", () => {
    render(<PageChanges live={live} draft={live} />);
    expect(screen.getByText("publicPages.changesNone")).toBeInTheDocument();
  });

  it("affiche l'ancienne et la nouvelle valeur, sans interpréter de balise", () => {
    const { container } = render(<PageChanges live={live} draft={{ ...live, show_in_nav: false, title: "<img src=x>" }} />);
    expect(screen.getByText("<img src=x>")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("publicPages.yes")).toBeInTheDocument();
    expect(screen.getByText("publicPages.changeNo")).toBeInTheDocument();
  });
});
