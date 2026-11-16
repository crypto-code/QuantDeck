import { useMemo, useState } from "react";
import { InfoTip } from "@/components/ui/InfoTip";
import { useSectors } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtPct, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import { DIVERGING, divergingColor, inkOn } from "@/lib/viz";
import type { SectorPerf } from "@/lib/types";
import { tickerSectorFor } from "./screenerUtils";

const DEFAULT_WINDOWS = ["1d", "1w", "1m", "3m", "6m", "1y", "ytd"];
const BENCHMARK = "SPY";

function windowLabel(w: string): string {
  return w.toUpperCase();
}

function cellValue(row: SectorPerf, w: string): number | null {
  const v = (row as unknown as Record<string, unknown>)[w];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

interface Hover {
  symbol: string;
  window: string;
}

/**
 * Sector ETF returns heatmap. Rows = sectors (+ S&P 500 benchmark), columns = windows.
 * Colour is scaled per column (max |v| in that window) so short and long windows are each readable.
 * Clicking a sector row asks the screener to filter by that sector.
 */
export function SectorHeatmap({
  activeSectors,
  onSelectSector,
}: {
  activeSectors: string[];
  onSelectSector: (tickerSector: string | null) => void;
}) {
  const { data, isLoading, isFetching } = useSectors();
  const [hover, setHover] = useState<Hover | null>(null);

  const windows = data?.windows?.length ? data.windows : DEFAULT_WINDOWS;

  const rows = useMemo(() => {
    const all = data?.sectors ?? [];
    const sectors = all.filter((r) => r.symbol !== BENCHMARK).sort((a, b) => (cellValue(b, "1m") ?? -Infinity) - (cellValue(a, "1m") ?? -Infinity));
    const bench = all.filter((r) => r.symbol === BENCHMARK);
    return { sectors, bench };
  }, [data]);

  const limits = useMemo(() => {
    const out: Record<string, number> = {};
    for (const w of windows) {
      const vals = (data?.sectors ?? []).map((r) => Math.abs(cellValue(r, w) ?? 0));
      out[w] = Math.max(0.01, ...vals);
    }
    return out;
  }, [data, windows]);

  const active = new Set(activeSectors.map((s) => s.toLowerCase()));
  const hovered = hover ? (data?.sectors ?? []).find((r) => r.symbol === hover.symbol) : undefined;
  const hoveredValue = hovered && hover ? cellValue(hovered, hover.window) : null;

  const renderRow = (row: SectorPerf, isBench: boolean) => {
    const tickerSector = tickerSectorFor(row.name);
    const isActive = !isBench && active.has(tickerSector.toLowerCase());
    return (
      <tr
        key={row.symbol}
        onClick={() => onSelectSector(isBench ? null : tickerSector)}
        className={cn("group cursor-pointer", isBench && "border-t border-white/[0.06]")}
        title={isBench ? "Clear sector filter" : `Screen ${tickerSector} stocks`}
      >
        <th scope="row" className="py-[1px] pr-3 text-left font-normal">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onSelectSector(isBench ? null : tickerSector);
            }}
            className={cn(
              "flex w-full min-w-0 items-center gap-2 rounded-md px-1.5 py-1 text-left transition group-hover:bg-white/[0.04]",
              isActive && "bg-mint-400/10",
            )}
          >
            <span className={cn("truncate text-[11px]", isActive ? "font-semibold text-mint-300" : "text-mist-200")}>{row.name}</span>
            <span className="font-mono text-[9px] text-mist-600">{row.symbol}</span>
          </button>
        </th>
        {windows.map((w) => {
          const v = cellValue(row, w);
          const limit = limits[w] ?? 1;
          const isHover = hover?.symbol === row.symbol && hover.window === w;
          return (
            <td key={w} className="p-[1px]">
              <div
                tabIndex={0}
                onPointerEnter={() => setHover({ symbol: row.symbol, window: w })}
                onPointerLeave={() => setHover(null)}
                onFocus={() => setHover({ symbol: row.symbol, window: w })}
                onBlur={() => setHover(null)}
                aria-label={`${row.name} ${windowLabel(w)}: ${v == null ? "no data" : fmtPct(v)}`}
                className={cn(
                  "num grid h-7 min-w-[52px] place-items-center rounded-[4px] text-[10.5px] outline-none transition",
                  isHover && "ring-1 ring-white/60",
                )}
                style={{ background: divergingColor(v, limit), color: inkOn(v, limit) }}
              >
                {v == null ? "—" : fmtPct(v, 1)}
              </div>
            </td>
          );
        })}
      </tr>
    );
  };

  return (
    <section className="panel p-4">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-1.5 font-display text-[15px] font-semibold tracking-tight text-mist-100">
            Sector performance
            <InfoTip
              term="sector_heatmap"
              current={
                rows.sectors.length > 0
                  ? (() => {
                      const best1d = [...rows.sectors].sort(
                        (a, b) => (cellValue(b, "1d") ?? -Infinity) - (cellValue(a, "1d") ?? -Infinity),
                      )[0];
                      const worst1d = [...rows.sectors].sort(
                        (a, b) => (cellValue(a, "1d") ?? Infinity) - (cellValue(b, "1d") ?? Infinity),
                      )[0];
                      const bv = cellValue(best1d, "1d");
                      const wv = cellValue(worst1d, "1d");
                      if (!best1d || !worst1d || bv == null || wv == null) return undefined;
                      return `Today: ${best1d.name} leading (+${(bv * 100).toFixed(2)}%); ${worst1d.name} lagging (${(wv * 100).toFixed(2)}%). Color scaled per column.`;
                    })()
                  : undefined
              }
            />
          </h2>
          <p className="mt-0.5 text-[11px] text-mist-500">
            SPDR sector ETF returns · click a sector to screen its stocks
            {data?.as_of ? ` · updated ${timeAgo(data.as_of)}` : ""}
          </p>
        </div>
        {/* Diverging scale key */}
        <div className="flex items-center gap-2 text-[10px] text-mist-500">
          <span>Loss</span>
          <span
            className="h-2 w-24 rounded-full"
            style={{ background: `linear-gradient(90deg, ${DIVERGING.neg}, ${DIVERGING.mid}, ${DIVERGING.pos})` }}
          />
          <span>Gain</span>
          <span className="text-mist-600">· scaled per column</span>
        </div>
      </div>

      {/* Readout: hover/focus details, always the same height so nothing jumps */}
      <div className="mb-2 h-4 text-[11px] text-mist-400">
        {hovered && hover ? (
          <span>
            <span className="num font-semibold text-mist-100">{hoveredValue == null ? "—" : fmtPct(hoveredValue)}</span>
            <span className="text-mist-500">
              {" "}
              · {hovered.name} ({hovered.symbol}) · {windowLabel(hover.window)} return
              {hovered.price != null ? ` · last $${fmtPrice(hovered.price)}` : ""}
            </span>
          </span>
        ) : null}
      </div>

      {data?.error && <div className="mb-2 rounded-lg border border-rose-400/20 bg-rose-400/[0.06] px-3 py-2 text-[11px] text-rose-400">{data.error}</div>}

      {isLoading ? (
        <Skeleton className="h-64 w-full" />
      ) : rows.sectors.length === 0 && rows.bench.length === 0 ? (
        !data?.error && <div className="py-8 text-center text-xs text-mist-500">No sector data.</div>
      ) : (
        <div className={cn("overflow-x-auto transition-opacity", isFetching && "opacity-70")}>
          <table className="w-full border-separate border-spacing-0">
            <thead>
              <tr>
                <th className="w-[1%] pb-1.5 pr-3 text-left text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">Sector</th>
                {windows.map((w) => (
                  <th key={w} className="pb-1.5 text-center text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">
                    {windowLabel(w)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.sectors.map((r) => renderRow(r, false))}
              {rows.bench.map((r) => renderRow(r, true))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
