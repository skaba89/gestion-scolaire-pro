import { describe, expect, it } from "vitest";
import { withDelay } from "../kioskQueue";

const now = Date.parse("2026-12-01T10:00:00Z");
const base = { qr_payload: "SF-FICTIF", direction: "IN" };

describe("withDelay (P15-L6)", () => {
  it("transmet la durée écoulée depuis le scan, jamais l'heure de la tablette", () => {
    expect(withDelay({ ...base, scanned_at: "2026-12-01T08:00:00Z" }, now)).toEqual({ ...base, delay_seconds: 7200 });
  });
  it("ne donne jamais un délai négatif et accepte une date illisible", () => {
    expect(withDelay({ ...base, scanned_at: "2026-12-01T10:00:05Z" }, now)).toEqual({ ...base, delay_seconds: 0 });
    expect(withDelay({ ...base, scanned_at: "?" }, now)).toEqual({ ...base, delay_seconds: 0 });
  });
  it("laisse intact un scan mis en file avant cette version", () => {
    expect(withDelay(base, now)).toEqual(base);
  });
});
