import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ShieldAlert } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { usePortfolioRisk } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { changeColor, fmtCompact, fmtDate, fmtPct } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";
import {
  AXIS_PROPS,
  DIVERGING,
  GRID_PROPS,
  INK,
  SERIES,
  TOOLTIP_STYLE,
  divergingColor,
  inkOn,
} from "@/lib/viz";
import type { PortfolioRisk } from "@/lib/types";

type Tab = "var" | "correlation" | "drawdown" | "attribution" | "scenarios";

const TABS: [Tab, string][] = [
  ["var", "VaR / ES"],
  ["correlation", "Correlation"],
  ["drawdown", "Drawdown"],
  ["attribution", "Attribution"],
  ["scenarios", "Scenarios"],
];

const usd = (v: number | null | undefined) => (v != null && Number.isFinite(v) ? `$${fmtCompact(v)}` : "-");
const signedUsd = (v: number | null | undefined) =>
  v != null && Number.isFinite(v) ? `${v >= 0 ? "+" : "-"}$${fmtCompact(Math.abs(v))}` : "-";
/** fraction -> signed percent string */
const fracPct = (v: number | null | undefined, d = 2) => (v != null && Number.isFinite(v) ? fmtPct(v * 100, d) : "-");

// --- VaR / ES tiles ----------------------------------------------------------
function RiskTile({ label, value, sub, info }: { label: string; value: string; sub?: string; info?: InfoTipProps }) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3">
      <div className="flex items-center justify-between gap-1">
        <span className="min-w-0 truncate text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{label}</span>
        {info && <InfoTip size={11} {...info} />}
      </div>
      <div className="num mt-1 text-base font-semibold text-mist-100">{value}</div>
      {sub && <div className="mt-0.5 text-[9.5px] text-mist-500">{sub}</div>}
    </div>
  );
}

function VarPanel({ risk }: { risk: PortfolioRisk }) {
  const confPct = risk.conf != null ? `${Math.round(risk.conf * 100)}%` : "95%";
  const horizon = `${risk.horizon_days ?? 1}-day`;
  const gross = risk.gross_exposure ?? risk.total_value ?? null;
  const ofGross = (v: number | null | undefined) =>
    v != null && gross ? `${((v / gross) * 100).toFixed(2)}% of gross` : undefined;
  const p = risk.parametric ?? {};
  const h = risk.historical ?? {};
  return (
    <div className="space-y-3">
      <p className="text-[11px] text-mist-500">
        {confPct} confidence, {horizon} horizon. Losses shown as positive dollars.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-2">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-mist-400">Parametric (normal)</div>
          <div className="grid grid-cols-2 gap-2">
            <RiskTile
              label={`VaR ${confPct}`}
              value={usd(p.var)}
              sub={ofGross(p.var)}
              info={{
                term: "var",
                current:
                  p.var != null && gross
                    ? `On 1 day in 20 you could lose more than ${usd(p.var)} (${((p.var / gross) * 100).toFixed(2)}% of gross exposure).`
                    : undefined,
              }}
            />
            <RiskTile
              label={`ES ${confPct}`}
              value={usd(p.es)}
              sub={ofGross(p.es)}
              info={{
                term: "es",
                current:
                  p.es != null && p.var != null
                    ? `Average loss on the worst 5% of days: ${usd(p.es)}, which is ${((p.es / p.var - 1) * 100).toFixed(0)}% worse than the VaR.`
                    : undefined,
              }}
            />
          </div>
          <div className="text-[10px] text-mist-500">
            σ ({horizon}) {usd(p.sigma)} · {risk.n_obs ?? "-"} obs
          </div>
        </div>
        <div className="space-y-2">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-mist-400">Historical</div>
          <div className="grid grid-cols-2 gap-2">
            <RiskTile
              label={`VaR ${confPct}`}
              value={usd(h.var)}
              sub={ofGross(h.var)}
              info={{ term: "var", body: "Estimated from the actual historical return distribution, without assuming returns are normally distributed." }}
            />
            <RiskTile
              label={`ES ${confPct}`}
              value={usd(h.es)}
              sub={ofGross(h.es)}
              info={{ term: "es", body: "Historical expected shortfall: the average loss on the worst 5% of days in the sample." }}
            />
          </div>
          <div className="text-[10px] text-mist-500">{h.n_obs ?? risk.n_obs ?? "-"} obs</div>
        </div>
      </div>
      <div className="flex flex-wrap gap-4 border-t border-white/[0.04] pt-2 text-[11px] text-mist-400">
        <span>
          Gross exposure <span className="num text-mist-200">{usd(risk.gross_exposure)}</span>
        </span>
        <span>
          Net value <span className="num text-mist-200">{usd(risk.total_value)}</span>
        </span>
        {risk.realized_beta != null && (
          <span className="flex items-center gap-1">
            Realized beta
            <InfoTip
              term="portfolio_beta"
              size={10}
              current={`${risk.realized_beta.toFixed(2)}: the portfolio's weighted-average sensitivity to 1% market moves, computed from recent daily returns.`}
            />
            <span className="num text-mist-200">{risk.realized_beta.toFixed(2)}</span>
          </span>
        )}
      </div>
    </div>
  );
}

// --- Correlation heatmap -----------------------------------------------------
function CorrelationHeatmap({ risk }: { risk: PortfolioRisk }) {
  const symbols = risk.correlation?.symbols ?? [];
  const matrix = risk.correlation?.matrix ?? [];
  const [hover, setHover] = useState<{ i: number; j: number } | null>(null);
  const n = symbols.length;

  if (n < 2) {
    return <p className="py-6 text-center text-xs text-mist-500">Need at least two positions with price history.</p>;
  }

  const showLabels = n <= 14;
  const cell = n <= 6 ? 52 : n <= 10 ? 42 : n <= 14 ? 34 : 22;
  const hv = hover ? (matrix[hover.i]?.[hover.j] ?? null) : null;

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <div
          className="relative inline-grid gap-[2px]"
          style={{ gridTemplateColumns: `56px repeat(${n}, ${cell}px)` }}
          onMouseLeave={() => setHover(null)}
        >
          <div />
          {symbols.map((s, j) => (
            <div
              key={`c-${s}`}
              className={cn(
                "truncate pb-1 text-center font-mono text-[10px]",
                hover?.j === j ? "text-mist-100" : "text-mist-500",
              )}
              title={s}
            >
              {s}
            </div>
          ))}
          {symbols.map((rs, i) => (
            <Row key={`r-${rs}`}>
              <div
                className={cn(
                  "flex items-center justify-end truncate pr-2 font-mono text-[10px]",
                  hover?.i === i ? "text-mist-100" : "text-mist-500",
                )}
                title={rs}
              >
                {rs}
              </div>
              {symbols.map((cs, j) => {
                const v = matrix[i]?.[j] ?? null;
                const isHover = hover?.i === i && hover?.j === j;
                return (
                  <div
                    key={`${rs}-${cs}`}
                    tabIndex={0}
                    role="gridcell"
                    aria-label={`${rs} / ${cs}: ${v != null ? v.toFixed(2) : "n/a"}`}
                    onMouseEnter={() => setHover({ i, j })}
                    onFocus={() => setHover({ i, j })}
                    onBlur={() => setHover(null)}
                    className={cn(
                      "num flex items-center justify-center rounded-[3px] text-[10px] outline-none transition",
                      isHover && "ring-1 ring-white/70",
                    )}
                    style={{
                      height: cell,
                      background: divergingColor(v, 1),
                      color: inkOn(v, 1),
                    }}
                  >
                    {showLabels ? (v != null ? v.toFixed(2) : "-") : ""}
                  </div>
                );
              })}
            </Row>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Hover readout - value leads, pair follows */}
        <div className="min-h-[34px] rounded-lg border border-white/[0.08] bg-ink-950/90 px-3 py-1.5 text-[11px]">
          {hover ? (
            <>
              <span className="num font-semibold" style={{ color: INK.primary }}>
                {hv != null ? hv.toFixed(3) : "n/a"}
              </span>
              <span className="ml-2 font-mono" style={{ color: INK.muted }}>
                {symbols[hover.i]} x {symbols[hover.j]}
              </span>
            </>
          ) : (
            <span style={{ color: INK.muted }}>Hover a cell for the pair correlation</span>
          )}
        </div>
        {/* Scale legend */}
        <div className="flex items-center gap-2 text-[10px]" style={{ color: INK.muted }}>
          <span className="num">-1</span>
          <div
            className="h-2 w-40 rounded-full"
            style={{
              background: `linear-gradient(to right, ${DIVERGING.neg}, ${DIVERGING.mid}, ${DIVERGING.pos})`,
            }}
          />
          <span className="num">+1</span>
          <InfoTip term="correlation" size={10} />
        </div>
      </div>
    </div>
  );
}

/** display:contents wrapper so each matrix row's cells sit directly in the grid. */
function Row({ children }: { children: React.ReactNode }) {
  return <div className="contents">{children}</div>;
}

// --- Drawdown ----------------------------------------------------------------
function DrawdownTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: { payload: { date: string; dd: number; value: number | null } }[];
}) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div style={TOOLTIP_STYLE.contentStyle} className="px-3 py-2">
      <div className="num font-semibold" style={{ color: INK.primary }}>
        {d.dd.toFixed(2)}%
      </div>
      <div className="text-[11px]" style={{ color: INK.muted }}>
        {fmtDate(d.date, { year: "numeric" })}
        {d.value != null && ` · index ${d.value.toFixed(3)}`}
      </div>
    </div>
  );
}

function DrawdownChart({ risk }: { risk: PortfolioRisk }) {
  const data = useMemo(
    () =>
      (risk.drawdown?.series ?? [])
        .filter((p) => p.drawdown != null && Number.isFinite(p.drawdown))
        .map((p) => ({ date: p.date, dd: (p.drawdown ?? 0) * 100, value: p.value })),
    [risk.drawdown?.series],
  );
  if (data.length < 2) {
    return <p className="py-6 text-center text-xs text-mist-500">Not enough history for a drawdown curve.</p>;
  }
  const trough = data.reduce((m, p) => (p.dd < m.dd ? p : m), data[0]);
  const maxDd = risk.drawdown?.max_drawdown != null ? risk.drawdown.max_drawdown * 100 : trough.dd;
  const minY = Math.min(trough.dd, maxDd);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-[11px] text-mist-500">
        Max drawdown
        <InfoTip
          term="drawdown"
          size={11}
          current={`${maxDd.toFixed(2)}% peak-to-trough decline on ${fmtDate(trough.date, { year: "numeric" })}. This is the worst loss you would have seen from a portfolio high point.`}
        />
        <span className="num text-sm font-semibold text-mist-100">{maxDd.toFixed(2)}%</span>
        <span>on {fmtDate(trough.date, { year: "numeric" })}</span>
      </div>
      <div className="h-[260px]">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 10, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid {...GRID_PROPS} />
            <XAxis
              dataKey="date"
              {...AXIS_PROPS}
              minTickGap={48}
              tickFormatter={(d: string) => fmtDate(d, { year: "2-digit" })}
            />
            <YAxis
              {...AXIS_PROPS}
              axisLine={false}
              width={48}
              domain={[Math.floor(minY * 1.1), 0]}
              tickFormatter={(v: number) => `${v.toFixed(0)}%`}
            />
            <ReferenceLine y={0} stroke={INK.axis} />
            <Tooltip content={<DrawdownTooltip />} cursor={TOOLTIP_STYLE.cursor} />
            <Area
              type="monotone"
              dataKey="dd"
              stroke={DIVERGING.neg}
              strokeWidth={1.5}
              fill={DIVERGING.neg}
              fillOpacity={0.12}
              baseValue={0}
              isAnimationActive={false}
              dot={false}
              activeDot={{ r: 3.5, fill: DIVERGING.neg, stroke: "#0e141d", strokeWidth: 2 }}
            />
            <ReferenceDot
              x={trough.date}
              y={trough.dd}
              r={4}
              fill={DIVERGING.neg}
              stroke="#0e141d"
              strokeWidth={2}
              label={{
                value: `Max ${maxDd.toFixed(1)}%`,
                position: "bottom",
                fill: INK.secondary,
                fontSize: 11,
              }}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// --- Attribution -------------------------------------------------------------
function RiskAttrTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: { payload: { symbol: string; pct: number; component: number | null; weight: number | null } }[];
}) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div style={TOOLTIP_STYLE.contentStyle} className="px-3 py-2">
      <div className="num font-semibold" style={{ color: INK.primary }}>
        {d.pct.toFixed(1)}% of risk
      </div>
      <div className="text-[11px]" style={{ color: INK.muted }}>
        <span className="font-mono">{d.symbol}</span>
        {d.weight != null && ` · weight ${(d.weight * 100).toFixed(1)}%`}
        {d.component != null && ` · σ contrib ${usd(d.component)}`}
      </div>
    </div>
  );
}

function AttributionPanel({ risk }: { risk: PortfolioRisk }) {
  const riskRows = [...(risk.risk_attribution ?? [])]
    .filter((r) => r.pct_of_risk != null && Number.isFinite(r.pct_of_risk))
    .sort((a, b) => (b.pct_of_risk ?? 0) - (a.pct_of_risk ?? 0))
    .map((r) => ({ symbol: r.symbol, pct: r.pct_of_risk ?? 0, component: r.component, weight: r.weight }));
  const retRows = [...(risk.return_attribution ?? [])].sort(
    (a, b) => (b.contribution ?? -Infinity) - (a.contribution ?? -Infinity),
  );
  const totalContribution = retRows.reduce((s, r) => s + (r.contribution ?? 0), 0);

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div>
        <h4 className="mb-2 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-mist-400">
          Share of portfolio risk (σ)
          <InfoTip term="attribution" size={10} />
        </h4>
        {riskRows.length === 0 ? (
          <p className="py-6 text-xs text-mist-500">No risk attribution available.</p>
        ) : (
          <div style={{ height: riskRows.length * 28 + 30 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={riskRows} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 0 }} barCategoryGap={4}>
                <CartesianGrid {...GRID_PROPS} vertical horizontal={false} />
                <XAxis type="number" {...AXIS_PROPS} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                <YAxis
                  type="category"
                  dataKey="symbol"
                  {...AXIS_PROPS}
                  axisLine={false}
                  width={56}
                  tick={{ fill: INK.secondary, fontSize: 11, fontFamily: "var(--font-mono)" }}
                />
                <ReferenceLine x={0} stroke={INK.axis} />
                <Tooltip content={<RiskAttrTooltip />} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
                <Bar dataKey="pct" fill={SERIES[0]} radius={[0, 3, 3, 0]} isAnimationActive={false} maxBarSize={18}>
                  <LabelList
                    dataKey="pct"
                    position="right"
                    fill={INK.secondary}
                    fontSize={10}
                    formatter={(v: number) => `${v.toFixed(1)}%`}
                  />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div>
        <h4 className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-mist-400">
          Return attribution (lookback)
        </h4>
        {retRows.length === 0 ? (
          <p className="py-6 text-xs text-mist-500">No return attribution available.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[11px]">
              <thead>
                <tr className="border-b border-white/[0.04] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                  <th className="py-1.5 pr-3 font-medium">Symbol</th>
                  <th className="px-3 py-1.5 text-right font-medium">Weight</th>
                  <th className="px-3 py-1.5 text-right font-medium">Return</th>
                  <th className="py-1.5 pl-3 text-right font-medium">Contribution</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.04]">
                {retRows.map((r) => (
                  <tr key={r.symbol}>
                    <td className="py-1.5 pr-3 font-mono font-semibold text-mist-100">{r.symbol}</td>
                    <td className="num px-3 py-1.5 text-right text-mist-400">
                      {r.weight != null ? `${(r.weight * 100).toFixed(1)}%` : "-"}
                    </td>
                    <td className={cn("num px-3 py-1.5 text-right", changeColor(r.return))}>{fracPct(r.return)}</td>
                    <td className={cn("num py-1.5 pl-3 text-right", changeColor(r.contribution))}>
                      {fracPct(r.contribution)}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t border-white/[0.08] text-mist-300">
                  <td className="py-1.5 pr-3 text-[10px] uppercase tracking-wider text-mist-500" colSpan={3}>
                    Total
                  </td>
                  <td className={cn("num py-1.5 pl-3 text-right font-semibold", changeColor(totalContribution))}>
                    {fracPct(totalContribution)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

// --- Scenarios ---------------------------------------------------------------
function ScenariosTable({ risk }: { risk: PortfolioRisk }) {
  const rows = risk.scenarios ?? [];
  if (rows.length === 0) return <p className="py-6 text-center text-xs text-mist-500">No scenarios available.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[520px] text-left text-[11px]">
        <thead>
          <tr className="border-b border-white/[0.04] text-[9px] uppercase tracking-[0.12em] text-mist-500">
            <th className="py-1.5 pr-3 font-medium">
              <span className="inline-flex items-center gap-1">Scenario <InfoTip term="scenario" size={10} /></span>
            </th>
            <th className="px-3 py-1.5 text-right font-medium">P&amp;L $</th>
            <th className="px-3 py-1.5 text-right font-medium">P&amp;L %</th>
            <th className="py-1.5 pl-3 font-medium">Detail</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.04]">
          {rows.map((s, i) => (
            <tr key={`${s.name}-${i}`}>
              <td className="py-2 pr-3">
                <div className="font-medium text-mist-100">{s.name}</div>
                {s.kind && <div className="text-[9.5px] uppercase tracking-wider text-mist-500">{s.kind}</div>}
              </td>
              <td className={cn("num px-3 py-2 text-right", changeColor(s.pnl))}>{signedUsd(s.pnl)}</td>
              <td className={cn("num px-3 py-2 text-right", changeColor(s.pnl_pct))}>{fmtPct(s.pnl_pct, 2)}</td>
              <td className="max-w-[320px] py-2 pl-3 text-mist-500">{s.detail || ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --- Section -----------------------------------------------------------------
/** Risk analytics; the request only fires once the section scrolls into view. */
export function RiskSection({ portfolioId }: { portfolioId: number | null }) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const [tab, setTab] = useState<Tab>("var");

  useEffect(() => {
    if (visible) return;
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setVisible(true);
          obs.disconnect();
        }
      },
      { rootMargin: "200px" },
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [visible]);

  const { data: risk, isLoading, isFetching, error } = usePortfolioRisk(portfolioId, visible);

  return (
    <div ref={ref} className="panel">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.06] px-4 pt-2.5">
        <div className="flex items-center gap-2 pb-2.5">
          <ShieldAlert className="h-3.5 w-3.5 text-mist-400" />
          <span className="font-display text-[13px] font-semibold text-mist-100">Risk</span>
          <InfoTip
            term={tab === "var" ? "var" : tab === "correlation" ? "correlation" : tab === "drawdown" ? "drawdown" : tab === "attribution" ? "attribution" : "scenario"}
            size={12}
          />
          {risk?.as_of && <span className="text-[10px] text-mist-500">as of {fmtDate(risk.as_of, { year: "numeric" })}</span>}
          {isFetching && !isLoading && <span className="text-[10px] text-mist-500">updating...</span>}
        </div>
        <div role="tablist" className="flex gap-1 overflow-x-auto">
          {TABS.map(([t, label]) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={cn(
                "-mb-px whitespace-nowrap border-b-2 px-2.5 pb-2 pt-0.5 text-[11px] font-semibold transition",
                tab === t ? "border-mint-400 text-mist-100" : "border-transparent text-mist-500 hover:text-mist-300",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className={cn("p-4 transition-opacity", isFetching && !isLoading && "opacity-70")}>
        {!visible || isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-16 w-full rounded-xl" />
            <Skeleton className="h-40 w-full rounded-xl" />
          </div>
        ) : error ? (
          <ErrorNote message={error.message || "Could not load risk analytics."} />
        ) : !risk ? (
          <p className="py-6 text-center text-xs text-mist-500">No risk data.</p>
        ) : (
          <div className="space-y-3">
            {risk.error && <ErrorNote message={risk.error} />}
            {tab === "var" && <VarPanel risk={risk} />}
            {tab === "correlation" && <CorrelationHeatmap risk={risk} />}
            {tab === "drawdown" && <DrawdownChart risk={risk} />}
            {tab === "attribution" && <AttributionPanel risk={risk} />}
            {tab === "scenarios" && <ScenariosTable risk={risk} />}
          </div>
        )}
      </div>
    </div>
  );
}

function ErrorNote({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-2 rounded-xl border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-[11px] text-amber-200">
      <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" />
      <span>{message}</span>
    </div>
  );
}
