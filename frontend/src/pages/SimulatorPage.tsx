import { useState, useMemo, useEffect, useRef } from "react";
import { Activity, Play, Trash2, ChevronDown, ChevronRight, Users, Dna } from "lucide-react";
import {
  useSimRuns,
  useSimRun,
  useStartSimulation,
  useDeleteSimRun,
  useWatchlistSymbols,
  useSimSSE,
  useSimGroupSSE,
  useSimGroup,
} from "@/api/queries";
import { cn } from "@/lib/utils";
import { fmtPct } from "@/lib/format";
import type { SimRun, SimEquityPoint, SimTrade, SimGroupRunSummary } from "@/lib/types";

// Symbol color palette for individual stock lines
const SYM_COLORS = ["#38bdf8", "#a78bfa", "#fb923c", "#f472b6", "#84cc16", "#22d3ee", "#e879f9"];

// ---- Multi-line stock chart with hover tooltips
function StockChart({
  curve,
  trades = [],
  drawIn = false,
  initialCapital = 10000,
  extraCurves = [],
}: {
  curve: SimEquityPoint[];
  trades?: SimTrade[];
  drawIn?: boolean;
  initialCapital?: number;
  extraCurves?: Array<{ points: SimEquityPoint[]; color: string; dash?: boolean; label?: string }>;
}) {
  const portRef = useRef<SVGPathElement>(null);
  const hasAnimated = useRef(false);
  const svgRef = useRef<SVGSVGElement>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    if (drawIn && !hasAnimated.current && portRef.current) {
      hasAnimated.current = true;
      const el = portRef.current;
      el.style.strokeDasharray = "1";
      el.style.strokeDashoffset = "1";
      el.setAttribute("pathLength", "1");
      requestAnimationFrame(() => {
        el.style.transition = "stroke-dashoffset 1.5s ease-out";
        el.style.strokeDashoffset = "0";
      });
    }
  }, [drawIn]);

  if (!curve || curve.length < 2) {
    return <div className="flex h-48 items-center justify-center text-mist-600 text-xs">Waiting for data...</div>;
  }

  const width = 700;
  const height = 230;
  const pad = { top: 16, right: 130, bottom: 28, left: 60 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  // Extract distinct symbols from symbol_prices
  const symbols: string[] = [];
  for (const pt of curve) {
    if (pt.symbol_prices) {
      for (const sym of Object.keys(pt.symbol_prices)) {
        if (!symbols.includes(sym)) symbols.push(sym);
      }
      break;
    }
  }

  // Start prices for normalization
  const startPrices: Record<string, number> = {};
  for (const sym of symbols) {
    for (const pt of curve) {
      const p = pt.symbol_prices?.[sym];
      if (p != null && p > 0) { startPrices[sym] = p; break; }
    }
  }

  const normalizedSymVals = (sym: string): (number | null)[] =>
    curve.map(pt => {
      const p = pt.symbol_prices?.[sym];
      const sp = startPrices[sym];
      return (p != null && sp) ? initialCapital * p / sp : null;
    });

  const allVals = [
    ...curve.map(p => p.portfolio_value_usd),
    ...curve.map(p => p.benchmark_value_usd),
    ...symbols.flatMap(sym => normalizedSymVals(sym).filter((v): v is number => v != null)),
    ...extraCurves.flatMap(ec => ec.points.map(p => p.portfolio_value_usd)),
  ].filter(v => v > 0 && isFinite(v));

  const minV = allVals.length ? Math.min(...allVals) * 0.995 : 0;
  const maxV = allVals.length ? Math.max(...allVals) * 1.005 : initialCapital * 1.1;
  const rangeV = maxV - minV || 1;

  const toX = (i: number, total: number) => pad.left + (i / Math.max(total - 1, 1)) * innerW;
  const toY = (v: number) => pad.top + innerH - ((v - minV) / rangeV) * innerH;

  const makePath = (pts: SimEquityPoint[], key: (p: SimEquityPoint) => number) =>
    pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(i, pts.length).toFixed(1)},${toY(key(p)).toFixed(1)}`).join(" ");

  const portPath = makePath(curve, p => p.portfolio_value_usd);
  const bmPath = makePath(curve, p => p.benchmark_value_usd);

  const yTicks = Array.from({ length: 4 }, (_, i) => {
    const v = minV + (i / 3) * (maxV - minV);
    return { y: toY(v), label: `$${Math.round(v / 1000)}k` };
  });

  const nTicks = Math.min(5, curve.length);
  const tickIndices = nTicks > 1
    ? Array.from({ length: nTicks }, (_, i) => Math.round((i / (nTicks - 1)) * (curve.length - 1)))
    : [0];

  const handleMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const svgX = ((e.clientX - rect.left) / rect.width) * width;
    const relX = svgX - pad.left;
    const pct = relX / innerW;
    const idx = Math.max(0, Math.min(curve.length - 1, Math.round(pct * (curve.length - 1))));
    setHoverIdx(idx);
  };

  const hoveredPoint = hoverIdx !== null ? curve[hoverIdx] : null;
  const hoveredTrades = hoverIdx !== null
    ? trades.filter(t => t.date === curve[hoverIdx!].date)
    : [];

  return (
    <div className="relative overflow-x-auto">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${width} ${height}`}
        className="w-full max-w-full"
        style={{ minWidth: 320 }}
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {yTicks.map((t, i) => (
          <g key={i}>
            <line x1={pad.left} x2={width - pad.right} y1={t.y} y2={t.y} stroke="rgba(255,255,255,0.05)" strokeWidth={1} />
            <text x={pad.left - 6} y={t.y + 4} textAnchor="end" fontSize={9} fill="#94a3b8">{t.label}</text>
          </g>
        ))}

        {symbols.map((sym, si) => {
          if (!startPrices[sym]) return null;
          const color = SYM_COLORS[si % SYM_COLORS.length];
          const vals = normalizedSymVals(sym);
          const pathParts: string[] = [];
          vals.forEach((v, i) => {
            if (v == null) return;
            pathParts.push(`${(i === 0 || vals[i - 1] == null) ? "M" : "L"}${toX(i, vals.length).toFixed(1)},${toY(v).toFixed(1)}`);
          });
          if (pathParts.length < 2) return null;
          return <path key={sym} d={pathParts.join(" ")} fill="none" stroke={color} strokeWidth={1} opacity={0.45} />;
        })}

        {trades.map((trade, ti) => {
          const symIdx = symbols.indexOf(trade.symbol);
          if (symIdx < 0) return null;
          const curveIdx = curve.findIndex(p => p.date >= trade.date);
          if (curveIdx < 0) return null;
          const vals = normalizedSymVals(trade.symbol);
          const v = vals[curveIdx];
          if (v == null) return null;
          const x = toX(curveIdx, curve.length);
          const y = toY(v);
          const isBuy = trade.action === "buy";
          return (
            <g key={`trade-${ti}`} style={{ animation: `fadeIn 0.3s ease-out ${ti * 40}ms both` }}>
              <circle cx={x} cy={y} r={4.5} fill={isBuy ? "#34d399" : "#f87171"} opacity={0.9} />
              <text x={x} y={isBuy ? y - 8 : y + 13} textAnchor="middle" fontSize={7.5} fill={isBuy ? "#34d399" : "#f87171"}>
                {isBuy ? "▲" : "▼"}
              </text>
            </g>
          );
        })}

        <path d={bmPath} fill="none" stroke="#94a3b8" strokeWidth={1.5} strokeDasharray="4 2" opacity={0.5} />

        {extraCurves.map((ec, i) =>
          ec.points.length >= 2 ? (
            <path key={i} d={makePath(ec.points, p => p.portfolio_value_usd)} fill="none" stroke={ec.color} strokeWidth={1.5} strokeDasharray={ec.dash ? "4 2" : undefined} opacity={0.7} />
          ) : null
        )}

        <path ref={portRef} d={portPath} fill="none" stroke="#34d399" strokeWidth={2.5} />

        {hoverIdx !== null && (
          <>
            <line x1={toX(hoverIdx, curve.length)} x2={toX(hoverIdx, curve.length)} y1={pad.top} y2={height - pad.bottom} stroke="rgba(255,255,255,0.18)" strokeWidth={1} strokeDasharray="3 2" />
            <circle cx={toX(hoverIdx, curve.length)} cy={toY(curve[hoverIdx].portfolio_value_usd)} r={3.5} fill="#34d399" stroke="#0f172a" strokeWidth={1.5} />
          </>
        )}

        {tickIndices.map((idx, i) => (
          <text key={i} x={toX(idx, curve.length)} y={height - 4} textAnchor="middle" fontSize={9} fill="#64748b">
            {curve[idx].date.slice(0, 7)}
          </text>
        ))}

        <g>
          <line x1={width - pad.right + 6} x2={width - pad.right + 22} y1={pad.top + 8} y2={pad.top + 8} stroke="#34d399" strokeWidth={2.5} />
          <text x={width - pad.right + 26} y={pad.top + 12} fontSize={8.5} fill="#94a3b8">Portfolio</text>
          <line x1={width - pad.right + 6} x2={width - pad.right + 22} y1={pad.top + 20} y2={pad.top + 20} stroke="#94a3b8" strokeWidth={1.5} strokeDasharray="4 2" />
          <text x={width - pad.right + 26} y={pad.top + 24} fontSize={8.5} fill="#94a3b8">SPY</text>
          {symbols.slice(0, 7).map((sym, si) => (
            <g key={sym}>
              <line x1={width - pad.right + 6} x2={width - pad.right + 22} y1={pad.top + 32 + si * 13} y2={pad.top + 32 + si * 13} stroke={SYM_COLORS[si % SYM_COLORS.length]} strokeWidth={1.5} />
              <text x={width - pad.right + 26} y={pad.top + 36 + si * 13} fontSize={8.5} fill={SYM_COLORS[si % SYM_COLORS.length]} opacity={0.85}>{sym}</text>
            </g>
          ))}
        </g>
      </svg>

      {hoverIdx !== null && hoveredPoint && (
        <div
          className="pointer-events-none absolute z-10 rounded-xl border border-white/[0.1] bg-[#0a0f1a]/95 px-3 py-2 text-[10px] shadow-xl backdrop-blur-sm min-w-[170px]"
          style={{
            left: `${Math.min(Math.max((toX(hoverIdx, curve.length) / width) * 100 + 1, 2), 55)}%`,
            top: "8%",
          }}
        >
          <div className="font-semibold text-mist-200 mb-1.5">
            {hoveredPoint.datetime?.replace("T", " ") ?? hoveredPoint.date}
          </div>
          <div className="space-y-0.5">
            <div className="text-mint-400 font-semibold">
              Portfolio ${hoveredPoint.portfolio_value_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </div>
            <div className="text-mist-500">
              SPY ${hoveredPoint.benchmark_value_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </div>
            {symbols.map((sym, si) => {
              const price = hoveredPoint.symbol_prices?.[sym];
              return price ? (
                <div key={sym} style={{ color: SYM_COLORS[si % SYM_COLORS.length] }} className="opacity-85">
                  {sym} ${price.toFixed(2)}
                </div>
              ) : null;
            })}
          </div>
          {hoveredTrades.length > 0 && (
            <div className="mt-1.5 border-t border-white/[0.1] pt-1.5 space-y-0.5">
              {hoveredTrades.map((t, i) => (
                <div key={i} className={cn("font-semibold", t.action === "buy" ? "text-mint-400" : "text-rose-400")}>
                  {t.action === "buy" ? "▲ BUY" : "▼ SELL"} {t.symbol} - {t.shares.toFixed(2)}sh @ ${t.price.toFixed(2)}
                  <span className="ml-1 text-mist-500 font-normal">${t.dollar_amount.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  {t.datetime && (
                    <div className="text-mist-500 font-normal">{t.datetime.slice(11, 19)}</div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <style>{`@keyframes fadeIn { from { opacity:0; transform:translateY(4px); } to { opacity:1; transform:none; } }`}</style>
    </div>
  );
}

// ---- Population multi-curve chart
const PROFILE_COLORS: Record<string, string> = {
  Conservative: "#38bdf8",
  Balanced: "#34d399",
  Aggressive: "#fbbf24",
};

function PopulationChart({ runs, bestLabel }: { runs: SimGroupRunSummary[]; bestLabel: string | null }) {
  const allPoints = runs.flatMap((r) => r.partial_equity_curve.map((p) => p.portfolio_value_usd));
  if (allPoints.length === 0) return <div className="flex h-48 items-center justify-center text-mist-600 text-xs">Waiting for data...</div>;

  const width = 600;
  const height = 180;
  const pad = { top: 12, right: 90, bottom: 24, left: 60 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const minV = Math.min(...allPoints) * 0.995;
  const maxV = Math.max(...allPoints) * 1.005;
  const rangeV = maxV - minV || 1;

  const toX = (i: number, total: number) => pad.left + (i / Math.max(total - 1, 1)) * innerW;
  const toY = (v: number) => pad.top + innerH - ((v - minV) / rangeV) * innerH;
  const yTicks = [minV, (minV + maxV) / 2, maxV].map((v) => ({ y: toY(v), label: `$${Math.round(v / 1000)}k` }));

  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full max-w-full" style={{ minWidth: 300 }}>
        {yTicks.map((t, i) => (
          <line key={i} x1={pad.left} x2={width - pad.right} y1={t.y} y2={t.y} stroke="rgba(255,255,255,0.05)" strokeWidth={1} />
        ))}
        {yTicks.map((t, i) => (
          <text key={i} x={pad.left - 6} y={t.y + 4} textAnchor="end" fontSize={9} fill="#94a3b8">{t.label}</text>
        ))}
        {runs.map((run) => {
          const pts = run.partial_equity_curve;
          if (pts.length < 2) return null;
          const color = PROFILE_COLORS[run.label ?? ""] ?? "#94a3b8";
          const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${toX(i, pts.length).toFixed(1)},${toY(p.portfolio_value_usd).toFixed(1)}`).join(" ");
          const lastX = toX(pts.length - 1, pts.length);
          const lastY = toY(pts[pts.length - 1].portfolio_value_usd);
          const isWinner = run.label === bestLabel;
          return (
            <g key={run.id}>
              <path d={d} fill="none" stroke={color} strokeWidth={isWinner ? 2.5 : 1.5} opacity={isWinner ? 1 : 0.65} />
              {isWinner && (
                <text x={lastX + 4} y={lastY + 4} fontSize={9} fill={color}>⭐ {run.label}</text>
              )}
              {!isWinner && (
                <text x={lastX + 4} y={lastY + 4} fontSize={9} fill={color} opacity={0.7}>{run.label}</text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ---- Animated P&L counter
function LivePnL({ pnl }: { pnl: number }) {
  const [displayed, setDisplayed] = useState(0);
  const rafRef = useRef<number>(0);
  const prevRef = useRef(0);

  useEffect(() => {
    const start = prevRef.current;
    const end = pnl;
    const duration = 400;
    const t0 = performance.now();

    const tick = (now: number) => {
      const elapsed = now - t0;
      const progress = Math.min(1, elapsed / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplayed(Math.round(start + (end - start) * eased));
      if (progress < 1) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        prevRef.current = end;
      }
    };

    cancelAnimationFrame(rafRef.current);
    rafRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafRef.current);
  }, [pnl]);

  const isPos = displayed >= 0;
  return (
    <div className={cn("text-2xl font-semibold num tabular-nums", isPos ? "text-mint-400" : "text-rose-400")}>
      {isPos ? "+" : "-"}${Math.abs(displayed).toLocaleString()}
    </div>
  );
}

// ---- metric tile
function Tile({ label, value, sub, positive }: { label: string; value: string; sub?: string; positive?: boolean }) {
  return (
    <div className="rounded-xl border border-white/[0.07] bg-white/[0.03] px-4 py-3">
      <div className="text-[9.5px] uppercase tracking-widest text-mist-500">{label}</div>
      <div className={cn("num text-xl font-semibold mt-0.5", positive === undefined ? "text-mist-100" : positive ? "text-mint-400" : "text-rose-400")}>{value}</div>
      {sub && <div className="text-[9px] text-mist-600 mt-0.5">{sub}</div>}
    </div>
  );
}

// ---- history sidebar row
function RunRow({ run, active, onClick, onDelete }: { run: SimRun; active: boolean; onClick: () => void; onDelete: () => void }) {
  const cfg = run.config as Record<string, unknown>;
  const ret = run.metrics_summary?.total_return_pct;
  return (
    <div
      onClick={onClick}
      className={cn(
        "cursor-pointer rounded-lg border px-3 py-2 transition",
        active ? "border-mint-400/30 bg-mint-400/[0.06]" : "border-white/[0.05] hover:border-white/[0.1] hover:bg-white/[0.03]",
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          {run.profile_label && (
            <span className="rounded px-1 py-0.5 text-[8.5px] font-semibold"
              style={{ backgroundColor: `${PROFILE_COLORS[run.profile_label] ?? "#94a3b8"}22`, color: PROFILE_COLORS[run.profile_label] ?? "#94a3b8" }}>
              {run.profile_label}
            </span>
          )}
          <span className="text-[10px] text-mist-400">{String(cfg.start_date ?? "").slice(0, 7)}</span>
        </div>
        <button onClick={(e) => { e.stopPropagation(); onDelete(); }} className="text-mist-600 hover:text-rose-400"><Trash2 className="h-3 w-3" /></button>
      </div>
      <div className="mt-0.5 flex items-center gap-2">
        <span className={cn("text-[11px] font-semibold num", run.status === "done" && ret !== null ? (ret! >= 0 ? "text-mint-400" : "text-rose-400") : "text-mist-400")}>
          {run.status === "done" && ret !== null ? `${ret! >= 0 ? "+" : ""}${ret!.toFixed(1)}%` : run.status}
        </span>
        {run.status === "running" && <span className="text-[9px] text-amber-300">{run.progress_pct.toFixed(0)}%</span>}
      </div>
      <div className="text-[9px] text-mist-600">${Number(cfg.initial_capital ?? 10000).toLocaleString()} · {cfg.allow_shorts ? "shorts" : "long only"}</div>
    </div>
  );
}

// ---- Grouped sidebar row for population/GA runs
function GroupRow({ groupId, runs, active, onClick, onDeleteAll }: {
  groupId: string;
  runs: SimRun[];
  active: boolean;
  onClick: () => void;
  onDeleteAll: () => void;
}) {
  const cfg = runs[0]?.config as Record<string, unknown>;
  const isGA = runs.some(r => r.generation != null);
  const doneRuns = runs.filter(r => r.status === "done");
  const rets = doneRuns.map(r => r.metrics_summary?.total_return_pct ?? -Infinity).filter(v => v !== -Infinity);
  const bestRet = rets.length ? Math.max(...rets) : null;
  const allDone = runs.every(r => r.status === "done" || r.status === "error");
  const anyRunning = runs.some(r => r.status === "running" || r.status === "queued");
  const maxGen = isGA ? Math.max(...runs.map(r => r.generation ?? 1)) : null;

  return (
    <div
      onClick={onClick}
      className={cn(
        "cursor-pointer rounded-lg border px-3 py-2 transition",
        active ? "border-mint-400/30 bg-mint-400/[0.06]" : "border-white/[0.05] hover:border-white/[0.1] hover:bg-white/[0.03]",
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <span className={cn("rounded px-1 py-0.5 text-[8.5px] font-semibold", isGA ? "bg-violet-400/10 text-violet-300" : "bg-sky-400/10 text-sky-300")}>
            {isGA ? `GA x${runs.length}` : `Pop x${runs.length}`}
          </span>
          {isGA && maxGen && <span className="text-[8.5px] text-mist-600">Gen {maxGen}/{3}</span>}
          <span className="text-[10px] text-mist-400">{String(cfg?.start_date ?? "").slice(0, 7)}</span>
        </div>
        <button onClick={(e) => { e.stopPropagation(); onDeleteAll(); }} className="text-mist-600 hover:text-rose-400"><Trash2 className="h-3 w-3" /></button>
      </div>
      <div className="mt-0.5 flex items-center gap-2">
        <span className={cn("text-[11px] font-semibold num", allDone && bestRet !== null ? (bestRet >= 0 ? "text-mint-400" : "text-rose-400") : "text-mist-400")}>
          {allDone && bestRet !== null ? `Best ${bestRet >= 0 ? "+" : ""}${bestRet.toFixed(1)}%` : anyRunning ? "running..." : "queued"}
        </span>
      </div>
      <div className="text-[9px] text-mist-600">${Number(cfg?.initial_capital ?? 10000).toLocaleString()}</div>
    </div>
  );
}

// ---- Group results panel (shown after population/GA run completes)
function GroupResultsPanel({ groupId, initialCapital }: { groupId: string; initialCapital: number }) {
  const { data: groupData, isLoading } = useSimGroup(groupId);

  if (isLoading) return <div className="panel px-4 py-6 text-center text-mist-500 text-xs">Loading results...</div>;
  if (!groupData?.runs.length) return null;

  const runs = groupData.runs;
  const bestSharpe = groupData.best_sharpe;
  const isGA = runs.some(r => r.generation != null);

  const bestRun = runs.find(r => r.label === bestSharpe?.label && r.result?.equity_curve?.length);

  return (
    <div className="space-y-4">
      <div className="panel px-4 py-3">
        <div className="flex items-center justify-between mb-3">
          <div className="text-[11px] font-semibold text-mist-300">
            {isGA ? `Genetic Algorithm - ${new Set(runs.map(r => r.generation)).size} Generations · ${runs.length} Individuals` : "Population Run - 3 Risk Profiles"}
          </div>
          {bestSharpe && (
            <div className="text-[10px] text-mint-400">
              Best: {bestSharpe.label} · Sharpe {bestSharpe.sharpe.toFixed(2)}
            </div>
          )}
        </div>
        <div className="max-h-72 overflow-y-auto">
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 bg-ink-900">
              <tr className="border-b border-white/[0.05] text-left text-[9.5px] uppercase tracking-wider text-mist-500">
                {isGA && <th className="px-2 py-1.5">Gen</th>}
                <th className="px-2 py-1.5">Label</th>
                <th className="px-2 py-1.5 text-right">Return</th>
                <th className="px-2 py-1.5 text-right">Sharpe</th>
                <th className="px-2 py-1.5 text-right">Drawdown</th>
                <th className="px-2 py-1.5 text-right">Trades</th>
              </tr>
            </thead>
            <tbody>
              {[...runs].sort((a, b) => (b.sharpe ?? -99) - (a.sharpe ?? -99)).map(r => {
                const m = r.result?.metrics;
                const isBest = r.label === bestSharpe?.label;
                return (
                  <tr key={r.id} className={cn("border-b border-white/[0.03]", isBest ? "bg-mint-400/[0.05]" : "")}>
                    {isGA && <td className="px-2 py-1.5 text-mist-500 num">{r.generation ?? "-"}</td>}
                    <td className={cn("px-2 py-1.5 font-semibold", isBest ? "text-mint-300" : "text-mist-300")}>
                      {isBest ? "⭐ " : ""}{r.label}
                    </td>
                    <td className={cn("px-2 py-1.5 text-right num", m && m.total_return_pct >= 0 ? "text-mint-400" : "text-rose-400")}>
                      {m ? `${m.total_return_pct >= 0 ? "+" : ""}${m.total_return_pct.toFixed(1)}%` : r.status === "done" ? "-" : r.status}
                    </td>
                    <td className="px-2 py-1.5 text-right text-mist-300 num">{m ? m.sharpe.toFixed(2) : "-"}</td>
                    <td className="px-2 py-1.5 text-right text-rose-400 num">{m ? `${(m.max_drawdown * -100).toFixed(1)}%` : "-"}</td>
                    <td className="px-2 py-1.5 text-right text-mist-500 num">{m ? m.n_trades : "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {bestRun?.result && (
        <div className="panel px-4 py-3">
          <div className="mb-3 text-[11px] font-semibold text-mist-300">
            Best Performer: {bestRun.label}
          </div>
          <StockChart
            curve={bestRun.result.equity_curve}
            trades={bestRun.result.trades}
            drawIn={true}
            initialCapital={initialCapital}
            extraCurves={runs
              .filter(r => r.id !== bestRun.id && r.result?.equity_curve && r.result.equity_curve.length >= 2)
              .slice(0, 5)
              .map((r, i) => ({
                points: r.result!.equity_curve,
                color: SYM_COLORS[i % SYM_COLORS.length],
                dash: true,
              }))}
          />
        </div>
      )}
    </div>
  );
}

// ---- Live single-run panel (shown while running)
function LiveRunPanel({
  runId,
  initialCapital,
  onDone,
}: {
  runId: string;
  initialCapital: number;
  onDone: () => void;
}) {
  const sseData = useSimSSE(runId, true);
  const prevStatus = useRef<string | null>(null);
  const [drawIn, setDrawIn] = useState(false);

  useEffect(() => {
    if (sseData?.status === "done" && prevStatus.current !== "done") {
      setDrawIn(true);
      onDone();
    }
    if (sseData?.status) prevStatus.current = sseData.status;
  }, [sseData?.status, onDone]);

  const curve = sseData?.partial_equity_curve ?? [];
  const trades = sseData?.partial_trades ?? [];
  const pnl = sseData?.latest_pnl_usd ?? 0;
  const progress = sseData?.progress_pct ?? 0;

  return (
    <div className="panel px-4 py-4 space-y-3">
      {/* Progress row */}
      <div className="flex items-center gap-3">
        <div className="flex-1 h-1.5 overflow-hidden rounded-full bg-white/[0.07]">
          <div
            className="h-full rounded-full bg-mint-400/70 transition-all duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
        <span className="text-[11px] text-mist-400 num tabular-nums w-8 text-right">{progress.toFixed(0)}%</span>
      </div>

      {/* P&L counter */}
      <div className="flex items-baseline gap-3">
        <span className="text-[9.5px] uppercase tracking-wider text-mist-500">Running P&L</span>
        <LivePnL pnl={pnl} />
      </div>

      {/* Live chart */}
      {curve.length >= 2 && (
        <StockChart curve={curve} trades={trades} drawIn={drawIn} initialCapital={initialCapital} />
      )}

      {curve.length < 2 && (
        <p className="text-[11px] text-mist-600 text-center py-4">Simulating - chart will appear shortly...</p>
      )}
    </div>
  );
}

// ---- Population live panel
function PopulationLivePanel({
  groupId,
  initialCapital,
  onDone,
}: {
  groupId: string;
  initialCapital: number;
  onDone: () => void;
}) {
  const groupData = useSimGroupSSE(groupId, true);
  const prevAllDone = useRef(false);

  useEffect(() => {
    const allDone = groupData?.runs.every((r) => r.status === "done" || r.status === "error") ?? false;
    // For GA: don't fire onDone until the orchestrator finishes spawning new generations
    if (allDone && !groupData?.ga_active && !prevAllDone.current) {
      prevAllDone.current = true;
      onDone();
    }
  }, [groupData, onDone]);

  const runs = groupData?.runs ?? [];
  const bestLabel = groupData?.best_sharpe?.label ?? null;
  const isGA = runs.some(r => r.generation != null);
  const maxGen = isGA ? Math.max(...runs.map(r => r.generation ?? 1)) : null;
  const activeGenRuns = isGA ? runs.filter(r => r.generation === maxGen) : runs;

  return (
    <div className="panel px-4 py-4 space-y-4">
      <div className="flex items-center gap-2">
        <div className="text-[11px] font-semibold text-mist-300">
          {isGA
            ? `Genetic Algorithm - Generation ${maxGen} of ${3}`
            : "Population Run - 3 risk profiles competing"}
        </div>
        {isGA && maxGen && maxGen > 1 && (
          <span className="text-[9px] text-violet-300 bg-violet-400/10 px-1.5 py-0.5 rounded">{runs.length} individuals total</span>
        )}
      </div>

      {/* Per-profile progress rows - show current generation for GA */}
      <div className="space-y-2">
        {activeGenRuns.map((r) => {
          const color = isGA ? SYM_COLORS[activeGenRuns.indexOf(r) % SYM_COLORS.length] : (PROFILE_COLORS[r.label ?? ""] ?? "#94a3b8");
          const isWinner = r.label === bestLabel && r.status === "done";
          return (
            <div key={r.id} className="flex items-center gap-3">
              <span className="w-20 text-[10px] font-semibold shrink-0" style={{ color }}>{r.label}</span>
              <div className="flex-1 h-1.5 overflow-hidden rounded-full bg-white/[0.07]">
                <div
                  className="h-full rounded-full transition-all duration-500"
                  style={{ width: `${r.progress_pct}%`, backgroundColor: color + "aa" }}
                />
              </div>
              <span className="text-[9px] text-mist-500 num tabular-nums w-8 text-right">{r.progress_pct.toFixed(0)}%</span>
              <span className={cn("text-[10px] font-semibold num tabular-nums w-20 text-right", r.latest_pnl_usd >= 0 ? "text-mint-400" : "text-rose-400")}>
                {r.latest_pnl_usd >= 0 ? "+" : "-"}${Math.abs(r.latest_pnl_usd).toLocaleString()}
              </span>
              {isWinner && <span className="text-[9px] text-amber-300">⭐ best</span>}
            </div>
          );
        })}
      </div>

      {/* Population chart - current generation */}
      {activeGenRuns.some((r) => r.partial_equity_curve.length >= 2) && (
        <PopulationChart runs={activeGenRuns} bestLabel={bestLabel} />
      )}
    </div>
  );
}

export function SimulatorPage() {
  const { data: runsData } = useSimRuns();
  const { mutate: startSim, isPending: starting } = useStartSimulation();
  const { mutate: deleteRun } = useDeleteSimRun();
  const { data: watchlistData } = useWatchlistSymbols();

  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [activeGroupId, setActiveGroupId] = useState<string | null>(null);
  const [liveRunId, setLiveRunId] = useState<string | null>(null);
  const [liveGroupId, setLiveGroupId] = useState<string | null>(null);
  const [showTradeLog, setShowTradeLog] = useState(false);
  const [populationMode, setPopulationMode] = useState(false);
  const [gaMode, setGaMode] = useState(true);
  const [simDone, setSimDone] = useState(false);
  const [drawIn, setDrawIn] = useState(false);

  const [capital, setCapital] = useState("10000");
  const [startDate, setStartDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState(() => {
    const d = new Date();
    d.setMonth(d.getMonth() + 1);
    return d.toISOString().slice(0, 10);
  });
  const [allowShorts, setAllowShorts] = useState(false);
  const [costBps, setCostBps] = useState(10);

  const runs = runsData?.items ?? [];

  // Separate single runs from group runs; deduplicate groups by group_id
  const singleRuns = runs.filter(r => !r.group_id);
  const groupedRunsMap = useMemo(() => {
    const map = new Map<string, SimRun[]>();
    for (const r of runs) {
      if (r.group_id) {
        if (!map.has(r.group_id)) map.set(r.group_id, []);
        map.get(r.group_id)!.push(r);
      }
    }
    return map;
  }, [runs]);

  const currentRun = runs.find((r) => r.id === activeRunId) ?? (activeRunId ? null : runs.find((r) => !r.group_id) ?? runs[0] ?? null);
  const polling = !simDone && (currentRun?.status === "running" || currentRun?.status === "queued");
  const groupPolling = !simDone && Boolean(activeGroupId);

  // liveRunId/liveGroupId track the just-started run regardless of DB status
  // (simulation may finish before useSimRuns refetches, so polling would be false)

  const { data: runDetail } = useSimRun(currentRun?.id ?? null, polling);
  const result = runDetail?.result;
  const metrics = result?.metrics;
  const benchmark = result?.benchmark;

  const symbols = watchlistData?.symbols ?? [];

  const handleRun = () => {
    setSimDone(false);
    setDrawIn(false);
    startSim(
      {
        start_date: startDate,
        end_date: endDate,
        initial_capital: Number(capital) || 10000,
        allow_shorts: allowShorts,
        cost_bps: costBps,
        population: populationMode && !gaMode,
        genetic_algorithm: gaMode,
      },
      {
        onSuccess: (res) => {
          if (res.group_id) {
            setActiveGroupId(res.group_id);
            setLiveGroupId(res.group_id);
            setActiveRunId(null);
            setLiveRunId(null);
          } else if (res.run_id) {
            setActiveRunId(res.run_id);
            setLiveRunId(res.run_id);
            setActiveGroupId(null);
            setLiveGroupId(null);
          }
        },
      },
    );
  };

  const handleSimDone = () => {
    setSimDone(true);
    setDrawIn(true);
    setLiveRunId(null);
    setLiveGroupId(null);
  };

  const totalRet = metrics?.total_return_pct;
  const bmRet = benchmark?.total_return_pct;

  const isForecast = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10);
    const cutoff = new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 10);
    return startDate >= today || startDate >= cutoff;
  }, [startDate]);

  // Live-running display: use liveRunId/liveGroupId so panel shows immediately after
  // clicking Run, even if simulation finishes before useSimRuns refetches.
  const showSingleLive = !!liveRunId && !simDone;
  const showGroupLive = !!liveGroupId && !simDone;

  return (
    <div className="flex h-full gap-4 overflow-hidden px-4 pb-4 pt-4">
      {/* History sidebar */}
      <div className="flex w-56 shrink-0 flex-col gap-2 overflow-y-auto">
        <div className="flex items-center gap-2 pb-1">
          <Activity className="h-4 w-4 text-mint-400" />
          <span className="text-[11px] font-semibold text-mist-300 uppercase tracking-wider">History</span>
        </div>
        {runs.length === 0 && (
          <div className="text-[11px] text-mist-600 py-4 text-center">No runs yet</div>
        )}
        {/* Group rows (population/GA) */}
        {Array.from(groupedRunsMap.entries()).map(([gid, groupRuns]) => (
          <GroupRow
            key={gid}
            groupId={gid}
            runs={groupRuns}
            active={gid === activeGroupId}
            onClick={() => { setActiveGroupId(gid); setActiveRunId(null); setSimDone(false); setDrawIn(false); }}
            onDeleteAll={() => groupRuns.forEach(r => deleteRun(r.id))}
          />
        ))}
        {/* Single runs */}
        {singleRuns.map((run) => (
          <RunRow
            key={run.id}
            run={run}
            active={run.id === currentRun?.id && !activeGroupId}
            onClick={() => { setActiveRunId(run.id); setActiveGroupId(null); setSimDone(false); setDrawIn(false); }}
            onDelete={() => deleteRun(run.id)}
          />
        ))}
      </div>

      {/* Main content */}
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto">
        {/* Config bar */}
        <div className="panel flex flex-wrap items-end gap-3 px-4 py-3">
          <div className="flex flex-col gap-1">
            <label className="text-[9.5px] uppercase tracking-wider text-mist-500">Budget ($)</label>
            <input
              type="number"
              value={capital}
              onChange={(e) => setCapital(e.target.value)}
              className="h-8 w-28 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2 text-sm num text-mist-100 focus:outline-none focus:ring-1 focus:ring-mint-400/40"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-[9.5px] uppercase tracking-wider text-mist-500">Start</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="h-8 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2 text-sm text-mist-100 focus:outline-none focus:ring-1 focus:ring-mint-400/40"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-[9.5px] uppercase tracking-wider text-mist-500">End</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="h-8 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2 text-sm text-mist-100 focus:outline-none focus:ring-1 focus:ring-mint-400/40"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-[9.5px] uppercase tracking-wider text-mist-500">Cost (bps)</label>
            <input
              type="number"
              min={0}
              max={100}
              value={costBps}
              onChange={(e) => setCostBps(Number(e.target.value))}
              className="h-8 w-16 rounded-lg border border-white/[0.1] bg-white/[0.04] px-2 text-sm num text-mist-100 focus:outline-none focus:ring-1 focus:ring-mint-400/40"
            />
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-[11px] text-mist-400">
            <input
              type="checkbox"
              checked={allowShorts}
              onChange={(e) => setAllowShorts(e.target.checked)}
              className="h-3.5 w-3.5 accent-mint-400"
            />
            Allow shorts
          </label>
          <div className="flex flex-col gap-1">
            <label className="text-[9.5px] uppercase tracking-wider text-mist-500">Watchlist ({symbols.length})</label>
            <div className="flex flex-wrap gap-1 max-w-xs">
              {symbols.slice(0, 6).map((s) => (
                <span key={s} className="chip px-1.5 py-0.5 text-[9px]">{s}</span>
              ))}
              {symbols.length > 6 && <span className="chip px-1.5 py-0.5 text-[9px]">+{symbols.length - 6}</span>}
            </div>
          </div>

          {/* Forecast/backtest badge */}
          <span className={cn(
            "self-end mb-0.5 rounded-full px-2.5 py-1 text-[9.5px] font-medium",
            isForecast
              ? "bg-sky-400/10 text-sky-300 border border-sky-400/20"
              : "bg-white/[0.04] text-mist-500 border border-white/[0.07]"
          )}>
            {isForecast ? "Forecast (ML predictions)" : "Backtest (historical)"}
          </span>

          {/* Mode toggle: Single / Population / Genetic */}
          <div className="self-end flex rounded-lg border border-white/[0.1] overflow-hidden">
            <button
              onClick={() => { setPopulationMode(false); setGaMode(false); }}
              className={cn("px-3 py-1.5 text-[10px] font-semibold transition", !populationMode && !gaMode ? "bg-mint-400/15 text-mint-300" : "text-mist-500 hover:bg-white/[0.04]")}
            >
              Single
            </button>
            <button
              onClick={() => { setPopulationMode(true); setGaMode(false); }}
              className={cn("flex items-center gap-1 px-3 py-1.5 text-[10px] font-semibold transition", populationMode && !gaMode ? "bg-mint-400/15 text-mint-300" : "text-mist-500 hover:bg-white/[0.04]")}
            >
              <Users className="h-3 w-3" />
              Population
            </button>
            <button
              onClick={() => { setPopulationMode(false); setGaMode(true); }}
              className={cn("flex items-center gap-1 px-3 py-1.5 text-[10px] font-semibold transition", gaMode ? "bg-violet-400/15 text-violet-300" : "text-mist-500 hover:bg-white/[0.04]")}
            >
              <Dna className="h-3 w-3" />
              Genetic
            </button>
          </div>

          <button
            onClick={handleRun}
            disabled={starting || symbols.length === 0}
            className="ml-auto flex items-center gap-2 rounded-xl border border-mint-400/30 bg-mint-400/10 px-4 py-2 text-[11px] font-semibold text-mint-300 transition hover:bg-mint-400/20 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {starting ? "Queuing..." : "Run Simulation"}
          </button>
        </div>

        {/* Live running panels */}
        {showSingleLive && activeRunId && (
          <LiveRunPanel
            runId={activeRunId}
            initialCapital={Number(capital) || 10000}
            onDone={handleSimDone}
          />
        )}

        {showGroupLive && activeGroupId && (
          <PopulationLivePanel
            groupId={activeGroupId}
            initialCapital={Number(capital) || 10000}
            onDone={handleSimDone}
          />
        )}

        {/* Group results panel (population/GA) */}
        {activeGroupId && !liveGroupId && (
          <GroupResultsPanel groupId={activeGroupId} initialCapital={Number(capital) || 10000} />
        )}

        {/* Results panel - single run only */}
        {result && metrics && benchmark && !activeGroupId && (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Tile
                label="Final Portfolio"
                value={`$${(Number(capital) + metrics.total_return_usd).toLocaleString(undefined, { maximumFractionDigits: 0 })}`}
                sub={`${totalRet! >= 0 ? "+" : ""}${totalRet!.toFixed(1)}% vs SPY ${bmRet! >= 0 ? "+" : ""}${bmRet!.toFixed(1)}%`}
                positive={totalRet! >= bmRet!}
              />
              <Tile label="Sharpe Ratio" value={metrics.sharpe.toFixed(2)} sub={`vs SPY ${benchmark.sharpe.toFixed(2)}`} positive={metrics.sharpe >= benchmark.sharpe} />
              <Tile label="Max Drawdown" value={fmtPct(metrics.max_drawdown * -100)} sub={`vs SPY ${fmtPct(benchmark.max_drawdown * -100)}`} positive={metrics.max_drawdown >= benchmark.max_drawdown} />
              <Tile label="Trades" value={String(metrics.n_trades)} sub={`${metrics.n_days} trading days`} />
            </div>

            <div className="panel px-4 py-3">
              <div className="mb-3 flex items-center justify-between">
                <p className="text-[11px] font-semibold text-mist-300">Equity Curve</p>
                <span className="text-[9px] text-mist-600">Green = portfolio · dashed = SPY</span>
              </div>
              <StockChart
                curve={result.equity_curve}
                trades={result.trades}
                drawIn={drawIn}
                initialCapital={Number(capital) || 10000}
              />
            </div>

            {result.final_positions.length > 0 && (
              <div className="panel overflow-hidden">
                <div className="border-b border-white/[0.06] px-4 py-2.5">
                  <p className="text-[11px] font-semibold text-mist-300">Current Positions</p>
                </div>
                <table className="w-full text-[11px]">
                  <thead>
                    <tr className="border-b border-white/[0.05] text-left text-[9.5px] uppercase tracking-wider text-mist-500">
                      <th className="px-4 py-2">Symbol</th>
                      <th className="px-4 py-2 text-right">Shares</th>
                      <th className="px-4 py-2 text-right">Price</th>
                      <th className="px-4 py-2 text-right">Market Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.final_positions
                      .filter((p) => p.shares > 0.001)
                      .sort((a, b) => b.market_value_usd - a.market_value_usd)
                      .map((pos) => (
                        <tr key={pos.symbol} className="border-b border-white/[0.03] hover:bg-white/[0.02]">
                          <td className="px-4 py-2 font-semibold text-mist-200">{pos.symbol}</td>
                          <td className="num px-4 py-2 text-right text-mist-400">{pos.shares.toFixed(2)}</td>
                          <td className="num px-4 py-2 text-right text-mist-400">${pos.current_price.toFixed(2)}</td>
                          <td className="num px-4 py-2 text-right text-mist-200">${pos.market_value_usd.toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            )}

            {result.trades.length > 0 && (
              <div className="panel overflow-hidden">
                <button
                  onClick={() => setShowTradeLog((v) => !v)}
                  className="flex w-full items-center justify-between px-4 py-2.5 text-left"
                >
                  <p className="text-[11px] font-semibold text-mist-300">Trade Log ({result.trades.length})</p>
                  {showTradeLog ? <ChevronDown className="h-4 w-4 text-mist-500" /> : <ChevronRight className="h-4 w-4 text-mist-500" />}
                </button>
                {showTradeLog && (
                  <div className="max-h-72 overflow-y-auto">
                    <table className="w-full text-[11px]">
                      <thead className="sticky top-0 bg-ink-900">
                        <tr className="border-b border-white/[0.06] text-left text-[9.5px] uppercase tracking-wider text-mist-500">
                          <th className="px-4 py-2">Date</th>
                          <th className="px-4 py-2">Symbol</th>
                          <th className="px-4 py-2">Action</th>
                          <th className="px-4 py-2 text-right">Shares</th>
                          <th className="px-4 py-2 text-right">Price</th>
                          <th className="px-4 py-2 text-right">Amount</th>
                          <th className="px-4 py-2">Top Driver</th>
                        </tr>
                      </thead>
                      <tbody>
                        {result.trades.map((trade, i) => (
                          <tr key={i} className="border-b border-white/[0.03] hover:bg-white/[0.02]">
                            <td className="px-4 py-1.5 text-mist-500">{trade.date}</td>
                            <td className="px-4 py-1.5 font-semibold text-mist-200">{trade.symbol}</td>
                            <td className={cn("px-4 py-1.5 font-semibold", trade.action === "buy" ? "text-mint-400" : "text-rose-400")}>
                              {trade.action === "buy" ? "▲" : "▼"} {trade.action}
                            </td>
                            <td className="num px-4 py-1.5 text-right text-mist-400">{trade.shares.toFixed(2)}</td>
                            <td className="num px-4 py-1.5 text-right text-mist-400">${trade.price.toFixed(2)}</td>
                            <td className="num px-4 py-1.5 text-right text-mist-200">${trade.dollar_amount.toLocaleString(undefined, { maximumFractionDigits: 0 })}</td>
                            <td className="px-4 py-1.5 text-mist-500 truncate max-w-[140px]">
                              {trade.reason_top3[0] ? (
                                <span title={`${trade.reason_top3.map((r) => `${r.feature}: ${r.impact.toFixed(3)}`).join(", ")}`}>
                                  {trade.reason_top3[0].feature.replace(/_/g, " ")}
                                </span>
                              ) : "-"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {/* Error state */}
        {!polling && !groupPolling && !result && runs.length > 0 && currentRun?.status === "error" && (
          <div className="panel px-4 py-6 text-center">
            <p className="text-sm text-rose-400">Simulation failed</p>
            <p className="mt-1 text-[11px] text-mist-600">{currentRun.error}</p>
          </div>
        )}

        {/* Empty state */}
        {runs.length === 0 && !starting && (
          <div className="panel flex flex-col items-center justify-center py-16 text-center">
            <Activity className="h-10 w-10 text-mist-700 mb-4" />
            <p className="text-sm font-semibold text-mist-300">No simulations yet</p>
            <p className="mt-1 text-[11px] text-mist-600 max-w-xs">
              Configure the parameters above and click Run Simulation. The agent will allocate your budget across your watchlist symbols.
            </p>
            {symbols.length === 0 && (
              <p className="mt-3 text-[11px] text-amber-300">Add symbols to your watchlist first to run a simulation.</p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
