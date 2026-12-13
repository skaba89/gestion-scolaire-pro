import { expect, it } from "vitest";
import { activeHref } from "../nav-active";

const items = ["/e/parent", "/e/parent/children", "/e/parent/invoices"];

it.each([
  ["/e/parent", "/e/parent"],
  ["/e/parent/invoices", "/e/parent/invoices"],
  ["/e/parent/children/42", "/e/parent/children"],
  ["/e/parent/profile", "/e/parent"],
  ["/e/parents", undefined],
])("%s surligne une seule entrée : %s", (pathname, expected) => {
  expect(activeHref(pathname, items)).toBe(expected);
});
