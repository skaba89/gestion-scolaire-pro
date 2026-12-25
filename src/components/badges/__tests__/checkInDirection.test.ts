import { describe, expect, it } from "vitest";
import { nextCheckInType } from "../checkInDirection";

describe("nextCheckInType", () => {
  it("après une entrée (IN), propose une sortie", () => {
    expect(nextCheckInType("IN")).toBe("EXIT");
  });
  it("après une sortie (OUT), propose une entrée", () => {
    expect(nextCheckInType("OUT")).toBe("ENTRY");
  });
  it("sans mouvement précédent, propose une entrée", () => {
    expect(nextCheckInType(undefined)).toBe("ENTRY");
    expect(nextCheckInType(null)).toBe("ENTRY");
  });
  it("ignore l'ancien champ check_in_type, que l'API ne renvoie pas", () => {
    expect(nextCheckInType("ENTRY")).toBe("ENTRY");
  });
});
