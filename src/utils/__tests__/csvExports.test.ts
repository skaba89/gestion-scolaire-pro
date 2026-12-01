/**
 * CSV-EXPORTS-01 : aucun texte saisi ne devient une formule dans les exports de l'application, quel que
 * soit le séparateur du tableur.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { exportToCSV } from "../exportUtils";
import { sanitizeForCSV } from "@/lib/security";

const PAYLOADS = [
  "=HYPERLINK(1)", "+HYPERLINK(1)", "-HYPERLINK(1)", "@HYPERLINK(1)", " =HYPERLINK(1)", "\t=HYPERLINK(1)",
  "Awa;=HYPERLINK(1)", "Awa,=HYPERLINK(1)", "Awa\n=HYPERLINK(1)", "Awa\r=HYPERLINK(1)", 'Awa;"=HYPERLINK(1)"',
];

// Lecture d'un CSV comme un tableur : cellules entre guillemets, guillemets doublés.
function cells(text: string, delimiter: string): string[] {
  const out: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"' && cell === "") quoted = true;
    else if (c === delimiter || c === "\n" || c === "\r") { out.push(cell); cell = ""; }
    else cell += c;
  }
  return [...out, cell];
}
const formulas = (text: string) => [",", ";", "\t"].flatMap((d) => cells(text.replace(/^\uFEFF/, ""), d))
  .filter((c) => c.includes("HYPERLINK") && /^[\s"]*[=+\-@]/.test(c));

let file = "";
beforeEach(() => {
  file = "";
  vi.stubGlobal("Blob", class { constructor(parts: string[]) { file = parts.join(""); } });
  vi.stubGlobal("URL", { createObjectURL: () => "blob:x", revokeObjectURL: () => {} });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Exports élèves, utilisateurs et factures (outil commun)", () => {
  it.each(PAYLOADS)("neutralise %j", (payload) => {
    exportToCSV([{ nom: payload, autre: "x" }], "fichier");
    expect(file).toContain("HYPERLINK");
    expect(formulas(file)).toEqual([]);
  });

  it("conserve une valeur contenant guillemets et séparateurs", () => {
    exportToCSV([{ nom: 'Dit "Awa"; Bah', autre: "x" }], "fichier");
    expect(cells(file, ";")).toEqual(["\uFEFFnom", "autre", 'Dit "Awa"; Bah', "x"]);
  });

  it("laisse intacts les nombres et les textes ordinaires", () => {
    exportToCSV([{ a: -5, b: 150000.5, c: "-12.5", d: "Bah-Diallo", e: null, f: "a@b.gn" }], "fichier");
    expect(file.split("\n")[1]).toBe("-5;150000.5;-12.5;Bah-Diallo;;a@b.gn");
  });
});

describe("Exports avancés", () => {
  it.each(PAYLOADS)("neutralise %j", (payload) => {
    expect(formulas(`"${sanitizeForCSV(payload).replace(/"/g, '""')}"`)).toEqual([]);
  });
});

describe("Tous les fichiers qui produisent un CSV", () => {
  const root = resolve(process.cwd(), "src");
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "__tests__" ? [] : files(join(dir, e.name))) : /\.tsx?$/.test(e.name) ? [join(dir, e.name)] : []);
  // Modèles fixes, fichiers déjà produits par l'API, listes de types, ou protection propre déjà testée.
  const EXEMPT = ["UserImport.tsx", "DataImport.tsx", "MinistryDashboard.tsx", "AccountingExports.tsx", "file-security.ts",
    "CheckInHistory.tsx"];
  const producers = files(root).filter((f) => readFileSync(f, "utf-8").includes("text/csv"));

  it.each(producers.filter((f) => !EXEMPT.some((name) => f.endsWith(name))).map((f) => [f.slice(root.length + 1), f]))(
    "%s utilise la cellule sûre", (_name, path) => {
      expect(readFileSync(path, "utf-8")).toMatch(/\b(csvCell|sanitizeForCSV)\(/);
    });
});
