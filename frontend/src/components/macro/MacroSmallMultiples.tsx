import { useMemo } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { MacroSeries } from "@/lib/types";
import { AXIS_PROPS, GRID_PROPS, INK, SERIES, SURFACE, TOOLTIP_STYLE } from "@/lib/viz";
import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/utils";
import { GROUPS, fmtMacroTick, fmtMacroValue, shortDate } from "./macroFormat";

export const RANGES = [
  { key: "3M", label: "3M", months: 3 },
  { key: "6M", label: "6M", months: 6 },
  { key: "1Y", label: "1Y", months: 12 },
  { key: "2Y", label: "2Y", months: 24 },
  { key: "5Y", label: "5Y", months: 60 },
] as const;
export type RangeKey = (typeof RANGES)[number]["key"];

export function RangeSelector({ value, onChange }: { value: RangeKey; onChange: (r: RangeKey) => void }) {
  return (
    <div role="radiogroup" aria-label="History range" className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
      {RANGES.map((r) => (
        <button
          key={r.key}
          role="radio"
          aria-checked={value === r.key}
          onClick={() => onChange(r.key)}
          className={cn(
            "rounded-md px-3 py-1 text-[10px] font-semibold transition",
            value === r.key ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
          )}
        >
          {r.label}
        </button>
      ))}
    </div>
  );
}

/** Keep only points within `months` of the series' latest observation. */
export function clipPoints(points: MacroSeries["points"], months: number) {
  if (points.length === 0) return points;
  const end = new Date(`${points[points.length - 1].date.slice(0, 10)}T00:00:00`);
  const start = new Date(end);
  start.setMonth(start.getMonth() - months);
  const cutoff = start.toISOString().slice(0, 10);
  return points.filter((p) => p.date.slice(0, 10) >= cutoff);
}

function SeriesChart({ s, months }: { s: MacroSeries; months: number }) {
  const data = useMemo(() => clipPoints(s.points, months), [s.points, months]);
  const isSpread = s.id === "T10Y2Y";
  const withYear = months > 12;

  return (
    <div className="panel p-3.5">
      <div className="flex items-baseline justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate text-[12px] font-semibold text-mist-200">{s.label}</div>
          <div className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{s.id}</div>
        </div>
        <div className="text-right">
          <div className="text-[13px] font-semibold text-mist-100">{fmtMacroValue(s.value, s.unit)}</div>
          <div className="text-[9.5px] text-mist-500">latest</div>
        </div>
      </div>
      {data.length < 2 ? (
        <div className="grid h-[150px] place-items-center text-[11px] text-mist-500">No observations in range</div>
      ) : (
        <div className="mt-2 h-[150px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 6, right: 6, bottom: 0, left: 0 }}>
              <CartesianGrid {...GRID_PROPS} />
              <XAxis
                dataKey="date"
                {...AXIS_PROPS}
                minTickGap={40}
                tickFormatter={(d: string) => shortDate(d)}
              />
              <YAxis
                {...AXIS_PROPS}
                axisLine={false}
                width={44}
                domain={["auto", "auto"]}
                tickFormatter={(v: number) => fmtMacroTick(v, s.unit)}
              />
              {isSpread && (
                <ReferenceLine
                  y={0}
                  stroke={INK.secondary}
                  strokeWidth={1}
                  ifOverflow="extendDomain"
                  label={{ value: "Inverted below 0", position: "insideBottomLeft", fill: INK.muted, fontSize: 10 }}
                />
              )}
              <Tooltip
                {...TOOLTIP_STYLE}
                formatter={(v: number | string) => [fmtMacroValue(Number(v), s.unit), s.label]}
                labelFormatter={(d: string) => shortDate(d, true)}
              />
              <Line
                type="monotone"
                dataKey="value"
                stroke={SERIES[0]}
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                dot={false}
                activeDot={{ r: 4, fill: SERIES[0], stroke: SURFACE, strokeWidth: 2 }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {withYear && data.length >= 2 && (
        <div className="mt-1 text-[9.5px] text-mist-600">
          {shortDate(data[0].date, true)} - {shortDate(data[data.length - 1].date, true)}
        </div>
      )}
    </div>
  );
}

export function MacroSmallMultiples({
  series,
  months,
  loading,
  refreshing,
}: {
  series: MacroSeries[];
  months: number;
  loading: boolean;
  refreshing: boolean;
}) {
  if (loading) {
    return (
      <div className="space-y-5">
        {GROUPS.map((g) => (
          <div key={g.key}>
            <Skeleton className="mb-3 h-4 w-28" />
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {Array.from({ length: g.key === "rates" ? 3 : 2 }).map((_, i) => (
                <Skeleton key={i} className="h-[210px] w-full rounded-2xl" />
              ))}
            </div>
          </div>
        ))}
      </div>
    );
  }

  const grouped = GROUPS.map((g) => ({ ...g, items: series.filter((s) => g.members.includes(s.group)) }));
  const known = new Set(GROUPS.flatMap((g) => g.members));
  const other = series.filter((s) => !known.has(s.group));
  if (other.length) grouped.push({ key: "other", title: "Other", members: [], items: other });

  return (
    <div className={cn("space-y-5 transition-opacity", refreshing && "opacity-50")} aria-busy={refreshing}>
      {grouped
        .filter((g) => g.items.length > 0)
        .map((g) => (
          <section key={g.key}>
            <h3 className="mb-2.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-mist-500">{g.title}</h3>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {g.items.map((s) => (
                <SeriesChart key={s.id} s={s} months={months} />
              ))}
            </div>
          </section>
        ))}
    </div>
  );
}
