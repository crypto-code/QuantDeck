import { useMemo, useState } from "react";
import { BookmarkCheck, Filter, Newspaper, RefreshCw, Search } from "lucide-react";
import {
  useMarkAllNewsRead,
  useMarkNewsRead,
  useNewsFeed,
  useRefreshNews,
  useWatchlist,
} from "@/api/queries";
import { NewsList } from "@/components/NewsList";
import { SectionHeader } from "@/components/ui/Section";
import { cn } from "@/lib/utils";
import type { NewsItem } from "@/lib/types";

type Sentiment = "" | "positive" | "negative" | "neutral";

export function NewsPage() {
  const [sentiment, setSentiment] = useState<Sentiment>("");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [symbol, setSymbol] = useState("");
  const [limit, setLimit] = useState(30);
  const { data, isLoading, isFetching } = useNewsFeed({
    symbols: symbol || undefined,
    sentiment: sentiment || undefined,
    unread: unreadOnly,
    limit,
  });
  const { data: watchlist } = useWatchlist();
  const markRead = useMarkNewsRead();
  const markAll = useMarkAllNewsRead();
  const refresh = useRefreshNews();

  const items: NewsItem[] = data?.items ?? [];
  const stats = useMemo(() => {
    const positive = items.filter((item) => item.sentiment_label === "positive").length;
    const negative = items.filter((item) => item.sentiment_label === "negative").length;
    const neutral = items.length - positive - negative;
    const unread = items.filter((item) => !item.read).length;
    return { positive, negative, neutral, unread };
  }, [items]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <Newspaper className="h-3.5 w-3.5" /> Sentiment feed
          </div>
          <h1 className="mt-1.5 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            Headlines
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            FinBERT-scored coverage across your watchlist · novelty and event tagging included
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => markAll.mutate()}
            disabled={markAll.isPending}
            className="btn-ghost h-9 px-3 py-0 text-xs"
          >
            <BookmarkCheck className="h-3.5 w-3.5" /> Mark all read
          </button>
          <button
            onClick={() => refresh.mutate()}
            disabled={refresh.isPending}
            className="btn-primary h-9 px-3.5 py-0 text-xs"
          >
            <RefreshCw className={cn("h-3.5 w-3.5", refresh.isPending && "animate-spin")} />
            {refresh.isPending ? "Scanning..." : "Scan news"}
          </button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
        <section>
          <div className="panel mb-4 space-y-3 p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <Filter className="h-3.5 w-3.5 text-mist-500" />
              <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
                {(["", "positive", "negative", "neutral"] as Sentiment[]).map((option) => (
                  <button
                    key={option || "all"}
                    onClick={() => setSentiment(option)}
                    className={cn(
                      "rounded-md px-2.5 py-1 text-[10px] font-semibold capitalize transition",
                      sentiment === option
                        ? "bg-white/[0.08] text-mist-100"
                        : "text-mist-500 hover:text-mist-300",
                    )}
                  >
                    {option || "all"}
                  </button>
                ))}
              </div>
              <button
                onClick={() => setUnreadOnly((value) => !value)}
                className={cn(
                  "chip transition",
                  unreadOnly
                    ? "border-mint-400/30 bg-mint-400/10 text-mint-300"
                    : "hover:border-white/20",
                )}
              >
                Unread only
              </button>
              {markAll.isSuccess && (
                <span className="text-[10px] text-mint-400">All caught up</span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                onClick={() => setSymbol("")}
                className={cn(
                  "rounded-lg border px-2 py-1 font-mono text-[10px] transition",
                  symbol === ""
                    ? "border-mint-400/30 bg-mint-400/10 text-mint-300"
                    : "border-white/[0.07] text-mist-400 hover:text-mist-200",
                )}
              >
                WATCHLIST
              </button>
              {(watchlist?.items ?? []).slice(0, 12).map((item) => (
                <button
                  key={item.symbol}
                  onClick={() => setSymbol(item.symbol === symbol ? "" : item.symbol)}
                  className={cn(
                    "rounded-lg border px-2 py-1 font-mono text-[10px] transition",
                    symbol === item.symbol
                      ? "border-mint-400/30 bg-mint-400/10 text-mint-300"
                      : "border-white/[0.07] text-mist-400 hover:text-mist-200",
                  )}
                >
                  {item.symbol}
                </button>
              ))}
            </div>
          </div>

          <NewsList
            items={items}
            loading={isLoading && items.length === 0}
            onRead={(id) => markRead.mutate(id)}
          />

          <div className="mt-4 flex items-center justify-center gap-2">
            {data?.has_more && (
              <button
                onClick={() => setLimit((value) => Math.min(100, value + 30))}
                disabled={isFetching}
                className="btn-ghost h-9 px-4 py-0 text-xs"
              >
                {isFetching ? "Loading..." : "Load more"}
              </button>
            )}
            {!data?.has_more && items.length > 0 && (
              <span className="text-[10px] text-mist-500">End of the feed</span>
            )}
          </div>
        </section>

        <aside className="space-y-4">
          <div className="panel p-4">
            <SectionHeader title="Pulse" subtitle="Loaded stories" className="mb-3" />
            <div className="space-y-2.5">
              {[
                { label: "Positive", value: stats.positive, color: "bg-mint-400" },
                { label: "Neutral", value: stats.neutral, color: "bg-mist-500" },
                { label: "Negative", value: stats.negative, color: "bg-rose-400" },
              ].map((row) => {
                const total = items.length || 1;
                return (
                  <div key={row.label}>
                    <div className="flex items-center justify-between text-[10.5px]">
                      <span className="text-mist-400">{row.label}</span>
                      <span className="num text-mist-300">{row.value}</span>
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/[0.04]">
                      <div
                        className={cn("h-full rounded-full", row.color)}
                        style={{ width: `${Math.round((row.value / total) * 100)}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="mt-4 flex items-center justify-between border-t border-white/[0.05] pt-3 text-[10.5px]">
              <span className="text-mist-500">Unread in view</span>
              <span className="num font-semibold text-amber-400">{stats.unread}</span>
            </div>
          </div>

          <div className="panel p-4">
            <div className="flex items-center gap-2">
              <Search className="h-3.5 w-3.5 text-mist-500" />
              <h3 className="font-display text-[12px] font-semibold text-mist-100">How scoring works</h3>
            </div>
            <p className="mt-2 text-[10.5px] leading-relaxed text-mist-500">
              Each headline is embedded and scored with FinBERT, then rolled into a rolling
              sentiment EMA, a news pulse and a novelty score. Alerts fire from the same pipeline.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
