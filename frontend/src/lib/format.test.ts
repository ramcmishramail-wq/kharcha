import { describe, expect, it } from "vitest";
import {
  axisTicks,
  compactRupees,
  monthName,
  parseRupees,
  plural,
  roundRupees,
  rupees,
  shiftMonth,
} from "./format";

describe("amounts", () => {
  it("groups digits the Indian way", () => {
    expect(rupees(12345678)).toBe("₹1,23,456.78");
    expect(rupees(-50)).toBe("-₹0.50");
    expect(roundRupees(12345678)).toBe("₹1,23,457");
  });

  it("never shows a negative zero", () => {
    expect(roundRupees(-20)).toBe("₹0");
  });

  it("shortens for axes", () => {
    expect([0, 50000, 4000000, 15000000, 2500000000].map(compactRupees)).toEqual([
      "₹0",
      "₹500",
      "₹40K",
      "₹1.5L",
      "₹2.5Cr",
    ]);
  });

  it("reads typed amounts exactly", () => {
    expect(parseRupees("1.15")).toBe(115);
    expect(parseRupees("₹ 1,23,456.7")).toBe(12345670);
    expect(parseRupees("-40")).toBe(-4000);
  });

  it.each(["", "abc", "1.234", "1e5", "--1", "."])("refuses %j", (text) => {
    expect(parseRupees(text)).toBeNull();
  });
});

describe("axisTicks", () => {
  it("uses round steps and covers the largest value", () => {
    expect(axisTicks(6_100_000)).toEqual([0, 2e6, 4e6, 6e6, 8e6]);
    for (const max of [0, 1, 99, 12345, 10_000_000, 987_654_321]) {
      const ticks = axisTicks(max);
      expect(ticks.at(-1)).toBeGreaterThanOrEqual(max);
      expect(ticks.length).toBeLessThan(8);
    }
  });
});

it("extends the axis below zero", () => {
  const ticks = axisTicks(50_000, -30_000);
  expect(ticks[0]).toBeLessThanOrEqual(-30_000);
  expect(ticks).toContain(0);
  expect(ticks.at(-1)).toBeGreaterThanOrEqual(50_000);
});

describe("months", () => {
  it("steps across years", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(monthName("2026-12")).toBe("December 2026");
  });
});

it("counts politely", () => {
  expect(plural(1, "row")).toBe("1 row");
  expect(plural(1200, "row")).toBe("1,200 rows");
});
