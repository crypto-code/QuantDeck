import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  BookmarkPlus,
  Check,
  ExternalLink,
  RefreshCw,
  RotateCcw,
  Star,
  TriangleAlert,
  Zap,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  keys,
  useAddWatchlist,
  useMarkNewsRead,
  useRemoveWatchlist,
  useSyncStatuses,
  useTickerNews,
  useTickerSummary,
  useUpdateWatchlist,
  useWatchlist,
  useBars,
} from "@/api/queries";
import { api } from "@/api/client";
import { useQuoteStream } from "@/hooks/useStreams";
import { PriceChart } from "@/components/ticker/PriceChart";
import { PredictionPanel } from "@/components/ticker/PredictionPanel";
import { InsightPanel } from "@/components/ticker/InsightPanel";
import { TechnicalsGrid } from "@/components/ticker/TechnicalsGrid";
import { FundamentalsCard } from "@/components/ticker/FundamentalsCard";
import { SignalChart } from "@/components/ticker/SignalChart";
import { PeersPanel } from "@/components/ticker/PeersPanel";
import { OptionsPanel } from "@/components/ticker/OptionsPanel";
import { OwnershipPanel } from "@/components/ticker/OwnershipPanel";
import { FilingsPanel } from "@/components/ticker/FilingsPanel";
import { EarningsPanel } from "@/components/ticker/EarningsPanel";
import { NewsList } from "@/components/NewsList";
import { SyncRing } from "@/components/sync/SyncRing";
import { SyncStageList } from "@/components/sync/SyncStageList";
import { SyncPill } from "@/components/sync/SyncPill";
import { Skeleton } from "@/components/ui/Skeleton";
import { changeColor, fmtCompact, fmtPct, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import { isChromeless, openTickerWindow } from "@/lib/desktop";

type ResearchTab = "peers" | "options" | "earnings" | "ownership" | "filings";

const RESEARCH_TABS: { key: ResearchTab; label: string }[] = [
  { key: "peers", label: "Peers" },
  { key: "options", label: "Options" },
  { key: "earnings", label: "Earnings" },
  { key: "ownership", label: "Ownership" },
  { key: "filings", label: "Filings" },
];

const RANGES = [
  { label: "1D", timeframe: "5m", limit: 78, intraday: true },
  { label: "5D", timeframe: "5m", limit: 390, intraday: true },
  { label: "1M", timeframe: "5m", limit: 1600, intraday: true },
  { label: "3M", timeframe: "1d", limit: 66, intraday: false },
  { label: "1Y", timeframe: "1d", limit: 252, intraday: false },
  { label: "5Y", timeframe: "1d", limit: 1260, intraday: false },
] as const;

export function TickerPage() {
  const { symbol: raw } = useParams();
  const symbol = (raw || "").toUpperCase();
  const [rangeIndex, setRangeIndex] = useState(4);
  const range = RANGES[rangeIndex];
  const [researchTab, setResearchTab] = useState<ResearchTab>("peers");
  const qc = useQueryClient();

  const { data: summary, isLoading: summaryLoading } = useTickerSummary(symbol);
  const { data: watchlist } = useWatchlist();
  const item = useMemo(
    () => watchlist?.items.find((entry) => entry.symbol === symbol),
    [watchlist, symbol],
  );
  const { data: syncData } = useSyncStatuses(symbol ? [symbol] : []);
  const status = syncData?.items?.[0] ?? summary?.sync;
  const { data: barsData, isLoading: barsLoading, isFetching: barsFetching, refetch: refetchBars } =
    useBars(symbol, range.timeframe, range.limit);
  const { data: newsData, isLoading: newsLoading } = useTickerNews(symbol);
  const liveQuotes = useQuoteStream(symbol ? [symbol] : []);
  const addWatchlist = useAddWatchlist();
  const removeWatchlist = useRemoveWatchlist();
  const updateWatchlist = useUpdateWatchlist();
  const markRead = useMarkNewsRead();

  const live = liveQuotes[symbol] ?? summary?.quote;
  const syncing = status?.status === "running" || (status?.status === "pending" && (status?.progress ?? 0) > 0);
  const notSynced = !syncing && status?.status !== "ready" && (status?.progress ?? 0) === 0;
  const failed = status?.status === "failed";

  const triggerSync = () => {
    api.post(`/api/tickers/${symbol}/sync`).catch(() => {});
    qc.invalidateQueries({ queryKey: keys.sync(symbol) });
    toast.message(`Sync queued for ${symbol}`, {
      description: "Bars, news sentiment and forecasts are updating in the background.",
    });
  };

  const refreshAll = () => {
    qc.invalidateQueries({ queryKey: keys.summary(symbol) });
    qc.invalidateQueries({ queryKey: keys.insights(symbol) });
    qc.invalidateQueries({ queryKey: keys.predictions(symbol) });
    refetchBars();
  };

  const lastBar = barsData?.bars?.[barsData.bars.length - 1];
  const change = live?.change_pct ?? null;
  const name = summary?.name || symbol;

  if (!summaryLoading && !summary) {
    return (
      <div className="mx-auto max-w-lg py-24 text-center">
        <TriangleAlert className="mx-auto h-6 w-6 text-amber-400" />
        <h1 className="mt-3 font-display text-xl font-semibold text-mist-100">Ticker unavailable</h1>
        <p className="mt-1 text-xs text-mist-500">
          We couldn't load a summary for {symbol}. Try syncing it again.
        </p>
        <div className="mt-5 flex justify-center gap-2">
          <button onClick={triggerSync} className="btn-primary text-xs">
            <Zap className="h-3.5 w-3.5" /> Sync now
          </button>
          <Link to="/" className="btn-ghost text-xs">
            Back to dashboard
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2 text-[10.5px] text-mist-500">
        <Link to="/" className="flex items-center gap-1 hover:text-mist-300">
          <ArrowLeft className="h-3 w-3" /> Dashboard
        </Link>
        <span>/</span>
        <span className="font-mono text-mist-400">{symbol}</span>
        {status && <SyncPill status={status} className="ml-2" />}
      </div>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3.5">
          <div className="grid h-12 w-12 place-items-center rounded-xl border border-white/[0.07] bg-white/[0.03] font-mono text-sm font-semibold text-mint-300">
            {symbol.slice(0, 4)}
          </div>
          <div>
            {summaryLoading ? (
              <div className="space-y-2">
                <Skeleton className="h-6 w-48" />
                <Skeleton className="h-3 w-32" />
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <h1 className="font-display text-[22px] font-semibold tracking-tight text-mist-100">
                    {name}
                  </h1>
                  <span className="font-mono text-xs text-mist-500">{symbol}</span>
                  <span className="chip py-0.5 text-[9.5px]">{summary?.exchange || "US"}</span>
                  {summary?.sector && (
                    <span className="chip py-0.5 text-[9.5px]">{summary.sector}</span>
                  )}
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3">
                  <span className="num text-2xl font-semibold tracking-tight text-mist-100">
                    {live?.price ? `$${fmtPrice(live.price)}` : "-"}
                  </span>
                  <span className={cn("num flex items-center gap-1 text-xs font-semibold", changeColor(change))}>
                    {live ? `${(live.change ?? 0) > 0 ? "+" : ""}${fmtPrice(live.change)}` : "-"}
                    <span
                      className={cn(
                        "rounded-md px-1.5 py-0.5",
                        (change ?? 0) >= 0 ? "bg-mint-400/10" : "bg-rose-400/10",
                      )}
                    >
                      {fmtPct(change)}
                    </span>
                  </span>
                  <span className="text-[10.5px] text-mist-500">
                    {live?.source ? `via ${live.source}` : "live feed"} · {timeAgo(live?.as_of)}
                  </span>
                </div>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              if (item) {
                updateWatchlist.mutate({ symbol, body: { is_favorite: !item.is_favorite } });
              } else {
                addWatchlist.mutate({ symbol, is_favorite: true });
              }
            }}
            className={cn("btn-icon", item?.is_favorite && "border-amber-400/30 text-amber-400")}
            title="Favorite"
          >
            <Star className={cn("h-4 w-4", item?.is_favorite && "fill-amber-400")} />
          </button>
          {!isChromeless() && (
            <button
              onClick={() => openTickerWindow(symbol)}
              className="btn-icon"
              title="Open in new window"
              aria-label="Open in new window"
            >
              <ExternalLink className="h-4 w-4" />
            </button>
          )}
          <button onClick={refreshAll} className="btn-ghost h-9 px-3 py-0 text-xs">
            <RefreshCw className={cn("h-3.5 w-3.5", (barsFetching) && "animate-spin")} /> Refresh
          </button>
          {item ? (
            <button
              onClick={() =>
                removeWatchlist.mutate(symbol, {
                  onSuccess: () => toast.success(`${symbol} removed from watchlist`),
                })
              }
              className="btn-ghost h-9 px-3 py-0 text-xs text-mist-300"
            >
              <Check className="h-3.5 w-3.5 text-mint-400" /> Tracked
            </button>
          ) : (
            <button
              onClick={() => {
                addWatchlist.mutate(
                  { symbol },
                  { onSuccess: () => toast.success(`${symbol} added - syncing in background`) },
                );
                triggerSync();
              }}
              className="btn-primary h-9 px-3 py-0 text-xs"
            >
              <BookmarkPlus className="h-3.5 w-3.5" /> Add to watchlist
            </button>
          )}
        </div>
      </div>

      <AnimatePresence>
        {(syncing || failed || notSynced) && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            className={cn(
              "panel overflow-hidden",
              failed ? "border-rose-400/20" : "border-mint-400/15",
            )}
          >
            <div className="grid gap-4 p-4 sm:grid-cols-[132px_1fr]">
              <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-white/[0.05] bg-white/[0.02] py-4">
                <SyncRing
                  progress={failed ? 100 : (status?.progress ?? 0)}
                  size={84}
                  stroke={6}
                  tone={failed ? "rose" : "mint"}
                />
                <span className="text-[10px] font-medium text-mist-400">
                  {failed ? "Sync failed" : notSynced ? "Not synced" : "Preparing"}
                </span>
              </div>
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-display text-[13px] font-semibold text-mist-100">
                      {failed
                        ? "Data pipeline hit an error"
                        : notSynced
                          ? "This ticker hasn't been synced yet"
                          : "Building your research pack"}
                    </h3>
                    <p className="mt-0.5 text-[10.5px] text-mist-500">
                      {failed
                        ? status?.message || "A source timed out. Retry to resume from the last stage."
                        : notSynced
                          ? "Pull 30 days of bars, scored news and ensemble forecasts."
                          : status?.message || "30 days of context, sentiment and model output."}
                    </p>
                  </div>
                  {(failed || notSynced) && (
                    <button onClick={triggerSync} className="btn-ghost h-8 px-3 py-0 text-[11px]">
                      {failed ? <RotateCcw className="h-3 w-3" /> : <Zap className="h-3 w-3" />}
                      {failed ? "Retry sync" : "Sync now"}
                    </button>
                  )}
                </div>
                {!notSynced && (
                  <div className="mt-3 grid gap-x-5 gap-y-1 sm:grid-cols-2">
                    <SyncStageList stage={status?.stage} progress={status?.progress ?? 0} compact />
                  </div>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_364px]">
        <div className="space-y-5">
          <div className="panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.06] px-4 py-2.5">
              <div className="flex items-center gap-2">
                <span className="font-display text-[12px] font-semibold text-mist-200">Price action</span>
                <span className="chip px-1.5 py-0 text-[9px] uppercase">{range.timeframe}</span>
              </div>
              <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
                {RANGES.map((option, index) => (
                  <button
                    key={option.label}
                    onClick={() => setRangeIndex(index)}
                    className={cn(
                      "rounded-md px-2 py-1 text-[10px] font-semibold transition",
                      index === rangeIndex
                        ? "bg-white/[0.08] text-mist-100"
                        : "text-mist-500 hover:text-mist-300",
                    )}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="px-2 pt-2">
              <PriceChart
                bars={barsData?.bars ?? []}
                intraday={range.intraday}
                loading={barsLoading || (barsFetching && !barsData)}
                height={380}
                livePrice={live?.price}
              />
            </div>
            <div className="flex flex-wrap items-center gap-4 border-t border-white/[0.06] px-4 py-2.5 text-[10px] text-mist-500">
              <span>
                O <span className="num text-mist-300">{lastBar ? fmtPrice(lastBar.open) : "-"}</span>
              </span>
              <span>
                H <span className="num text-mist-300">{lastBar ? fmtPrice(lastBar.high) : "-"}</span>
              </span>
              <span>
                L <span className="num text-mist-300">{lastBar ? fmtPrice(lastBar.low) : "-"}</span>
              </span>
              <span>
                C <span className="num text-mist-300">{lastBar ? fmtPrice(lastBar.close) : "-"}</span>
              </span>
              <span>
                Vol <span className="num text-mist-300">{lastBar ? fmtCompact(lastBar.volume) : "-"}</span>
              </span>
              <span className="ml-auto flex items-center gap-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-mint-400" />
                {barsData?.count ?? 0} bars cached
              </span>
            </div>
          </div>

          <section>
            <div className="mb-2.5 flex items-center justify-between">
              <h2 className="font-display text-[13px] font-semibold text-mist-100">Technicals</h2>
              {summary?.prediction && (
                <span className="text-[10px] text-mist-500">Daily timeframe · computed locally</span>
              )}
            </div>
            <TechnicalsGrid symbol={symbol} enabled={status?.status === "ready"} />
          </section>

          <div className="grid gap-4 md:grid-cols-2">
            <FundamentalsCard symbol={symbol} price={live?.price} />
            <div className="panel p-4">
              <div className="flex items-center justify-between">
                <h3 className="flex items-center gap-1.5 font-display text-[13px] font-semibold text-mist-100">
                Headlines
                <InfoTip term="sentiment" size={12} />
              </h3>
                <Link to="/news" className="text-[10px] font-semibold text-mist-500 hover:text-mint-300">
                  All news
                </Link>
              </div>
              <div className="mt-3 max-h-[520px] overflow-y-auto pr-1">
                <NewsList
                  items={(newsData?.items ?? []).slice(0, 10)}
                  loading={newsLoading}
                  compact
                  onRead={(id) => markRead.mutate(id)}
                />
              </div>
            </div>
          </div>

          <SignalChart symbol={symbol} days={90} />

          {/* Research tabs */}
          <section>
            <div className="mb-3 flex items-center gap-0.5 rounded-lg border border-white/[0.07] p-0.5 w-fit">
              {RESEARCH_TABS.map(({ key, label }) => (
                <button
                  key={key}
                  onClick={() => setResearchTab(key)}
                  className={cn(
                    "rounded-md px-3 py-1.5 text-[11px] font-semibold transition",
                    researchTab === key
                      ? "bg-white/[0.08] text-mist-100"
                      : "text-mist-500 hover:text-mist-300",
                  )}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="panel p-4">
              {researchTab === "peers" && <PeersPanel symbol={symbol} />}
              {researchTab === "options" && <OptionsPanel symbol={symbol} />}
              {researchTab === "earnings" && <EarningsPanel symbol={symbol} />}
              {researchTab === "ownership" && <OwnershipPanel symbol={symbol} />}
              {researchTab === "filings" && <FilingsPanel symbol={symbol} />}
            </div>
          </section>
        </div>

        <aside className="space-y-4">
          <PredictionPanel symbol={symbol} enabled={!syncing} />
          <InsightPanel symbol={symbol} enabled={!syncing} />
        </aside>
      </div>
    </div>
  );
}
