import { useMemo } from "react";
import { CartesianGrid, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { MacroHistory } from "@/lib/types";
import { AXIS_PROPS, GRID_PROPS, INK, SERIES, SURFACE, TOOLTIP_STYLE } from "@/lib/viz";
import { fmtMacroTick, fmtMacroValue, tenorLabel } from "./macroFormat";

type Row = { tenor: string; current: number | null; month_ago: number | null };

const LINES = [
  { key: "current" as const, name: "Latest", color: SERIES[0] },
  { key: "month_ago" as const, name: "1 month ago", color: SERIES[1] },
];

function LineKey({ color }: { color: string }) {
  return <span className="inline-block h-[2px] w-3.5 rounded-full" style={{ background: color }} aria-hidden="true" />;
}

export function YieldCurveChart({ curve }: { curve: MacroHistory["curve"] }) {
  const rows = useMemo<Row[]>(() => {
    const tenors = Array.from(new Set([...curve.current, ...curve.month_ago].map((p) => p.tenor))).sort((a, b) => a - b);
    return tenors.map((t) => ({
      tenor: tenorLabel(t),
      current: curve.current.find((p) => p.tenor === t)?.value ?? null,
      month_ago: curve.month_ago.find((p) => p.tenor === t)?.value ?? null,
    }));
  }, [curve]);

  if (rows.length === 0) {
    return <div className="grid h-[260px] place-items-center text-xs text-mist-500">No curve data</div>;
  }

  const last = rows[rows.length - 1];
  // Direct end labels: whichever line ends higher is labelled above, the other below, so they never stack.
  const currentAbove = (last.current ?? 0) >= (last.month_ago ?? 0);

  const endLabel = (key: "current" | "month_ago", name: string, above: boolean) =>
    function EndLabel(props: { x?: number | string; y?: number | string; index?: number; value?: number | string }) {
      if (props.index !== rows.length - 1 || props.value == null) return null;
      const x = Number(props.x);
      const y = Number(props.y);
      return (
        <text x={x - 6} y={above ? y - 10 : y + 18} textAnchor="end" fontSize={11} fill={INK.secondary}>
          <tspan fontWeight={600} fill={INK.primary}>{fmtMacroValue(Number(props.value), "pct")}</tspan>
          <tspan dx={4}>{name}</tspan>
        </text>
      );
    };

  return (
    <div>
      <div className="mb-2 flex items-center gap-4 text-[11px] text-mist-300">
        {LINES.map((l) => (
          <span key={l.key} className="flex items-center gap-1.5">
            <LineKey color={l.color} /> {l.name}
          </span>
        ))}
      </div>
      <div className="h-[260px]">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 22, right: 18, bottom: 4, left: 0 }}>
            <CartesianGrid {...GRID_PROPS} />
            <XAxis dataKey="tenor" {...AXIS_PROPS} padding={{ left: 16, right: 16 }} />
            <YAxis
              {...AXIS_PROPS}
              axisLine={false}
              width={48}
              domain={["auto", "auto"]}
              tickFormatter={(v: number) => fmtMacroTick(v, "pct")}
            />
            <Tooltip
              {...TOOLTIP_STYLE}
              formatter={(v: number | string, name: string) => [fmtMacroValue(Number(v), "pct"), name]}
              labelFormatter={(l: string) => `${l} tenor`}
            />
            {LINES.map((l) => (
              <Line
                key={l.key}
                type="monotone"
                dataKey={l.key}
                name={l.name}
                stroke={l.color}
                strokeWidth={2}
                strokeLinecap="round"
                strokeLinejoin="round"
                dot={{ r: 4, fill: l.color, stroke: SURFACE, strokeWidth: 2 }}
                activeDot={{ r: 5, fill: l.color, stroke: SURFACE, strokeWidth: 2 }}
                isAnimationActive={false}
                connectNulls
              >
                <LabelList
                  dataKey={l.key}
                  content={endLabel(l.key, l.name, l.key === "current" ? currentAbove : !currentAbove)}
                />
              </Line>
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
