import { expect, it } from "vitest";
import { attendanceSummary, averageOn20 } from "../student-metrics";

it("ramène les notes sur 20 et ignore les notes absentes", () => {
  expect(averageOn20([{ score: 15, max_score: 20 }, { score: 5, max_score: 10 }, { score: null, max_score: 20 }])).toBe(12.5);
  expect(averageOn20([{ score: 0, max_score: 20 }])).toBe(0);
  expect(averageOn20([])).toBeNull();
});

it("compte les absences justifiées comme non pénalisantes, sans inventer de taux", () => {
  expect(attendanceSummary(["PRESENT", "excused", "ABSENT", "LATE"].map((status) => ({ status })))).toEqual({
    present: 1, excused: 1, absent: 1, late: 1, total: 4, rate: 50,
  });
  expect(attendanceSummary([]).rate).toBeNull();
});
