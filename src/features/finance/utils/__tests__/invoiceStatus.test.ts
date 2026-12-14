import { describe, expect, it } from "vitest";
import { displayInvoiceStatus } from "../invoiceStatus";

const TODAY = "2026-12-14";
const base = { status: "PENDING", due_date: "2026-12-01", total_amount: 100, paid_amount: 0 };

describe("displayInvoiceStatus", () => {
    it.each([
        ["en attente et échue", {}, "OVERDUE"],
        ["payée en partie et échue", { status: "PARTIAL", paid_amount: 40 }, "OVERDUE"],
        ["échue aujourd'hui", { due_date: TODAY }, "PENDING"],
        ["sans échéance", { due_date: null }, "PENDING"],
        ["soldée", { status: "PAID", paid_amount: 100 }, "PAID"],
        ["annulée", { status: "CANCELLED" }, "CANCELLED"],
        ["avec échéancier", { status: "PARTIAL", paid_amount: 40, has_payment_plan: true }, "PARTIAL"],
        ["montants en texte", { total_amount: "100" as unknown as number, paid_amount: null }, "OVERDUE"],
    ])("%s", (_name, change, expected) => {
        expect(displayInvoiceStatus({ ...base, ...change }, TODAY)).toBe(expected);
    });
});
