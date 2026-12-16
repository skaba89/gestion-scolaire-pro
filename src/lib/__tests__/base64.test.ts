import { describe, it, expect } from "vitest";
import { decodeBase64Utf8 } from "../base64";

const toBase64Utf8 = (s: string) => btoa(String.fromCharCode(...new TextEncoder().encode(s)));

describe("decodeBase64Utf8 (aperçu du bulletin, V27)", () => {
  it("restitue les accents et symboles d'un HTML encodé en UTF-8", () => {
    const html = "<h1>RÉPUBLIQUE DE GUINÉE</h1><p>Sékou · Français · Élèves — 4ᵉ</p>";
    expect(decodeBase64Utf8(toBase64Utf8(html))).toBe(html);
  });

  it("laisse intact un texte ASCII", () => {
    expect(decodeBase64Utf8(btoa("<p>Bulletin</p>"))).toBe("<p>Bulletin</p>");
  });
});
