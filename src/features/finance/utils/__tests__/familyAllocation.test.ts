import { describe, expect, it } from "vitest";
import { allocatedTotal, allocateOldestFirst } from "../familyAllocation";

const invoice = (id: string, remaining: number, due_date: string | null) =>
    ({ id, invoice_number: id, currency: "GNF", remaining, overdue: 0, due_date });
const invoices = [invoice("b", 50, "2026-12-01"), invoice("a", 60, "2026-11-01"), invoice("c", 10, null)];

describe("allocateOldestFirst", () => {
    it("solde la plus ancienne échéance d'abord", () => {
        expect(allocateOldestFirst(75, invoices)).toEqual({ a: 60, b: 15, c: 0 });
    });
    it("ne dépasse jamais un solde : le surplus reste visible", () => {
        expect(allocatedTotal(allocateOldestFirst(500, invoices))).toBe(120);
    });
    it("reste exact avec des centimes", () => {
        const parts = allocateOldestFirst(0.3, [invoice("a", 0.1, "2026-01-01"), invoice("b", 0.2, "2026-02-01")]);
        expect([parts, allocatedTotal(parts)]).toEqual([{ a: 0.1, b: 0.2 }, 0.3]);
    });
    it("ignore une saisie vide ou négative", () => {
        expect([NaN, -5].map((v) => allocatedTotal(allocateOldestFirst(v, invoices)))).toEqual([0, 0]);
    });
});
