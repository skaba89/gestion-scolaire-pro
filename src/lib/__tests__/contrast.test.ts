import { expect, it } from "vitest";
import { readableForeground } from "../contrast";

it("met du texte clair sur fond foncé et inversement", () => {
  expect(readableForeground("215 16% 47%")).toBe("0 0% 100%"); // ardoise : texte noir illisible avant
  expect(readableForeground("217 91% 60%")).toBe("0 0% 100%"); // bleu principal : inchangé
  expect(readableForeground("220 14% 96%")).toBe("222 47% 11%");
  expect(readableForeground("45 93% 58%")).toBe("222 47% 11%"); // jaune
  expect(readableForeground("rouge")).toBeNull();
});
