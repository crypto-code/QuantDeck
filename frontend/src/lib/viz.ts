/**
 * Chart tokens. The app is dark-only; the categorical steps were validated against the
 * panel surface (#0e141d) with the dataviz validator: all checks pass, worst adjacent CVD ΔE 8.4.
 *
 * Rules: assign SERIES in fixed order (never cycle; past 8 fold into "Other"), never reuse
 * STATUS colours for series, text uses INK (never the series colour), one y-axis per chart.
 */
export const SURFACE = "#0e141d";

export const SERIES = [
  "#3987e5", // 1 blue
  "#d95926", // 2 orange
  "#199e70", // 3 aqua
  "#c98500", // 4 yellow
  "#d55181", // 5 magenta
  "#0ca30c", // 6 green
  "#9085e9", // 7 violet
  "#e66767", // 8 red
] as const;

export const INK = {
  primary: "#e6edf7",
  secondary: "#c3cfdf",
  muted: "#7c8ca3",
  grid: "#1b2634",
  axis: "#263447",
} as const;

/** Diverging pair for signed magnitudes (returns, correlation): red = negative, blue = positive. */
export const DIVERGING = {
  neg: "#e66767", // red pole  (losses / negative correlation)
  mid: "#263447", // neutral gray-navy midpoint (~= 0)
  pos: "#3987e5", // blue pole (gains / positive correlation)
} as const;

export const STATUS = {
  good: "#0ca30c",
  warning: "#fab219",
  serious: "#ec835a",
  critical: "#d03b3b",
} as const;

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function mix(a: string, b: string, t: number): string {
  const [r1, g1, b1] = hexToRgb(a);
  const [r2, g2, b2] = hexToRgb(b);
  const c = (x: number, y: number) => Math.round(x + (y - x) * t).toString(16).padStart(2, "0");
  return `#${c(r1, r2)}${c(g1, g2)}${c(b1, b2)}`;
}

/**
 * Diverging fill for value v in [-limit, limit] -> red ... midpoint ... blue.
 * Null/NaN returns the midpoint so missing cells never read as a signal.
 */
export function divergingColor(v: number | null | undefined, limit = 1): string {
  if (v == null || !Number.isFinite(v) || limit <= 0) return DIVERGING.mid;
  const t = Math.max(-1, Math.min(1, v / limit));
  return t < 0 ? mix(DIVERGING.mid, DIVERGING.neg, -t) : mix(DIVERGING.mid, DIVERGING.pos, t);
}

/** Readable label ink on top of a diverging fill. */
export function inkOn(v: number | null | undefined, limit = 1): string {
  if (v == null || !Number.isFinite(v)) return INK.muted;
  return Math.abs(v / limit) > 0.55 ? "#ffffff" : INK.secondary;
}

/** Shared Recharts props so every chart looks like one system. */
export const AXIS_PROPS = {
  stroke: INK.axis,
  tick: { fill: INK.muted, fontSize: 11 },
  tickLine: false,
  axisLine: { stroke: INK.axis },
} as const;

export const GRID_PROPS = {
  stroke: INK.grid,
  strokeDasharray: "0",
  vertical: false,
} as const;

export const TOOLTIP_STYLE = {
  contentStyle: {
    background: "#0b1018",
    border: "1px solid rgba(255,255,255,0.08)",
    borderRadius: 10,
    color: INK.primary,
    fontSize: 12,
  },
  labelStyle: { color: INK.secondary },
  itemStyle: { color: INK.primary },
  cursor: { stroke: INK.muted, strokeWidth: 1 },
} as const;
