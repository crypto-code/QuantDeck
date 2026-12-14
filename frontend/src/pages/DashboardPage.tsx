import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  ArrowDownRight,
  ArrowRight,
  ArrowUpRight,
  BellRing,
  Flame,
  Newspaper,
  Plus,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import {
  useAlerts,
  useMarketOverview,
  useMovers,
  useNewsFeed,
  useRefreshNews,
  useSyncStatuses,
  useWatchlist,
} from "@/api/queries";
import { useQuoteStream } from "@/hooks/useStreams";
import { QuoteCard } from "@/components/QuoteCard";
import { Sparkline } from "@/components/Sparkline";
import { SentimentChip } from "@/components/SentimentChip";
import { SectionHeader, EmptyState } from "@/components/ui/Section";
import { CardSkeleton } from "@/components/ui/Skeleton";
import { SyncPill } from "@/components/sync/SyncPill";
import { useAuth } from "@/store/auth";
import { useUi } from "@/store/ui";
import { changeColor, fmtCompact, fmtPct, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import type { AlertItem, MarketOverview, NewsItem, Quote, SyncStatus } from "@/lib/types";

function greet(): string {
  const hour = new Date().getHours();
  if (hour < 5) return "Late session";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

function IndexCard({
  index,
  quote,
}: {
  index: MarketOverview["indices"][number];
  quote?: Quote;
}) {
  const live = quote ?? index.quote;
  const change = live?.change_pct ?? null;
  return (
    <Link
      to={`/ticker/${index.symbol}`}
      className="panel panel-hover group flex min-w-[190px] flex-1 flex-col p-3.5"
    >
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[11px] font-semibold text-mist-200">{index.name}</div>
          <div className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{index.symbol}</div>
        </div>
        <span className={cn("num text-[11px] font-semibold", changeColor(change))}>
          {fmtPct(change)}
        </span>
      </div>
      <div className="mt-2.5 flex items-end justify-between gap-2">
        <span className="num text-lg font-semibold tracking-tight text-mist-100">
          {live?.price ? fmtPrice(live.price) : "-"}
        </span>
        <Sparkline data={index.sparkline} positive={(change ?? 0) >= 0} height={30} className="w-20" />
      </div>
    </Link>
  );
}

function MoversPanel({
  symbols,
  liveQuotes,
}: {
  symbols: string[];
  liveQuotes: Record<string, Quote>;
}) {
  const [tab, setTab] = useState<"gainers" | "losers">("gainers");
  const { data, isLoading } = useMovers(symbols);
  const rows: Quote[] = (tab === "gainers" ? data?.gainers : data?.losers) ?? [];
  const liveRows = rows.map((quote) => liveQuotes[quote.symbol] ?? quote);

  return (
    <div className="panel p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Flame className="h-4 w-4 text-amber-400" />
          <h3 className="font-display text-[13px] font-semibold text-mist-100">Movers</h3>
        </div>
        <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
          {(["gainers", "losers"] as const).map((option) => (
            <button
              key={option}
              onClick={() => setTab(option)}
              className={cn(
                "rounded-md px-2 py-1 text-[10px] font-semibold capitalize transition",
                tab === option ? "bg-white/[0.07] text-mist-100" : "text-mist-500 hover:text-mist-300",
              )}
            >
              {option}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-3 space-y-0.5">
        {isLoading &&
          Array.from({ length: 5 }).map((_, index) => (
            <div key={index} className="flex items-center justify-between py-1.5">
              <div className="h-3 w-14 animate-pulse rounded bg-white/[0.05]" />
              <div className="h-3 w-10 animate-pulse rounded bg-white/[0.05]" />
            </div>
          ))}
        {liveRows.map((quote) => (
          <Link
            key={quote.symbol}
            to={`/ticker/${quote.symbol}`}
            className="flex items-center justify-between rounded-lg px-1.5 py-1.5 transition hover:bg-white/[0.03]"
          >
            <div className="flex items-center gap-2">
              <span className="font-mono text-[11px] font-semibold text-mist-200">{quote.symbol}</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="num text-[11px] text-mist-400">${fmtPrice(quote.price)}</span>
              <span
                className={cn(
                  "num flex items-center gap-0.5 text-[10.5px] font-semibold",
                  changeColor(quote.change_pct),
                )}
              >
                {(quote.change_pct ?? 0) >= 0 ? (
                  <ArrowUpRight className="h-3 w-3" />
                ) : (
                  <ArrowDownRight className="h-3 w-3" />
                )}
                {fmtPct(quote.change_pct)}
              </span>
            </div>
          </Link>
        ))}
        {!isLoading && rows.length === 0 && (
          <p className="py-6 text-center text-[11px] text-mist-500">No mover data yet.</p>
        )}
      </div>
    </div>
  );
}

function NewsPulse({ items, loading }: { items: NewsItem[]; loading: boolean }) {
  return (
    <div className="panel p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Newspaper className="h-4 w-4 text-sky-400" />
          <h3 className="flex items-center gap-1.5 font-display text-[13px] font-semibold text-mist-100">
            News pulse
            <InfoTip term="sentiment" size={12} />
          </h3>
        </div>
        <Link to="/news" className="text-[10px] font-semibold text-mist-500 hover:text-mint-300">
          View all
        </Link>
      </div>
      <div className="mt-3 space-y-2.5">
        {loading &&
          Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="space-y-1.5">
              <div className="h-3 w-full animate-pulse rounded bg-white/[0.05]" />
              <div className="h-2.5 w-1/2 animate-pulse rounded bg-white/[0.04]" />
            </div>
          ))}
        {items.slice(0, 4).map((item) => (
          <a
            key={item.id}
            href={item.url || undefined}
            target="_blank"
            rel="noreferrer"
            className="group block rounded-lg px-1 py-1 transition hover:bg-white/[0.03]"
          >
            <p className="line-clamp-2 text-[11.5px] font-medium leading-snug text-mist-200 group-hover:text-mist-100">
              {item.headline}
            </p>
            <div className="mt-1 flex items-center gap-1.5">
              <SentimentChip label={item.sentiment_label} score={item.sentiment} />
              <span className="truncate text-[9.5px] text-mist-500">{item.source}</span>
              <span className="ml-auto text-[9.5px] text-mist-500">{timeAgo(item.published_at)}</span>
            </div>
          </a>
        ))}
        {!loading && items.length === 0 && (
          <p className="py-6 text-center text-[11px] text-mist-500">No scored headlines yet.</p>
        )}
      </div>
    </div>
  );
}

function AlertsMini({ items, loading }: { items: AlertItem[]; loading: boolean }) {
  return (
    <div className="panel p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <BellRing className="h-4 w-4 text-rose-400" />
          <h3 className="font-display text-[13px] font-semibold text-mist-100">Alert stream</h3>
        </div>
        <Link to="/alerts" className="text-[10px] font-semibold text-mist-500 hover:text-mint-300">
          Manage
        </Link>
      </div>
      <div className="mt-3 space-y-2">
        {loading &&
          Array.from({ length: 3 }).map((_, index) => (
            <div key={index} className="h-9 animate-pulse rounded-lg bg-white/[0.04]" />
          ))}
        {items.slice(0, 4).map((alert) => (
          <div key={alert.id} className="flex items-start gap-2.5 rounded-lg px-1 py-1">
            <span
              className={cn(
                "mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full",
                alert.severity === "high"
                  ? "bg-rose-400"
                  : alert.severity === "medium"
                    ? "bg-amber-400"
                    : "bg-sky-400",
              )}
            />
            <div className="min-w-0">
              <p className="line-clamp-2 text-[11px] leading-snug text-mist-300">{alert.message}</p>
              <div className="mt-0.5 flex items-center gap-1.5 text-[9.5px] text-mist-500">
                <span className="font-mono text-mist-400">{alert.symbol}</span>
                <span>·</span>
                <span>{timeAgo(alert.created_at)}</span>
              </div>
            </div>
          </div>
        ))}
        {!loading && items.length === 0 && (
          <p className="py-6 text-center text-[11px] text-mist-500">No alerts triggered yet.</p>
        )}
      </div>
    </div>
  );
}

export function DashboardPage() {
  const user = useAuth((s) => s.user);
  const openAdd = useUi((s) => s.openAdd);
  const { data: watchlist, isLoading: watchLoading } = useWatchlist();
  const items = watchlist?.items ?? [];
  const symbols = useMemo(() => items.map((item) => item.symbol), [items]);
  const { data: overview, isLoading: overviewLoading } = useMarketOverview();
  const { data: syncData } = useSyncStatuses(symbols);
  const indexSymbols = useMemo(
    () => (overview?.indices ?? []).map((index) => index.symbol),
    [overview],
  );
  const streamSymbols = useMemo(
    () => Array.from(new Set([...symbols, "SPY", "QQQ", "DIA", "IWM", ...indexSymbols])),
    [symbols, indexSymbols],
  );
  const liveQuotes = useQuoteStream(streamSymbols);
  const { data: news, isLoading: newsLoading } = useNewsFeed({ limit: 6 });
  const { data: alerts, isLoading: alertsLoading } = useAlerts(8);
  const refreshNews = useRefreshNews();

  const statusMap = useMemo(() => {
    const map: Record<string, SyncStatus> = {};
    for (const status of syncData?.items ?? []) map[status.symbol] = status;
    return map;
  }, [syncData]);

  const syncing = (syncData?.items ?? []).filter(
    (status) => status.status === "running" || status.status === "pending",
  );
  const first = (user?.display_name || "").split(" ")[0];
  const breadth = overview?.breadth;
  const advanceRatio = breadth && breadth.universe ? breadth.advances / breadth.universe : 0.5;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <span>{new Date().toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" })}</span>
            <span className="h-1 w-1 rounded-full bg-mist-600" />
            <span>Research desk</span>
          </div>
          <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            {greet()}
            {first ? `, ${first}` : ""}.
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            {syncing.length > 0
              ? `Syncing ${syncing.length} ticker${syncing.length > 1 ? "s" : ""} in the background - the rest of your desk is live.`
              : "Quotes, sentiment and forecasts across your watchlist."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => refreshNews.mutate()}
            disabled={refreshNews.isPending}
            className="btn-ghost h-9 px-3 py-0 text-xs"
          >
            <RefreshCw className={cn("h-3.5 w-3.5", refreshNews.isPending && "animate-spin")} />
            {refreshNews.isPending ? "Scanning..." : "Scan news"}
          </button>
          <button onClick={() => openAdd()} className="btn-primary h-9 px-3.5 py-0 text-xs">
            <Plus className="h-4 w-4" /> Add ticker
          </button>
        </div>
      </div>

      {syncing.length > 0 && (
        <motion.div
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: "auto" }}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-mint-400/15 bg-mint-400/[0.05] px-3.5 py-2.5"
        >
          <Sparkles className="h-3.5 w-3.5 text-mint-400" />
          <span className="text-[11px] font-medium text-mint-200">Warming up models</span>
          {syncing.slice(0, 4).map((status) => (
            <SyncPill key={status.symbol} status={status} />
          ))}
        </motion.div>
      )}

      <div className="flex gap-3 overflow-x-auto pb-1 no-scrollbar">
        {overviewLoading
          ? Array.from({ length: 4 }).map((_, index) => <CardSkeleton key={index} />)
          : (overview?.indices ?? []).map((index) => (
              <IndexCard key={index.symbol} index={index} quote={liveQuotes[index.symbol]} />
            ))}
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
        <section>
          <SectionHeader
            title="Watchlist"
            subtitle={`${items.length} ticker${items.length === 1 ? "" : "s"} · live IEX stream`}
            action={
              <div className="flex items-center gap-3">
                {breadth && (
                  <div className="hidden items-center gap-2 sm:flex">
                    <span className="flex items-center gap-1 text-[10px] text-mist-500">
                      Breadth{" "}
                      <InfoTip
                        term="breadth"
                        size={10}
                        current={`${breadth.advances} advancing / ${breadth.declines} declining of ${breadth.universe ?? breadth.advances + breadth.declines} tracked names.`}
                      />{" "}
                      <span className="text-mint-400">{breadth.advances}</span>/
                      <span className="text-rose-400">{breadth.declines}</span>
                    </span>
                    <div className="flex h-1.5 w-24 overflow-hidden rounded-full bg-ink-700">
                      <div
                        className="bg-mint-400"
                        style={{ width: `${Math.round(advanceRatio * 100)}%` }}
                      />
                      <div className="flex-1 bg-rose-400/70" />
                    </div>
                  </div>
                )}
                <button
                  onClick={() => openAdd()}
                  className="flex items-center gap-1 text-[11px] font-semibold text-mint-300 hover:text-mint-400"
                >
                  Add <Plus className="h-3 w-3" />
                </button>
              </div>
            }
          />

          {watchLoading ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {Array.from({ length: 6 }).map((_, index) => (
                <CardSkeleton key={index} />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="Your watchlist is empty"
              description="Add a ticker to pull 30 days of bars, scored news and ensemble forecasts."
              action={
                <button onClick={() => openAdd()} className="btn-primary text-xs">
                  <Plus className="h-3.5 w-3.5" /> Add your first ticker
                </button>
              }
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {items.map((item, index) => (
                <QuoteCard
                  key={item.symbol}
                  item={item}
                  quote={liveQuotes[item.symbol]}
                  status={statusMap[item.symbol]}
                  index={index}
                />
              ))}
            </div>
          )}

          <Link
            to="/markets"
            className="mt-4 flex items-center justify-between rounded-xl border border-white/[0.06] bg-white/[0.015] px-4 py-3 text-xs text-mist-400 transition hover:border-white/[0.12] hover:text-mist-200"
          >
            <span>Explore the broader market universe</span>
            <span className="flex items-center gap-1 font-semibold text-mint-300">
              Markets <ArrowRight className="h-3.5 w-3.5" />
            </span>
          </Link>
        </section>

        <aside className="space-y-4">
          <MoversPanel symbols={symbols} liveQuotes={liveQuotes} />
          <NewsPulse items={news?.items ?? []} loading={newsLoading} />
          <AlertsMini items={alerts?.items ?? []} loading={alertsLoading} />
          <div className="panel flex items-center justify-between p-4">
            <div>
              <p className="text-[10px] uppercase tracking-[0.16em] text-mist-500">Coverage</p>
              <p className="num mt-1 text-lg font-semibold text-mist-100">{fmtCompact(items.length)}</p>
            </div>
            <Link
              to="/models"
              className="chip border-mint-400/20 text-mint-300 hover:bg-mint-400/10"
            >
              Model registry <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
        </aside>
      </div>
    </div>
  );
}
