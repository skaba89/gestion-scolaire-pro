import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { DEFAULT_PALETTE, chosenColor } from "@/lib/palette";

describe("chosenColor", () => {
  it("laisse la palette s'appliquer pour les valeurs par défaut, nouvelles ou anciennes", () => {
    for (const value of [undefined, null, "", DEFAULT_PALETTE.primary_color, "#3B82F6", "#17324F"]) {
      expect(chosenColor("primary_color", value)).toBeNull();
    }
  });
  it("garde la couleur choisie par l'école", () => {
    expect(chosenColor("primary_color", "#7a1f3d")).toBe("#7a1f3d");
    expect(chosenColor("accent_color", "#3b82f6")).toBe("#3b82f6");
  });
});

/** Contraste WCAG entre deux variables « H S% L% » d'index.css. */
const css = readFileSync(resolve(process.cwd(), "src/index.css"), "utf8");
const [light, dark] = [css.slice(css.indexOf(":root {"), css.indexOf(".dark {")), css.slice(css.indexOf(".dark {"), css.indexOf("@layer base", css.indexOf(".dark {")))];
const luminance = (block: string, name: string) => {
  const match = new RegExp(`--${name}: (\\d+) (\\d+)% ([\\d.]+)%;`).exec(block) ?? new RegExp(`--${name}: (\\d+) (\\d+)% ([\\d.]+)%;`).exec(light);
  if (!match) throw new Error(name);
  const [h, s, l] = [Number(match[1]), Number(match[2]) / 100, Number(match[3]) / 100];
  const channel = (n: number) => {
    const k = (n + h / 30) % 12;
    const v = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(8) + 0.0722 * channel(4);
};

describe.each([["clair", light], ["sombre", dark]])("contraste de la palette, thème %s", (_name, block) => {
  it.each([
    ["foreground", "background"], ["muted-foreground", "background"], ["muted-foreground", "muted"],
    ["primary-foreground", "primary"], ["primary", "background"], ["accent-foreground", "accent"], ["accent", "background"],
    ["warning-foreground", "warning"], ["warning-text", "background"], ["success-foreground", "success"], ["success", "background"],
    ["info-foreground", "info"], ["destructive-foreground", "destructive"], ["destructive", "background"],
    ["sidebar-foreground", "sidebar-background"], ["sidebar-foreground", "sidebar-accent"],
  ])("%s sur %s atteint 4,5:1", (text, surface) => {
    const [a, b] = [luminance(block, text), luminance(block, surface)].sort((x, y) => y - x);
    expect((a + 0.05) / (b + 0.05)).toBeGreaterThanOrEqual(4.5);
  });
});
