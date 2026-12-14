import type { MacroSeries } from "@/lib/types";

export const SERIES_ORDER = [
  "DGS3MO",
  "DGS2",
  "DGS10",
  "DGS30",
  "T10Y2Y",
  "BAMLH0A0HYM2",
  "VIXCLS",
  "DTWEXBGS",
  "DCOILWTICO",
] as const;

export const GROUPS: { key: string; title: string; members: string[] }[] = [
  { key: "rates", title: "Rates", members: ["rates"] },
  { key: "credit-risk", title: "Credit & risk", members: ["credit", "risk"] },
  { key: "fx-commodities", title: "FX & commodities", members: ["fx", "commodities"] },
];

export function sortSeries(series: MacroSeries[]): MacroSeries[] {
  const rank = (id: string) => {
    const i = (SERIES_ORDER as readonly string[]).indexOf(id);
    return i === -1 ? 99 : i;
  };
  return [...series].sort((a, b) => rank(a.id) - rank(b.id));
}

function isNum(v: number | null | undefined): v is number {
  return v !== null && v !== undefined && Number.isFinite(v);
}

/** Level formatting: pct -> "4.41%", usd -> "$71.20", index -> "104.32". */
export function fmtMacroValue(value: number | null | undefined, unit: string, digits = 2): string {
  if (!isNum(value)) return "-";
  const n = value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  if (unit === "pct") return `${n}%`;
  if (unit === "usd") return `$${n}`;
  return n;
}

/** Change formatting: pct -> signed basis points, else signed level change. */
export function fmtMacroChange(change: number | null | undefined, unit: string): string {
  if (!isNum(change)) return "-";
  if (unit === "pct") {
    const bp = Math.round(change * 100);
    return `${bp > 0 ? "+" : bp < 0 ? "-" : "±"}${Math.abs(bp)} bp`;
  }
  const abs = Math.abs(change).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sign = change > 0 ? "+" : change < 0 ? "-" : "±";
  return `${sign}${unit === "usd" ? "$" : ""}${abs}`;
}

/** Compact axis tick for a unit. */
export function fmtMacroTick(value: number, unit: string): string {
  if (!Number.isFinite(value)) return "";
  const digits = Math.abs(value) >= 100 ? 0 : 1;
  const n = value.toFixed(digits);
  if (unit === "pct") return `${n}%`;
  if (unit === "usd") return `$${n}`;
  return n;
}

export function tenorLabel(tenor: number): string {
  return tenor < 1 ? `${Math.round(tenor * 12)}M` : `${tenor}Y`;
}

export function shortDate(value: string, withYear = false): string {
  const d = new Date(`${value.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-US", withYear ? { month: "short", day: "numeric", year: "numeric" } : { month: "short", year: "2-digit" });
}
