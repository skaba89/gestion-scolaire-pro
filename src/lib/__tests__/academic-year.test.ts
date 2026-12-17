import { describe, expect, it } from "vitest";
import { defaultAcademicYearName } from "@/lib/academic-year";

describe("defaultAcademicYearName (même règle que le serveur)", () => {
  it("décembre 2026 → 2026-2027", () => expect(defaultAcademicYearName(new Date(2026, 11, 16))).toBe("2026-2027"));
  it("août 2026 → 2026-2027", () => expect(defaultAcademicYearName(new Date(2026, 7, 1))).toBe("2026-2027"));
  it("juillet 2026 → 2025-2026", () => expect(defaultAcademicYearName(new Date(2026, 6, 31))).toBe("2025-2026"));
});
