import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { MacroSeries } from "@/lib/types";
import { InfoTip } from "@/components/ui/InfoTip";
import { type GlossaryKey, GLOSSARY } from "@/lib/glossary";

/** Map FRED series IDs to glossary terms. */
const SERIES_TERM: Record<string, GlossaryKey> = {
  VIXCLS: "vix",
  VIXCLOSE: "vix",
  DGS10: "rates",
  DGS2: "rates",
  DGS30: "rates",
  DFF: "rates",
  T10Y2Y: "t10y2y",
  T10Y3M: "t10y2y",
  BAMLH0A0HYM2: "hy_spread",
  DTWEXBGS: "dollar",
  DCOILWTICO: "oil",
};

import { INK, SERIES } from "@/lib/viz";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtDate } from "@/lib/format";
import { fmtMacroChange, fmtMacroValue } from "./macroFormat";

/** Tiny SVG sparkline: de-emphasis gray trail, accent end-dot (current reading). */
function TileSparkline({ points }: { points: { value: number }[] }) {
  const data = points.slice(-60).map((p) => p.value);
  const w = 88;
  const h = 28;
  if (data.length < 2) return <div style={{ width: w, height: h }} />;
  const min = Math.min(...data);
  const max = Math.max(...data);
  const span = max - min || 1;
  const xy = data.map((v, i) => [(i / (data.length - 1)) * (w - 6) + 1, h - 3 - ((v - min) / span) * (h - 6)] as const);
  const d = xy.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const [lx, ly] = xy[xy.length - 1];
  return (
    <svg width={w} height={h} aria-hidden="true" className="shrink-0">
      <path d={d} fill="none" stroke={INK.muted} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={lx} cy={ly} r={3} fill={SERIES[0]} stroke="#0e141d" strokeWidth={1.5} />
    </svg>
  );
}

function StatTile({ s }: { s: MacroSeries }) {
  const Arrow = s.change == null || s.change === 0 ? Minus : s.change > 0 ? ArrowUpRight : ArrowDownRight;
  const term = SERIES_TERM[s.id];
  return (
    <div className="panel flex min-w-0 flex-col p-3.5">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1">
            <span className="truncate text-[11px] font-semibold text-mist-200">{s.label}</span>
            {term && GLOSSARY[term] && <InfoTip term={term} size={11} />}
          </div>
          <div className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{s.id}</div>
        </div>
      </div>
      <div className="mt-2.5 flex items-end justify-between gap-2">
        <div className="min-w-0">
          <div className="text-lg font-semibold tracking-tight text-mist-100">
            {fmtMacroValue(s.value, s.unit)}
          </div>
          <div className="mt-0.5 flex items-center gap-1 text-[10.5px] text-mist-300" title="Change over the last 20 observations">
            <Arrow className="h-3 w-3 text-mist-400" aria-hidden="true" />
            <span className="num">{fmtMacroChange(s.change, s.unit)}</span>
            <span className="text-mist-500">20d</span>
          </div>
        </div>
        <TileSparkline points={s.points} />
      </div>
      <div className="mt-1.5 text-[9.5px] text-mist-600">as of {fmtDate(s.date, { year: "numeric" })}</div>
    </div>
  );
}

export function MacroStatTiles({ series, loading }: { series: MacroSeries[]; loading: boolean }) {
  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-9">
        {Array.from({ length: 9 }).map((_, i) => (
          <div key={i} className="panel p-3.5">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="mt-1.5 h-2.5 w-12" />
            <Skeleton className="mt-3 h-6 w-16" />
            <Skeleton className="mt-1.5 h-2.5 w-14" />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-9">
      {series.map((s) => (
        <StatTile key={s.id} s={s} />
      ))}
    </div>
  );
}
