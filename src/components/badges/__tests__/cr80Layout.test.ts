import { describe, expect, it } from "vitest";
import {
  A4_HEIGHT_MM, A4_MIN_MARGIN_MM, A4_WIDTH_MM, CR80_LONG_MM, CR80_SHORT_MM,
  a4SheetLayout, cardSize, cutLines, paginate, rectoCells, versoCells,
} from "../cr80Layout";

describe("cr80Layout (P15-L4)", () => {
  it("respecte les cotes ISO ID-1 dans les deux orientations", () => {
    expect(cardSize("landscape")).toEqual({ widthMm: 85.6, heightMm: 53.98 });
    expect(cardSize("portrait")).toEqual({ widthMm: 53.98, heightMm: 85.6 });
  });

  it("place 10 cartes paysage (2 × 5) et 9 cartes portrait (3 × 3) par planche A4", () => {
    expect(a4SheetLayout("landscape")).toMatchObject({ cols: 2, rows: 5, perPage: 10 });
    expect(a4SheetLayout("portrait")).toMatchObject({ cols: 3, rows: 3, perPage: 9 });
  });

  it.each(["landscape", "portrait"] as const)("centre la grille %s et garde la marge minimale", (o) => {
    const l = a4SheetLayout(o);
    expect(l.offsetXMm).toBeGreaterThanOrEqual(A4_MIN_MARGIN_MM);
    expect(l.offsetYMm).toBeGreaterThanOrEqual(A4_MIN_MARGIN_MM);
    expect(l.offsetXMm * 2 + l.cols * l.card.widthMm).toBeCloseTo(A4_WIDTH_MM, 1);
    expect(l.offsetYMm * 2 + l.rows * l.card.heightMm).toBeCloseTo(A4_HEIGHT_MM, 1);
  });

  it("trace un repère de coupe par bord de colonne et de rangée", () => {
    const l = a4SheetLayout("landscape");
    const { xs, ys } = cutLines(l);
    expect(xs).toHaveLength(3);
    expect(ys).toHaveLength(6);
    expect(xs[1] - xs[0]).toBeCloseTo(CR80_LONG_MM, 2);
    expect(ys[1] - ys[0]).toBeCloseTo(CR80_SHORT_MM, 2);
  });

  it("découpe en pages, la dernière incomplète", () => {
    expect(paginate([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]]);
    expect(paginate([], 10)).toEqual([]);
    expect(() => paginate([1], 0)).toThrow();
  });

  it("inverse chaque rangée au verso pour un retournement sur le bord long", () => {
    expect(rectoCells(["a", "b", "c"], 2, 2)).toEqual(["a", "b", "c", null]);
    expect(versoCells(["a", "b", "c"], 2, 2)).toEqual(["b", "a", null, "c"]);
  });
});
