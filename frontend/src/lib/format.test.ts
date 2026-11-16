import { describe, expect, it } from "vitest";
import { fmtCompact, fmtDate, fmtPct, fmtPctValue, fmtPrice, fmtSigned } from "./format";

describe("format utils", () => {
  it("renders an em dash for missing values", () => {
    for (const fn of [fmtPrice, fmtPct, fmtSigned, fmtCompact, fmtPctValue]) {
      expect(fn(null)).toBe("—");
      expect(fn(undefined)).toBe("—");
      expect(fn(Number.NaN)).toBe("—");
    }
    expect(fmtDate(null)).toBe("—");
  });

  it("formats prices with adaptive precision", () => {
    expect(fmtPrice(1234.5)).toBe("1,234.50");
    expect(fmtPrice(0.01234)).toBe("0.0123");
    expect(fmtPrice(12, 0)).toBe("12");
  });

  it("signs percentages and compacts magnitudes", () => {
    expect(fmtPct(1.234)).toBe("+1.23%");
    expect(fmtPct(-0.5, 1)).toBe("-0.5%");
    expect(fmtPct(0)).toBe("0.00%");
    expect(fmtPctValue(0.1234)).toBe("12.3%");
    expect(fmtCompact(5.18e12)).toBe("5.18T");
    expect(fmtCompact(-2.5e9)).toBe("-2.50B");
    expect(fmtCompact(1500)).toBe("1.5K");
    expect(fmtCompact(42)).toBe("42");
  });

  it("reads bare ISO dates as local calendar days (no timezone shift)", () => {
    expect(fmtDate("2026-01-01", { year: "numeric" })).toBe("Jan 1, 2026");
  });
});
