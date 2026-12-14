import type { ReactNode } from "react";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useBreadth } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtDate } from "@/lib/format";
import { DIVERGING, INK, SERIES, TOOLTIP_STYLE } from "@/lib/viz";
import type { Breadth } from "@/lib/types";

function Tile({ label, children, sub, info }: { label: string; children: ReactNode; sub?: ReactNode; info?: InfoTipProps }) {
  return (
    <div className="panel flex min-w-0 flex-col gap-1.5 p-3.5">
      <div className="flex items-center justify-between gap-1">
        <span className="min-w-0 truncate text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">{label}</span>
        {info && <InfoTip size={11} {...info} />}
      </div>
      {children}
      {sub && <div className="text-[10px] text-mist-500">{sub}</div>}
    </div>
  );
}

/** Thin segmented bar (8px, rounded ends, 2px surface gaps between parts). */
function SegmentedBar({ parts, label }: { parts: { value: number; color: string; name: string }[]; label: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  if (total <= 0) return <div className="h-2 rounded-full bg-white/[0.05]" />;
  return (
    <div className="flex h-2 gap-[2px]" role="img" aria-label={label}>
      {parts
        .filter((p) => p.value > 0)
        .map((p) => (
          <div
            key={p.name}
            title={`${p.name}: ${p.value} (${((p.value / total) * 100).toFixed(0)}%)`}
            className="h-full rounded-full"
            style={{ width: `${(p.value / total) * 100}%`, background: p.color }}
          />
        ))}
    </div>
  );
}

/** Meter: fill on a lighter track of the same hue. */
function Meter({ pct }: { pct: number | null }) {
  return (
    <div className="h-2 overflow-hidden rounded-full" style={{ background: `${SERIES[0]}2e` }}>
      {pct != null && (
        <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, pct))}%`, background: SERIES[0] }} />
      )}
    </div>
  );
}

function AdLine({ data }: { data: Breadth["ad_line"] }) {
  if (data.length < 2) return <div className="h-[46px] text-[10px] text-mist-600">Not enough history</div>;
  const last = data[data.length - 1];
  return (
    <div className="flex items-end gap-2">
      <div className="h-[46px] min-w-0 flex-1">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 4, right: 2, bottom: 2, left: 2 }}>
            <XAxis dataKey="date" hide />
            <YAxis hide domain={["auto", "auto"]} />
            <Tooltip
              {...TOOLTIP_STYLE}
              labelFormatter={(d) => fmtDate(String(d), { year: "numeric" })}
              formatter={(v) => [Number(v).toLocaleString("en-US"), "A/D line"]}
            />
            <Line
              type="monotone"
              dataKey="value"
              stroke={SERIES[0]}
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              dot={false}
              activeDot={{ r: 4, fill: SERIES[0], stroke: "#0e141d", strokeWidth: 2 }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <span className="num shrink-0 text-[11px] text-mist-300">{last.value.toLocaleString("en-US")}</span>
    </div>
  );
}

export function BreadthTiles() {
  const { data, isLoading, isError } = useBreadth();

  if (isLoading) {
    return (
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <Skeleton key={i} className="h-[92px] rounded-2xl" />
        ))}
      </div>
    );
  }
  if (isError || !data) {
    return <div className="panel px-4 py-3 text-xs text-mist-500">Market breadth is unavailable right now.</div>;
  }

  const fmtShare = (v: number | null) => (v == null ? "-" : `${v.toFixed(1)}%`);
  const net = data.advancers - data.decliners;

  return (
    <section>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h2 className="font-display text-[13px] font-semibold text-mist-300">Breadth</h2>
        <span className="text-[9.5px] text-mist-600">
          {data.n} of {data.universe} universe names covered
          {data.as_of ? ` · as of ${fmtDate(data.as_of, { year: "numeric" })}` : ""}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
        <Tile
          label="Advancers / decliners"
          sub={`${data.unchanged} unchanged · net ${net > 0 ? "+" : ""}${net}`}
          info={{
            term: "advancers",
            current: `${data.advancers} rising, ${data.decliners} falling, ${data.unchanged} unchanged out of ${data.n} tracked names. Net ${net >= 0 ? "+" : ""}${net}${
              Math.abs(net) / Math.max(1, data.n) > 0.5 ? ": breadth is unusually lopsided." : "."
            }`,
          }}
        >
          <div className="text-lg font-semibold text-mist-100">
            {data.advancers.toLocaleString("en-US")}
            <span className="text-mist-500"> / </span>
            {data.decliners.toLocaleString("en-US")}
          </div>
          <SegmentedBar
            label={`${data.advancers} advancing, ${data.unchanged} unchanged, ${data.decliners} declining`}
            parts={[
              { name: "Advancing", value: data.advancers, color: DIVERGING.pos },
              { name: "Unchanged", value: data.unchanged, color: INK.axis },
              { name: "Declining", value: data.decliners, color: DIVERGING.neg },
            ]}
          />
        </Tile>
        <Tile
          label="Above 50-day SMA"
          sub="Share of names"
          info={{
            term: "pct_above_ma",
            title: "% above 50-day SMA",
            current:
              data.pct_above_sma50 != null
                ? `${data.pct_above_sma50.toFixed(1)}% of tracked names are above their 50-day average${
                    data.pct_above_sma50 > 70
                      ? ": broad strength, possibly stretched."
                      : data.pct_above_sma50 < 30
                        ? ": market internals are weak."
                        : "."
                  }`
                : undefined,
          }}
        >
          <div className="text-lg font-semibold text-mist-100">{fmtShare(data.pct_above_sma50)}</div>
          <Meter pct={data.pct_above_sma50} />
        </Tile>
        <Tile
          label="Above 200-day SMA"
          sub="Share of names"
          info={{
            term: "pct_above_ma",
            title: "% above 200-day SMA",
            current:
              data.pct_above_sma200 != null
                ? `${data.pct_above_sma200.toFixed(1)}% are in long-term uptrends (above 200-day)${
                    data.pct_above_sma200 < 40 ? ": majority are in a long-term downtrend." : "."
                  }`
                : undefined,
          }}
        >
          <div className="text-lg font-semibold text-mist-100">{fmtShare(data.pct_above_sma200)}</div>
          <Meter pct={data.pct_above_sma200} />
        </Tile>
        <Tile
          label="52-week highs / lows"
          sub="Names at a 52-week extreme"
          info={{
            term: "new_highs_lows",
            current:
              data.new_highs_52w != null && data.new_lows_52w != null
                ? `${data.new_highs_52w} new 52-week highs vs ${data.new_lows_52w} new lows${
                    data.new_lows_52w > data.new_highs_52w ? ": more lows than highs - an internal divergence." : "."
                  }`
                : undefined,
          }}
        >
          <div className="text-lg font-semibold text-mist-100">
            {data.new_highs_52w}
            <span className="text-mist-500"> / </span>
            {data.new_lows_52w}
          </div>
        </Tile>
        <Tile
          label="Advance-decline line"
          sub="Cumulative net advancers"
          info={{ term: "ad_line" }}
        >
          <AdLine data={data.ad_line} />
        </Tile>
      </div>
    </section>
  );
}
