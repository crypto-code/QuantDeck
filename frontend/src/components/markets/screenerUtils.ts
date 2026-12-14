import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { fmtCompact, fmtPrice } from "@/lib/format";
import type { ScreenField, ScreenFilters } from "@/lib/types";

export const DEFAULT_COLUMNS = [
  "symbol",
  "name",
  "sector",
  "price",
  "market_cap",
  "pe_ttm",
  "revenue_growth",
  "ret_3m",
  "mom_12_1",
  "dist_sma200",
  "sentiment",
  "forecast_h5",
];

export const DEFAULT_SORT = "market_cap";
export const DEFAULT_LIMIT = 200;
export const LIMIT_OPTIONS = [50, 100, 200, 500, 1000, 2000];

/** Field groups shown in the filter drawer, in display order (info = string fields, handled separately). */
export const FILTER_GROUPS: { key: string; label: string }[] = [
  { key: "fundamentals", label: "Fundamentals" },
  { key: "momentum", label: "Momentum" },
  { key: "technicals", label: "Technicals" },
  { key: "signals", label: "Signals" },
];

/** Compact column headers; the full label stays in the header's title. */
export const SHORT_LABELS: Record<string, string> = {
  market_cap: "Mkt cap",
  pe_ttm: "P/E",
  revenue_growth: "Rev growth",
  profit_margin: "Margin",
  dividend_yield: "Div yield",
  ev_to_ebitda: "EV/EBITDA",
  ret_1m: "1M",
  ret_3m: "3M",
  ret_6m: "6M",
  mom_12_1: "Mom 12-1",
  dist_sma50: "vs SMA50",
  dist_sma200: "vs SMA200",
  sentiment: "Sentiment",
  forecast_h5: "Fcst 5D",
};

/** Ticker sectors (Yahoo taxonomy) that the screener's `sectors` filter matches against. */
export const KNOWN_SECTORS = [
  "Basic Materials",
  "Communication Services",
  "Consumer Cyclical",
  "Consumer Defensive",
  "Energy",
  "Financial Services",
  "Healthcare",
  "Industrials",
  "Real Estate",
  "Technology",
  "Utilities",
];

/** SPDR sector-ETF names (heatmap) -> ticker sector names (screener). */
const ETF_TO_TICKER_SECTOR: Record<string, string> = {
  Financials: "Financial Services",
  "Health Care": "Healthcare",
  "Consumer Discretionary": "Consumer Cyclical",
  "Consumer Staples": "Consumer Defensive",
  Materials: "Basic Materials",
};

export function tickerSectorFor(etfSectorName: string): string {
  return ETF_TO_TICKER_SECTOR[etfSectorName] ?? etfSectorName;
}

/** Signed-percent fields get green/red text in the table. */
export function isSignedField(field: string, meta?: ScreenField): boolean {
  if (!meta) return false;
  if (meta.kind === "pct") return meta.group === "momentum" || meta.group === "technicals" || meta.group === "signals" || field === "revenue_growth";
  return field === "sentiment";
}

export function formatCell(value: unknown, meta?: ScreenField, field = ""): string {
  if (value === null || value === undefined || value === "") return "-";
  if (typeof value !== "number") return String(value);
  if (!Number.isFinite(value)) return "-";
  switch (meta?.kind) {
    case "pct": {
      const pct = value * 100;
      const sign = pct > 0 && isSignedField(field, meta) ? "+" : "";
      return `${sign}${pct.toFixed(1)}%`;
    }
    case "money":
      return Math.abs(value) >= 1e6 ? `$${fmtCompact(value)}` : `$${fmtPrice(value)}`;
    case "ratio":
      return value.toFixed(2);
    default:
      return value.toFixed(2);
  }
}

// -- draft (UI units) ⇄ filters (API units) -----------------------------------

export interface BandDraft {
  min: string;
  max: string;
}

export interface ScreenDraft {
  bands: Record<string, BandDraft>;
  sectors: string[];
  search: string;
  sort: string;
  desc: boolean;
  limit: number;
}

export const EMPTY_DRAFT: ScreenDraft = {
  bands: {},
  sectors: [],
  search: "",
  sort: DEFAULT_SORT,
  desc: true,
  limit: DEFAULT_LIMIT,
};

const SUFFIX: Record<string, number> = { k: 1e3, m: 1e6, b: 1e9, t: 1e12 };

/** Parses "12", "-3.5", "10B", "2.5t", "1,000". Returns undefined for blank, NaN for junk. */
export function parseInput(raw: string): number | undefined {
  const s = raw.trim().replace(/,/g, "").replace(/%$/, "").replace(/^\$/, "");
  if (!s) return undefined;
  const m = /^(-?\d*\.?\d+)\s*([kmbt])?$/i.exec(s);
  if (!m) return Number.NaN;
  const n = parseFloat(m[1]);
  return m[2] ? n * SUFFIX[m[2].toLowerCase()] : n;
}

function toApi(v: number, meta?: ScreenField): number {
  return meta?.kind === "pct" ? v / 100 : v;
}

function fromApi(v: number, meta?: ScreenField): string {
  if (meta?.kind === "pct") return String(+(v * 100).toPrecision(10));
  if (meta?.kind === "money" && Math.abs(v) >= 1e9) return `${+(v / 1e9).toPrecision(10)}B`;
  if (meta?.kind === "money" && Math.abs(v) >= 1e6) return `${+(v / 1e6).toPrecision(10)}M`;
  return String(v);
}

/** Bands part of the filters (the part that is debounced). Invalid inputs are reported, not sent. */
export function draftBands(
  draft: ScreenDraft,
  fields: Record<string, ScreenField>,
): { bands: NonNullable<ScreenFilters["bands"]>; invalid: string[] } {
  const bands: NonNullable<ScreenFilters["bands"]> = {};
  const invalid: string[] = [];
  for (const [field, band] of Object.entries(draft.bands)) {
    const meta = fields[field];
    const lo = parseInput(band.min);
    const hi = parseInput(band.max);
    if (Number.isNaN(lo) || Number.isNaN(hi)) {
      invalid.push(meta?.label ?? field);
      continue;
    }
    if (lo === undefined && hi === undefined) continue;
    bands[field] = {
      ...(lo !== undefined ? { min: toApi(lo, meta) } : {}),
      ...(hi !== undefined ? { max: toApi(hi, meta) } : {}),
    };
  }
  return { bands, invalid };
}

export function filtersToDraft(filters: ScreenFilters, fields: Record<string, ScreenField>): ScreenDraft {
  const bands: Record<string, BandDraft> = {};
  for (const [field, band] of Object.entries(filters.bands ?? {})) {
    if (!band) continue;
    const meta = fields[field];
    bands[field] = {
      min: band.min == null ? "" : fromApi(band.min, meta),
      max: band.max == null ? "" : fromApi(band.max, meta),
    };
  }
  return {
    bands,
    sectors: filters.sectors ?? [],
    search: filters.search ?? "",
    sort: filters.sort ?? DEFAULT_SORT,
    desc: filters.desc ?? true,
    limit: filters.limit ?? DEFAULT_LIMIT,
  };
}

export function useDebounced<T>(value: T, ms = 400): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}

export function errorDetail(err: unknown): string {
  if (err instanceof ApiError) {
    const d = err.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => (x && typeof x === "object" && "msg" in x ? String(x.msg) : String(x))).join("; ");
    return err.message;
  }
  return err instanceof Error ? err.message : "Request failed";
}
