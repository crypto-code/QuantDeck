import { describe, expect, it } from "vitest";
import { draftBands, filtersToDraft, parseInput, tickerSectorFor } from "./screenerUtils";
import type { ScreenField } from "@/lib/types";

const FIELDS = {
  market_cap: { label: "Market cap", kind: "money" },
  ret_3m: { label: "3M return", kind: "pct" },
  pe_ttm: { label: "P/E", kind: "ratio" },
} as unknown as Record<string, ScreenField>;

describe("parseInput", () => {
  it("accepts plain, suffixed, and decorated numbers", () => {
    expect(parseInput("12")).toBe(12);
    expect(parseInput("-3.5")).toBe(-3.5);
    expect(parseInput("10B")).toBe(10e9);
    expect(parseInput("2.5t")).toBe(2.5e12);
    expect(parseInput("1,000")).toBe(1000);
    expect(parseInput("$5")).toBe(5);
    expect(parseInput("15%")).toBe(15);
  });

  it("separates blank (no bound) from junk (invalid)", () => {
    expect(parseInput("   ")).toBeUndefined();
    expect(Number.isNaN(parseInput("abc"))).toBe(true);
  });
});

describe("screen filter serialization", () => {
  it("converts percent inputs to fractions and drops empty bands", () => {
    const { bands, invalid } = draftBands(
      {
        bands: {
          market_cap: { min: "10B", max: "" },
          ret_3m: { min: "5", max: "25" },
          pe_ttm: { min: "", max: "" },
        },
        sectors: [], search: "", sort: "market_cap", desc: true, limit: 200,
      },
      FIELDS,
    );
    expect(invalid).toEqual([]);
    expect(bands).toEqual({ market_cap: { min: 10e9 }, ret_3m: { min: 0.05, max: 0.25 } });
  });

  it("reports invalid inputs by label instead of sending them", () => {
    const { bands, invalid } = draftBands(
      { bands: { pe_ttm: { min: "cheap", max: "" } }, sectors: [], search: "", sort: "x", desc: true, limit: 50 },
      FIELDS,
    );
    expect(bands).toEqual({});
    expect(invalid).toEqual(["P/E"]);
  });

  it("round-trips saved filters through the draft form", () => {
    const saved = { bands: { market_cap: { min: 2e9 }, ret_3m: { min: 0.05, max: 0.3 } }, sectors: ["Technology"], sort: "ret_3m", desc: false, limit: 100 };
    const draft = filtersToDraft(saved, FIELDS);
    expect(draft.bands.market_cap).toEqual({ min: "2B", max: "" });
    expect(draft.bands.ret_3m).toEqual({ min: "5", max: "30" });
    expect(draft).toMatchObject({ sectors: ["Technology"], sort: "ret_3m", desc: false, limit: 100, search: "" });
    expect(draftBands(draft, FIELDS).bands).toEqual(saved.bands);
  });

  it("maps sector-ETF names onto the ticker taxonomy", () => {
    expect(tickerSectorFor("Health Care")).toBe("Healthcare");
    expect(tickerSectorFor("Technology")).toBe("Technology");
  });
});
