import { describe, expect, it } from "vitest";
import { periodLabel } from "./EarningsPanel";

describe("periodLabel", () => {
  it("uses the fiscal period end when known", () => {
    expect(periodLabel("2025-12-31", "2026-01-29")).toBe("Dec 2025");
    expect(periodLabel("Q3 FY25", "2025-10-30")).toBe("Q3 FY25");
  });

  it("infers the quarter that a bare report date covers", () => {
    expect(periodLabel(null, "2025-10-30")).toBe("Sep 2025");
    expect(periodLabel(null, "2025-07-31")).toBe("Jun 2025");
    expect(periodLabel(null, "2025-01-30")).toBe("Dec 2024");
    expect(periodLabel(null, "2025-03-15")).toBe("Dec 2024");
    expect(periodLabel(null, "2025-04-01")).toBe("Mar 2025");
  });
});
