import { usePeers } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtCompact, fmtPct } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function Th({ children, info, left }: { children: string; info?: InfoTipProps; left?: boolean }) {
  return (
    <th className={cn("px-2 py-2 font-medium", !left && "text-right")}>
      <span className="inline-flex items-center gap-1">
        {children}
        {info && <InfoTip size={10} {...info} />}
      </span>
    </th>
  );
}

function fmt1(v: number | null | undefined) {
  if (v === null || v === undefined) return "—";
  return v.toFixed(1);
}

function RankBadge({ pct }: { pct: number }) {
  const tone =
    pct >= 75
      ? "border-mint-400/30 bg-mint-400/10 text-mint-300"
      : pct <= 25
        ? "border-rose-400/30 bg-rose-400/10 text-rose-400"
        : "border-white/[0.08] text-mist-400";
  return (
    <span className={cn("ml-1 inline-flex items-center rounded px-1 py-0 text-[8.5px] font-semibold border", tone)}>
      p{Math.round(pct)}
    </span>
  );
}

const TOP_RANK_COLS = ["pe_ttm", "revenue_growth", "profit_margin"] as const;
const COL_LABELS: Record<string, string> = {
  pe_ttm: "P/E",
  revenue_growth: "Rev Growth",
  profit_margin: "Margin",
};

export function PeersPanel({ symbol }: { symbol: string }) {
  const { data, isLoading } = usePeers(symbol);

  if (isLoading) {
    return (
      <div className="space-y-2 p-1">
        {[...Array(5)].map((_, i) => (
          <Skeleton key={i} className="h-9 w-full" />
        ))}
      </div>
    );
  }

  if (!data) {
    return (
      <p className="px-4 py-8 text-center text-xs text-mist-500">
        No peer data available.
      </p>
    );
  }

  const { peers, ranks } = data;
  const subject = peers.find((p) => p.is_subject ?? p.symbol === symbol);
  const others = peers.filter((p) => p !== subject);
  const peerMedian = (pick: (p: (typeof peers)[number]) => number | null | undefined, positiveOnly = false) =>
    median(
      others
        .map(pick)
        .filter((v): v is number => v != null && Number.isFinite(v) && (!positiveOnly || v > 0)),
    );
  const vsMedian = (
    label: string,
    pick: (p: (typeof peers)[number]) => number | null | undefined,
    format: (v: number) => string,
    positiveOnly = false,
  ): string | undefined => {
    const own = subject ? pick(subject) : null;
    const med = peerMedian(pick, positiveOnly);
    if (own == null || med == null || !Number.isFinite(own)) return undefined;
    return `${symbol} ${label} ${format(own)} vs peer median ${format(med)}.`;
  };
  const x1 = (v: number) => `${v.toFixed(1)}×`;
  const pct1 = (v: number) => `${(v * 100).toFixed(1)}%`;
  const rankRead = [
    ranks["pe_ttm"] != null ? `P/E is higher than ${Math.round(ranks["pe_ttm"] as number)}% of peers.` : null,
    ranks["revenue_growth"] != null
      ? `Revenue growth is higher than ${Math.round(ranks["revenue_growth"] as number)}% of peers.`
      : null,
    ranks["profit_margin"] != null
      ? `Margin is higher than ${Math.round(ranks["profit_margin"] as number)}% of peers.`
      : null,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className="overflow-x-auto">
      <div className="mb-3 flex flex-wrap items-center gap-2 px-1">
        <span className="text-[10px] text-mist-500">
          Sector: <span className="font-semibold text-mist-300">{data.sector || "—"}</span>
        </span>
        <span className="text-mist-600">·</span>
        <span className="text-[10px] text-mist-500">{peers.filter((p) => !p.is_subject).length} peers</span>
        <div className="ml-auto flex items-center gap-1.5 text-[9px] text-mist-500">
          Percentile ranks
          <InfoTip
            term="peer_rank"
            size={10}
            body="Share of sector peers with a lower value on the metric (0–100). For P/E a high percentile means more expensive than peers; for growth and margin a high percentile is better."
            current={rankRead || undefined}
          />
          :
          {TOP_RANK_COLS.map((col) =>
            ranks[col] != null ? (
              <span key={col} className="flex items-center gap-0.5">
                <span className="text-mist-400">{COL_LABELS[col]}</span>
                <RankBadge pct={ranks[col] as number} />
              </span>
            ) : null,
          )}
        </div>
      </div>

      <table className="w-full min-w-[700px] text-left">
        <thead>
          <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
            <th className="px-2 py-2 font-medium">Symbol</th>
            <Th info={{ term: "market_cap" }}>Mkt Cap</Th>
            <Th info={{ term: "pe", current: vsMedian("P/E", (p) => p.pe_ttm, x1, true) }}>P/E</Th>
            <Th info={{ term: "pb", current: vsMedian("P/B", (p) => p.pb, x1, true) }}>P/B</Th>
            <Th info={{ term: "ps", current: vsMedian("P/S", (p) => p.ps, x1, true) }}>P/S</Th>
            <Th info={{ term: "growth", current: vsMedian("revenue growth", (p) => p.revenue_growth, pct1) }}>Rev Growth</Th>
            <Th info={{ term: "margins", current: vsMedian("net margin", (p) => p.profit_margin, pct1) }}>Margin</Th>
            <Th info={{ term: "roe", current: vsMedian("ROE", (p) => p.roe, pct1) }}>ROE</Th>
            <Th info={{ term: "beta", current: vsMedian("beta", (p) => p.beta, (v) => v.toFixed(2)) }}>Beta</Th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.04]">
          {peers.map((peer) => {
            const isTarget = peer.is_subject ?? peer.symbol === symbol;
            return (
              <tr
                key={peer.symbol}
                className={cn(
                  "text-[11px] transition",
                  isTarget
                    ? "bg-mint-400/[0.05] font-semibold"
                    : "hover:bg-white/[0.02]",
                )}
              >
                <td className="px-2 py-2.5">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={cn(
                        "font-mono font-semibold",
                        isTarget ? "text-mint-400" : "text-mist-200",
                      )}
                    >
                      {peer.symbol}
                    </span>
                    {isTarget && (
                      <span className="rounded bg-mint-400/15 px-1 text-[8px] font-semibold text-mint-300">
                        you
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 truncate max-w-[120px] text-[9px] text-mist-500 font-normal">
                    {peer.name}
                  </div>
                </td>
                <td className="num px-2 py-2.5 text-right text-mist-300">
                  {peer.market_cap ? `$${fmtCompact(peer.market_cap)}` : "—"}
                </td>
                <td className="num px-2 py-2.5 text-right text-mist-300">
                  {fmt1(peer.pe_ttm)}
                  {isTarget && ranks["pe_ttm"] != null && (
                    <RankBadge pct={ranks["pe_ttm"] as number} />
                  )}
                </td>
                <td className="num px-2 py-2.5 text-right text-mist-300">{fmt1(peer.pb)}</td>
                <td className="num px-2 py-2.5 text-right text-mist-300">{fmt1(peer.ps)}</td>
                <td className="num px-2 py-2.5 text-right">
                  <span
                    className={cn(
                      peer.revenue_growth !== null && peer.revenue_growth !== undefined
                        ? peer.revenue_growth >= 0
                          ? "text-mint-400"
                          : "text-rose-400"
                        : "text-mist-500",
                    )}
                  >
                    {peer.revenue_growth !== null && peer.revenue_growth !== undefined
                      ? fmtPct(peer.revenue_growth * 100, 1)
                      : "—"}
                  </span>
                  {isTarget && ranks["revenue_growth"] != null && (
                    <RankBadge pct={ranks["revenue_growth"] as number} />
                  )}
                </td>
                <td className="num px-2 py-2.5 text-right">
                  <span
                    className={cn(
                      peer.profit_margin !== null && peer.profit_margin !== undefined
                        ? peer.profit_margin >= 0
                          ? "text-mint-400"
                          : "text-rose-400"
                        : "text-mist-500",
                    )}
                  >
                    {peer.profit_margin !== null && peer.profit_margin !== undefined
                      ? fmtPct(peer.profit_margin * 100, 1)
                      : "—"}
                  </span>
                  {isTarget && ranks["profit_margin"] != null && (
                    <RankBadge pct={ranks["profit_margin"] as number} />
                  )}
                </td>
                <td className="num px-2 py-2.5 text-right text-mist-300">
                  {peer.roe !== null && peer.roe !== undefined
                    ? fmtPct(peer.roe * 100, 1)
                    : "—"}
                </td>
                <td className="num px-2 py-2.5 text-right text-mist-300">{fmt1(peer.beta)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
