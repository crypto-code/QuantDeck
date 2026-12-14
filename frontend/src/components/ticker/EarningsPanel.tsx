import { useMemo, type ReactNode } from "react";
import { ArrowDown, ArrowUp, CalendarClock, CheckCircle2, Minus, XCircle } from "lucide-react";
import {
  CartesianGrid,
  ComposedChart,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useEarningsDetail } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtCompact, fmtDate, fmtPct, fmtPctValue, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";
import { AXIS_PROPS, GRID_PROPS, INK, SERIES, SURFACE, TOOLTIP_STYLE } from "@/lib/viz";
import type { EarningsDetail, EstimatePeriod } from "@/lib/types";

const PERIODS: EstimatePeriod[] = ["current_q", "next_q", "current_y", "next_y"];
const PERIOD_LABEL: Record<EstimatePeriod, string> = {
  current_q: "Current qtr",
  next_q: "Next qtr",
  current_y: "Current year",
  next_y: "Next year",
};

const ACTUAL_COLOR = SERIES[0];
const ESTIMATE_COLOR = INK.secondary;

function SubHeader({ children, note, info }: { children: ReactNode; note?: ReactNode; info?: InfoTipProps }) {
  return (
    <div className="mb-2 flex items-baseline justify-between gap-2">
      <h3 className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-mist-400">
        {children}
        {info && <InfoTip size={11} {...info} />}
      </h3>
      {note && <span className="text-[9.5px] text-mist-600">{note}</span>}
    </div>
  );
}

function fmtEps(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "-";
  return fmtPrice(v, 2);
}

/**
 * One label for the fiscal period: "Q3 FY25" passes through, an ISO period end becomes "Sep 2025".
 * Older yfinance rows only carry the report date; companies report after the quarter closes,
 * so those use the last calendar quarter end before the report (Oct 30 report -> "Sep 2025").
 */
export function periodLabel(quarter: string | null | undefined, reportDate: string): string {
  if (quarter && !/^\d{4}-\d{2}-\d{2}/.test(quarter)) return quarter;
  const fmt = (d: string) => fmtDate(d, { month: "short", year: "numeric", day: undefined });
  if (quarter) return fmt(quarter);
  const m = /^(\d{4})-(\d{2})/.exec(reportDate);
  if (!m) return fmt(reportDate);
  const month = Number(m[2]); // 1-12
  const endMonth = Math.floor((month - 1) / 3) * 3; // quarter end strictly before the report month
  const year = endMonth === 0 ? Number(m[1]) - 1 : Number(m[1]);
  const mm = String(endMonth === 0 ? 12 : endMonth).padStart(2, "0");
  return fmt(`${year}-${mm}-01`);
}

function daysUntil(date: string): number | null {
  const d = new Date(date.length <= 10 ? `${date}T00:00:00` : date);
  if (Number.isNaN(d.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d.getTime() - today.getTime()) / 86_400_000);
}

// -- Chart: EPS actual vs estimate --------------------------------------------

type EpsPoint = {
  label: string;
  date: string;
  actual: number | null;
  estimate: number | null;
  surprise: number | null;
};

function EpsTooltip({ active, payload }: { active?: boolean; payload?: { payload: EpsPoint }[] }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div style={TOOLTIP_STYLE.contentStyle} className="px-3 py-2 shadow-xl">
      <div className="text-[10px]" style={{ color: INK.secondary }}>
        {p.label} · reported {fmtDate(p.date, { year: "numeric" })}
      </div>
      <div className="mt-1 space-y-0.5 text-[11px]">
        <div className="flex items-center gap-2">
          <span className="inline-block h-0.5 w-3" style={{ background: ACTUAL_COLOR }} />
          <span className="num font-semibold" style={{ color: INK.primary }}>{fmtEps(p.actual)}</span>
          <span style={{ color: INK.muted }}>actual</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-block h-0.5 w-3" style={{ background: ESTIMATE_COLOR }} />
          <span className="num font-semibold" style={{ color: INK.primary }}>{fmtEps(p.estimate)}</span>
          <span style={{ color: INK.muted }}>estimate</span>
        </div>
        {p.surprise != null && (
          <div className="num pt-0.5" style={{ color: INK.secondary }}>
            surprise {fmtPct(p.surprise, 1)}
          </div>
        )}
      </div>
    </div>
  );
}

function ActualDot(props: { cx?: number; cy?: number; payload?: EpsPoint }) {
  const { cx, cy, payload } = props;
  if (cx == null || cy == null || payload?.actual == null) return <g />;
  return <circle cx={cx} cy={cy} r={4.5} fill={ACTUAL_COLOR} stroke={SURFACE} strokeWidth={2} />;
}

function EstimateDot(props: { cx?: number; cy?: number; payload?: EpsPoint }) {
  const { cx, cy, payload } = props;
  if (cx == null || cy == null || payload?.estimate == null) return <g />;
  return <circle cx={cx} cy={cy} r={4.5} fill={SURFACE} stroke={ESTIMATE_COLOR} strokeWidth={1.5} />;
}

function EpsChart({ points }: { points: EpsPoint[] }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-4 text-[10px] text-mist-400">
        <span className="inline-flex items-center gap-1.5">
          <svg width="10" height="10" aria-hidden>
            <circle cx="5" cy="5" r="4" fill={ACTUAL_COLOR} />
          </svg>
          Actual EPS
        </span>
        <span className="inline-flex items-center gap-1.5">
          <svg width="10" height="10" aria-hidden>
            <circle cx="5" cy="5" r="3.5" fill="none" stroke={ESTIMATE_COLOR} strokeWidth="1.5" />
          </svg>
          Consensus estimate
        </span>
      </div>
      <div className="h-[200px]">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: -8 }}>
            <CartesianGrid {...GRID_PROPS} />
            <XAxis dataKey="label" {...AXIS_PROPS} interval="preserveStartEnd" minTickGap={8} />
            <YAxis
              {...AXIS_PROPS}
              width={48}
              domain={["auto", "auto"]}
              tickFormatter={(v: number) => `$${v.toFixed(2)}`}
            />
            <Tooltip content={<EpsTooltip />} cursor={TOOLTIP_STYLE.cursor} />
            <Line
              dataKey="estimate"
              stroke="none"
              dot={<EstimateDot />}
              activeDot={{ r: 6, fill: SURFACE, stroke: ESTIMATE_COLOR, strokeWidth: 1.5 }}
              isAnimationActive={false}
              connectNulls={false}
            />
            <Line
              dataKey="actual"
              stroke="none"
              dot={<ActualDot />}
              activeDot={{ r: 6, fill: ACTUAL_COLOR, stroke: SURFACE, strokeWidth: 2 }}
              isAnimationActive={false}
              connectNulls={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// -- Surprise list ------------------------------------------------------------

function SurpriseBadge({ pct }: { pct: number | null }) {
  if (pct == null || !Number.isFinite(pct)) return <span className="text-[10px] text-mist-600">-</span>;
  if (Math.abs(pct) < 0.5) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-mist-300">
        <Minus className="h-3 w-3" aria-hidden /> In line
      </span>
    );
  }
  const beat = pct > 0;
  const Icon = beat ? CheckCircle2 : XCircle;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-[10px] font-semibold",
        beat ? "text-mint-400" : "text-rose-400",
      )}
    >
      <Icon className="h-3 w-3" aria-hidden />
      {beat ? "Beat" : "Miss"}
    </span>
  );
}

// -- Change arrow for EPS trend -----------------------------------------------

function TrendCell({ current, past }: { current: number | null; past: number | null }) {
  if (past == null) return <span className="text-mist-600">-</span>;
  const diff = current != null ? current - past : null;
  const pct = diff != null && past !== 0 ? (diff / Math.abs(past)) * 100 : null;
  return (
    <span className="inline-flex items-center justify-end gap-1">
      <span className="num text-mist-300">{fmtEps(past)}</span>
      {diff != null && Math.abs(diff) > 1e-9 ? (
        <span
          className={cn("inline-flex items-center text-[9px]", diff > 0 ? "text-mint-400" : "text-rose-400")}
          title={`Current is ${diff > 0 ? "above" : "below"} this by ${fmtEps(Math.abs(diff))}${pct != null ? ` (${fmtPct(pct, 1)})` : ""}`}
        >
          {diff > 0 ? <ArrowUp className="h-2.5 w-2.5" aria-label="revised up since" /> : <ArrowDown className="h-2.5 w-2.5" aria-label="revised down since" />}
          {pct != null && <span className="num">{Math.abs(pct).toFixed(1)}%</span>}
        </span>
      ) : diff != null ? (
        <span className="text-[9px] text-mist-600" title="Unchanged">=</span>
      ) : null}
    </span>
  );
}

// -- Revision history small multiples -----------------------------------------

function MiniLine({
  title,
  data,
  dataKey,
  color,
}: {
  title: string;
  data: EarningsDetail["revision_history"];
  dataKey: "current_q_eps" | "current_y_eps";
  color: string;
}) {
  const pts = data.filter((d) => d[dataKey] != null);
  const last = pts[pts.length - 1]?.[dataKey] ?? null;
  return (
    <div className="rounded-lg border border-white/[0.05] p-2.5">
      <div className="mb-1 flex items-baseline justify-between text-[10px]">
        <span className="text-mist-400">{title}</span>
        <span className="num font-semibold text-mist-100">{fmtEps(last)}</span>
      </div>
      {pts.length < 2 ? (
        <p className="py-6 text-center text-[10px] text-mist-600">Not enough points yet</p>
      ) : (
        <div className="h-[110px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={pts} margin={{ top: 6, right: 6, bottom: 0, left: -12 }}>
              <CartesianGrid {...GRID_PROPS} />
              <XAxis
                dataKey="date"
                {...AXIS_PROPS}
                tickFormatter={(v: string) => fmtDate(v)}
                interval="preserveStartEnd"
                minTickGap={24}
              />
              <YAxis
                {...AXIS_PROPS}
                width={44}
                domain={["auto", "auto"]}
                tickFormatter={(v: number) => `$${v.toFixed(2)}`}
              />
              <Tooltip
                {...TOOLTIP_STYLE}
                labelFormatter={(v: string) => fmtDate(v, { year: "numeric" })}
                formatter={(v: number) => [fmtEps(v), title]}
              />
              <Line
                type="monotone"
                dataKey={dataKey}
                stroke={color}
                strokeWidth={1.5}
                dot={false}
                activeDot={{ r: 3.5, fill: color, stroke: SURFACE, strokeWidth: 2 }}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

// -- Panel --------------------------------------------------------------------

export function EarningsPanel({ symbol }: { symbol: string }) {
  const { data, isLoading, isError, error } = useEarningsDetail(symbol);

  const history = useMemo(() => data?.history ?? [], [data]);
  const points: EpsPoint[] = useMemo(
    () =>
      [...history]
        .reverse()
        .map((h) => ({
          label: periodLabel(h.quarter, h.date),
          date: h.date,
          actual: h.eps_actual,
          estimate: h.eps_estimate,
          surprise: h.surprise_pct,
        })),
    [history],
  );

  if (isLoading) {
    return (
      <div className="space-y-3 p-1">
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-48 w-full" />
        {[...Array(4)].map((_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
    );
  }

  if (isError || !data) {
    return (
      <p className="py-8 text-center text-xs text-mist-500">
        Couldn't load earnings data{error instanceof Error && error.message ? `: ${error.message}` : "."}
      </p>
    );
  }

  const estimates = PERIODS.filter((p) => data.estimates?.[p]);
  const trend = data.eps_trend ?? [];
  const revisions = data.revisions ?? [];
  const revHistory = data.revision_history ?? [];
  const hasAnything =
    history.length > 0 || estimates.length > 0 || trend.length > 0 || revisions.length > 0 || data.next_date;

  const nextIn = data.next_date ? daysUntil(data.next_date) : null;
  const hasChartData = points.some((p) => p.actual != null || p.estimate != null);

  // Plain-language reads for the tooltips.
  const scored = history.slice(0, 8).filter((h) => h.surprise_pct != null && Number.isFinite(h.surprise_pct));
  const beats = scored.filter((h) => (h.surprise_pct as number) >= 0.5).length;
  const misses = scored.filter((h) => (h.surprise_pct as number) <= -0.5).length;
  const avgSurprise = scored.length ? scored.reduce((a, h) => a + (h.surprise_pct as number), 0) / scored.length : null;
  const surpriseRead =
    scored.length > 0
      ? `Beat ${beats}, missed ${misses} of the last ${scored.length} reports; average surprise ${fmtPct(avgSurprise, 1)}.`
      : undefined;
  const cqTrend = trend.find((t) => t.period === "current_q") ?? trend[0];
  const trendRead =
    cqTrend && cqTrend.current != null && cqTrend.d30 != null && cqTrend.d30 !== 0
      ? (() => {
          const chg = ((cqTrend.current - cqTrend.d30) / Math.abs(cqTrend.d30)) * 100;
          const label = PERIOD_LABEL[cqTrend.period] ?? cqTrend.period;
          return Math.abs(chg) < 0.05
            ? `${label} consensus is unchanged over 30 days.`
            : `${label} consensus EPS is ${chg > 0 ? "up" : "down"} ${Math.abs(chg).toFixed(1)}% over 30 days: estimates are being revised ${chg > 0 ? "up" : "down"}.`;
        })()
      : undefined;
  const ups30 = revisions.reduce((a, r) => a + (r.up_30d ?? 0), 0);
  const downs30 = revisions.reduce((a, r) => a + (r.down_30d ?? 0), 0);
  const revisionsRead =
    ups30 + downs30 > 0
      ? `Last 30 days: ${ups30} upward vs ${downs30} downward revisions across periods${
          ups30 > downs30 ? " (net positive)." : ups30 < downs30 ? " (net negative)." : "."
        }`
      : "No analysts revised in the last 30 days.";

  return (
    <div className="space-y-5">
      {/* Header chips */}
      <div className="flex flex-wrap items-center gap-2 px-1">
        {data.next_date ? (
          <span className="inline-flex items-center gap-1.5 rounded-md border border-sky-400/25 bg-sky-400/10 px-2 py-1 text-[10.5px] font-semibold text-sky-300">
            <CalendarClock className="h-3.5 w-3.5" aria-hidden />
            Next report {fmtDate(data.next_date, { year: "numeric" })}
            {nextIn != null && nextIn >= 0 && (
              <span className="font-normal text-sky-300/80">
                · {nextIn === 0 ? "today" : nextIn === 1 ? "tomorrow" : `in ${nextIn} days`}
              </span>
            )}
          </span>
        ) : (
          <span className="rounded-md border border-white/[0.07] px-2 py-1 text-[10.5px] text-mist-500">
            Next report date not announced
          </span>
        )}
        <InfoTip
          term="earnings_date"
          size={11}
          current={
            nextIn != null && nextIn >= 0 && nextIn <= 14
              ? `Report is ${nextIn === 0 ? "today" : `${nextIn} day${nextIn === 1 ? "" : "s"} away`}: expect larger price swings and elevated option prices around it.`
              : undefined
          }
        />
        {data.last_report_date && (
          <span className="text-[10px] text-mist-500">Last reported {fmtDate(data.last_report_date, { year: "numeric" })}</span>
        )}
        <span className="ml-auto text-[9.5px] text-mist-600">
          {data.source}
          {data.as_of ? ` · updated ${timeAgo(data.as_of)}` : ""}
        </span>
      </div>

      {data.error && (
        <p className="rounded-md border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-[10.5px] text-amber-400">
          {data.error}
        </p>
      )}

      {!hasAnything ? (
        <p className="py-8 text-center text-xs text-mist-500">No earnings data available for {symbol}.</p>
      ) : (
        <>
          {/* History: chart + surprise list */}
          {history.length > 0 && (
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_220px]">
              <div>
                <SubHeader note="EPS per share, oldest -> newest" info={{ term: "eps_surprise", current: surpriseRead }}>
                  EPS: actual vs estimate
                </SubHeader>
                {hasChartData ? (
                  <EpsChart points={points} />
                ) : (
                  <p className="py-8 text-center text-[11px] text-mist-500">No EPS values reported.</p>
                )}
              </div>
              <div>
                <SubHeader info={{ term: "eps_surprise", current: surpriseRead }}>Surprise</SubHeader>
                <ul className="divide-y divide-white/[0.04]">
                  {history.slice(0, 8).map((h) => (
                    <li key={h.date} className="flex items-center gap-2 py-1.5 text-[11px]">
                      <span className="w-16 shrink-0 text-mist-400">
                        {periodLabel(h.quarter, h.date)}
                      </span>
                      <SurpriseBadge pct={h.surprise_pct} />
                      <span className={cn("num ml-auto", h.surprise_pct == null ? "text-mist-600" : "text-mist-200")}>
                        {fmtPct(h.surprise_pct, 1)}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {/* Estimates table */}
          {estimates.length > 0 && (
            <div>
              <SubHeader note="Consensus · growth vs year-ago" info={{ term: "analyst_estimates" }}>
                Analyst estimates
              </SubHeader>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left">
                  <thead>
                    <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                      <th className="px-2 py-2 font-medium">Period</th>
                      <th className="px-2 py-2 text-right font-medium">EPS avg</th>
                      <th className="px-2 py-2 text-right font-medium">Low - High</th>
                      <th className="px-2 py-2 text-right font-medium">Year ago</th>
                      <th className="px-2 py-2 text-right font-medium">EPS growth</th>
                      <th className="px-2 py-2 text-right font-medium">Revenue avg</th>
                      <th className="px-2 py-2 text-right font-medium">Rev growth</th>
                      <th className="px-2 py-2 text-right font-medium">Analysts</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {estimates.map((p) => {
                      const e = data.estimates[p]!;
                      return (
                        <tr key={p} className="text-[11px] hover:bg-white/[0.02]">
                          <td className="px-2 py-2 text-mist-200">{PERIOD_LABEL[p]}</td>
                          <td className="num px-2 py-2 text-right font-semibold text-mist-100">{fmtEps(e.eps_avg)}</td>
                          <td className="num px-2 py-2 text-right text-mist-400">
                            {fmtEps(e.eps_low)} - {fmtEps(e.eps_high)}
                          </td>
                          <td className="num px-2 py-2 text-right text-mist-400">{fmtEps(e.eps_year_ago)}</td>
                          <td className={cn("num px-2 py-2 text-right", growthTone(e.growth))}>
                            {signedFrac(e.growth)}
                          </td>
                          <td
                            className="num px-2 py-2 text-right text-mist-300"
                            title={
                              e.revenue_low != null || e.revenue_high != null
                                ? `Range ${fmtCompact(e.revenue_low)} - ${fmtCompact(e.revenue_high)}`
                                : undefined
                            }
                          >
                            {e.revenue_avg != null ? `$${fmtCompact(e.revenue_avg)}` : "-"}
                          </td>
                          <td className={cn("num px-2 py-2 text-right", growthTone(e.revenue_growth))}>
                            {signedFrac(e.revenue_growth)}
                          </td>
                          <td className="num px-2 py-2 text-right text-mist-500">{e.n_analysts ?? "-"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="grid gap-5 2xl:grid-cols-2">
            {/* EPS trend */}
            {trend.length > 0 && (
              <div>
                <SubHeader note="Arrow: current vs then" info={{ term: "estimate_revisions", current: trendRead }}>
                  EPS estimate trend
                </SubHeader>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[420px] text-left">
                    <thead>
                      <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                        <th className="px-2 py-2 font-medium">Period</th>
                        <th className="px-2 py-2 text-right font-medium">Current</th>
                        <th className="px-2 py-2 text-right font-medium">7d ago</th>
                        <th className="px-2 py-2 text-right font-medium">30d ago</th>
                        <th className="px-2 py-2 text-right font-medium">60d ago</th>
                        <th className="px-2 py-2 text-right font-medium">90d ago</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.04]">
                      {trend.map((t) => (
                        <tr key={t.period} className="text-[11px]">
                          <td className="whitespace-nowrap px-2 py-2 text-mist-200">{PERIOD_LABEL[t.period] ?? t.period}</td>
                          <td className="num px-2 py-2 text-right font-semibold text-mist-100">{fmtEps(t.current)}</td>
                          <td className="px-2 py-2 text-right"><TrendCell current={t.current} past={t.d7} /></td>
                          <td className="px-2 py-2 text-right"><TrendCell current={t.current} past={t.d30} /></td>
                          <td className="px-2 py-2 text-right"><TrendCell current={t.current} past={t.d60} /></td>
                          <td className="px-2 py-2 text-right"><TrendCell current={t.current} past={t.d90} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Revisions */}
            {revisions.length > 0 && (
              <div>
                <SubHeader note="Number of analysts revising" info={{ term: "estimate_revisions", current: revisionsRead }}>
                  EPS revisions
                </SubHeader>
                <table className="w-full text-left">
                  <thead>
                    <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                      <th className="px-2 py-2 font-medium">Period</th>
                      <th className="px-2 py-2 text-right font-medium">Up 7d</th>
                      <th className="px-2 py-2 text-right font-medium">Up 30d</th>
                      <th className="px-2 py-2 text-right font-medium">Down 7d</th>
                      <th className="px-2 py-2 text-right font-medium">Down 30d</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {revisions.map((r) => (
                      <tr key={r.period} className="text-[11px]">
                        <td className="px-2 py-2 text-mist-200">{PERIOD_LABEL[r.period] ?? r.period}</td>
                        <RevCell n={r.up_7d} dir="up" />
                        <RevCell n={r.up_30d} dir="up" />
                        <RevCell n={r.down_7d} dir="down" />
                        <RevCell n={r.down_30d} dir="down" />
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Revision history */}
          <div>
            <SubHeader
              note="Consensus EPS snapshot per day"
              info={{
                term: "estimate_revisions",
                title: "Estimate history",
                body: "The consensus EPS estimate recorded once a day, so you can see how expectations have drifted.",
              }}
            >
              Estimate history
            </SubHeader>
            {revHistory.length >= 2 ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <MiniLine title="Current qtr EPS" data={revHistory} dataKey="current_q_eps" color={SERIES[0]} />
                <MiniLine title="Current year EPS" data={revHistory} dataKey="current_y_eps" color={SERIES[0]} />
              </div>
            ) : (
              <p className="rounded-lg border border-dashed border-white/[0.07] px-3 py-4 text-center text-[10.5px] text-mist-500">
                Estimate history builds up daily - {revHistory.length === 1 ? "1 snapshot so far" : "no snapshots yet"}.
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function signedFrac(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "-";
  return `${v > 0 ? "+" : ""}${fmtPctValue(v, 1)}`;
}

function growthTone(v: number | null | undefined): string {
  if (v == null || v === 0) return "text-mist-400";
  return v > 0 ? "text-mint-400" : "text-rose-400";
}

function RevCell({ n, dir }: { n: number | null; dir: "up" | "down" }) {
  if (n == null) return <td className="num px-2 py-2 text-right text-mist-600">-</td>;
  const Icon = dir === "up" ? ArrowUp : ArrowDown;
  return (
    <td className="px-2 py-2 text-right">
      <span
        className={cn(
          "num inline-flex items-center gap-0.5",
          n === 0 ? "text-mist-600" : dir === "up" ? "text-mint-400" : "text-rose-400",
        )}
      >
        {n > 0 && <Icon className="h-2.5 w-2.5" aria-hidden />}
        {n}
      </span>
    </td>
  );
}
