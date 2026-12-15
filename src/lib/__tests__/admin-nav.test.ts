import { Home } from "lucide-react";
import { describe, expect, it } from "vitest";
import { currentPlace, deniedPage, visibleAreas, type NavArea } from "@/lib/admin-nav";

const item = (href: string, permission?: NavArea["groups"][0]["items"][0]["permission"]) => ({ href, label: href, icon: Home, permission });
const areas: NavArea[] = [
  { id: "home", title: "Accueil", icon: Home, titleConfigId: "overview", groups: [
    { id: "overview", configId: "overview", title: "Vue", asTabs: true, items: [item("/e/admin"), item("/e/admin/analytics")] }] },
  { id: "students", title: "Élèves", icon: Home, groups: [
    { id: "records", configId: "academic", title: "Dossiers", asTabs: true, items: [item("/e/admin/students", "students:read")] },
    { id: "life", configId: "life", title: "Vie scolaire", items: [item("/e/admin/clubs"), item("/e/admin/security", "tenant:manage")] }] },
];
const all = { roles: ["SECRETARY" as const], menuConfig: {}, isPathEnabled: () => true };

describe("visibleAreas", () => {
  it("retire les pages sans droit, hors module, et les rubriques vides", () => {
    const visible = visibleAreas(areas, { ...all, roles: ["ALUMNI"], isPathEnabled: (href) => !href.includes("clubs") });
    expect(visible.map((area) => area.id)).toEqual(["home"]);
    expect(visibleAreas(areas, all)[1].groups[1].items.map((i) => i.href)).toEqual(["/e/admin/clubs"]);
  });

  it("respecte les noms et les masquages déjà enregistrés par l'école", () => {
    const visible = visibleAreas(areas, { ...all, menuConfig: {
      overview: { enabled: true, label: "Pilotage" }, academic: { enabled: false }, life: { enabled: true, label: "Clubs & co" },
    } });
    expect(visible[0].title).toBe("Pilotage");
    expect(visible[1].title).toBe("Élèves");
    expect(visible[1].groups.map((group) => group.title)).toEqual(["Clubs & co"]);
  });
});

describe("currentPlace", () => {
  const place = (path: string) => currentPlace(path, areas, "/e/admin");
  it("trouve la rubrique d'une page et de ses sous-pages", () => {
    expect(place("/e/admin/")).toMatchObject({ href: "/e/admin", area: { id: "home" } });
    expect(place("/e/admin/students/42")).toMatchObject({ href: "/e/admin/students", area: { id: "students" } });
  });
  it("n'ouvre pas l'accueil pour une page hors menu", () => {
    expect(place("/e/admin/profile")).toEqual({ href: undefined, area: undefined });
  });
});

describe("deniedPage", () => {
  it("refuse une page du menu ouverte par son adresse sans la permission qui l'affiche", () => {
    expect(deniedPage("/e/admin/security", areas, ["SECRETARY"], "/e/admin")?.href).toBe("/e/admin/security");
    expect(deniedPage("/e/admin/security/", areas, ["TENANT_ADMIN"], "/e/admin")).toBeNull();
  });
  it("laisse passer les pages permises, les pages sans permission et les pages hors menu", () => {
    expect(deniedPage("/e/admin/students/42", areas, ["SECRETARY"], "/e/admin")).toBeNull();
    expect(deniedPage("/e/admin/clubs", areas, ["PARENT"], "/e/admin")).toBeNull();
    expect(deniedPage("/e/admin/profile", areas, ["SECRETARY"], "/e/admin")).toBeNull();
  });
});
