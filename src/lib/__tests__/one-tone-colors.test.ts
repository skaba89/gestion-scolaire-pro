import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// tailwind.config.ts réduit ces couleurs à une seule teinte : « bg-emerald-600 »
// n'existe pas. Avec un texte blanc, le message devient invisible.
const INVISIBLE = /\b(?:bg|from)-(?:emerald|amber|sky|teal|coral|purple|rose)-\d{2,3}\b[^"'`]*\btext-white\b/;

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "__tests__" ? [] : sources(path);
    return entry.name.endsWith(".tsx") ? [path] : [];
  });
}

describe("couleurs à une seule teinte", () => {
  it("aucun texte blanc sur un fond qui n'existe pas", () => {
    const found = sources("src").flatMap((path) =>
      readFileSync(path, "utf-8").split("\n").flatMap((line, i) => (INVISIBLE.test(line) ? [`${path}:${i + 1}`] : [])));
    expect(found).toEqual([]);
  });
});
