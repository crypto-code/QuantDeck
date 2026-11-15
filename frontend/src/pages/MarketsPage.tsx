import { useDeferredValue, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowDownRight, ArrowUpRight, Plus, Search, Check, SlidersHorizontal } from "lucide-react";
import { toast } from "sonner";
import { useAddWatchlist, useMarketOverview, useUniverse, useWatchlist } from "@/api/queries";
import { Sparkline } from "@/components/Sparkline";
import { SectionHeader } from "@/components/ui/Section";
import { RowsSkeleton } from "@/components/ui/Skeleton";
import { useUi } from "@/store/ui";
import { changeColor, fmtPct, fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { MarketOverview } from "@/lib/types";

type Filter = "all" | "gainers" | "losers";
type Sort = "change" | "price" | "symbol";

export function MarketsPage() {
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query);
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("change");
  const { data, isLoading } = useUniverse(deferredQuery);
  const { data: overview } = useMarketOverview();
  const { data: watchlist } = useWatchlist();
  const addWatchlist = useAddWatchlist();
  const openAdd = useUi((s) => s.openAdd);
  const navigate = useNavigate();

  const tracked = useMemo(
    () => new Set((watchlist?.items ?? []).map((item) => item.symbol)),
    [watchlist],
  );

  const rows = useMemo(() => {
    let items = [...(data?.items ?? [])];
    if (filter === "gainers") items = items.filter((item) => (item.quote?.change_pct ?? 0) > 0);
    if (filter === "losers") items = items.filter((item) => (item.quote?.change_pct ?? 0) < 0);
    items.sort((a, b) => {
      if (sort === "symbol") return a.symbol.localeCompare(b.symbol);
      if (sort === "price") return (b.quote?.price ?? 0) - (a.quote?.price ?? 0);
      return (b.quote?.change_pct ?? 0) - (a.quote?.change_pct ?? 0);
    });
    return items;
  }, [data, filter, sort]);

  const gainers = (data?.items ?? []).filter((item) => (item.quote?.change_pct ?? 0) > 0).length;
  const losers = (data?.items ?? []).filter((item) => (item.quote?.change_pct ?? 0) < 0).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-[26px] font-semibold tracking-tight text-mist-100">Markets</h1>
          <p className="mt-0.5 text-xs text-mist-500">
            {data?.count ?? 0} large-cap names · {gainers} advancing · {losers} declining
          </p>
        </div>
        <button onClick={() => openAdd()} className="btn-primary h-9 px-3.5 py-0 text-xs">
          <Plus className="h-4 w-4" /> Add ticker
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {(overview?.indices ?? []).map((index: MarketOverview["indices"][number]) => (
          <Link
            key={index.symbol}
            to={`/ticker/${index.symbol}`}
            className="panel panel-hover flex items-center justify-between gap-3 p-3.5"
          >
            <div>
              <div className="text-[11px] font-semibold text-mist-200">{index.name}</div>
              <div className="num mt-1 text-base font-semibold text-mist-100">
                {index.quote?.price ? fmtPrice(index.quote.price) : "—"}
              </div>
              <div className={cn("num text-[10px]", changeColor(index.quote?.change_pct))}>
                {fmtPct(index.quote?.change_pct)}
              </div>
            </div>
            <Sparkline
              data={index.sparkline}
              positive={(index.quote?.change_pct ?? 0) >= 0}
              height={44}
              className="w-24"
            />
          </Link>
        ))}
      </div>

      <section>
        <SectionHeader
          title="Universe"
          subtitle="Tap a row to open the research page"
          action={
            <div className="flex items-center gap-2">
              <div className="relative hidden sm:block">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-mist-500" />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Filter symbol…"
                  className="input h-9 w-48 pl-9 text-xs"
                />
              </div>
              <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
                {(["all", "gainers", "losers"] as Filter[]).map((option) => (
                  <button
                    key={option}
                    onClick={() => setFilter(option)}
                    className={cn(
                      "rounded-md px-2.5 py-1 text-[10px] font-semibold capitalize transition",
                      filter === option
                        ? "bg-white/[0.08] text-mist-100"
                        : "text-mist-500 hover:text-mist-300",
                    )}
                  >
                    {option}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1 rounded-lg border border-white/[0.07] px-2 py-1.5">
                <SlidersHorizontal className="h-3 w-3 text-mist-500" />
                <select
                  value={sort}
                  onChange={(event) => setSort(event.target.value as Sort)}
                  className="bg-transparent text-[10px] font-semibold text-mist-300 outline-none"
                >
                  <option value="change" className="bg-ink-900">Change %</option>
                  <option value="price" className="bg-ink-900">Price</option>
                  <option value="symbol" className="bg-ink-900">Symbol</option>
                </select>
              </div>
            </div>
          }
        />

        <div className="panel overflow-hidden">
          <div className="grid grid-cols-[minmax(0,1fr)_80px_92px_44px] items-center gap-3 border-b border-white/[0.06] px-4 py-2 text-[9.5px] uppercase tracking-[0.14em] text-mist-500 sm:grid-cols-[minmax(0,1fr)_100px_120px_100px_44px]">
            <span>Company</span>
            <span className="text-right">Price</span>
            <span className="hidden text-right sm:block">30D</span>
            <span className="text-right">Change</span>
            <span />
          </div>

          {isLoading ? (
            <div className="p-4">
              <RowsSkeleton rows={8} />
            </div>
          ) : (
            <div className="divide-y divide-white/[0.04]">
              {rows.map((item) => {
                const change = item.quote?.change_pct ?? 0;
                const isTracked = tracked.has(item.symbol);
                return (
                  <div
                    key={item.symbol}
                    onClick={() => navigate(`/ticker/${item.symbol}`)}
                    className="grid cursor-pointer grid-cols-[minmax(0,1fr)_80px_92px_44px] items-center gap-3 px-4 py-2.5 transition hover:bg-white/[0.025] sm:grid-cols-[minmax(0,1fr)_100px_120px_100px_44px]"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="hidden h-8 w-8 shrink-0 place-items-center rounded-lg border border-white/[0.06] bg-white/[0.03] font-mono text-[9px] font-semibold text-mint-300 sm:grid">
                        {item.symbol.slice(0, 4)}
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono text-xs font-semibold text-mist-100">{item.symbol}</span>
                          {isTracked && <Check className="h-3 w-3 text-mint-400" />}
                        </div>
                        <div className="truncate text-[10px] text-mist-500">
                          {item.name}
                          {item.sector ? ` · ${item.sector}` : ""}
                        </div>
                      </div>
                    </div>
                    <span className="num text-right text-xs text-mist-200">
                      {item.quote?.price ? `$${fmtPrice(item.quote.price)}` : "—"}
                    </span>
                    <div className="hidden justify-end sm:flex">
                      <Sparkline
                        data={item.sparkline}
                        positive={change >= 0}
                        height={26}
                        className="w-24"
                      />
                    </div>
                    <span
                      className={cn(
                        "num flex items-center justify-end gap-0.5 text-[11px] font-semibold",
                        changeColor(change),
                      )}
                    >
                      {change >= 0 ? (
                        <ArrowUpRight className="h-3 w-3" />
                      ) : (
                        <ArrowDownRight className="h-3 w-3" />
                      )}
                      {fmtPct(change)}
                    </span>
                    <div className="flex justify-end">
                      {isTracked ? (
                        <span className="grid h-7 w-7 place-items-center rounded-lg bg-mint-400/10 text-mint-400">
                          <Check className="h-3.5 w-3.5" />
                        </span>
                      ) : (
                        <button
                          onClick={(event) => {
                            event.stopPropagation();
                            addWatchlist.mutate(
                              { symbol: item.symbol },
                              {
                                onSuccess: () => {
                                  toast.success(`${item.symbol} added`, {
                                    description: "Syncing 30 days of context in the background.",
                                  });
                                },
                                onError: () => toast.error(`Could not add ${item.symbol}`),
                              },
                            );
                          }}
                          className="grid h-7 w-7 place-items-center rounded-lg border border-white/10 text-mist-400 transition hover:border-mint-400/40 hover:text-mint-300"
                          title="Add to watchlist"
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
              {rows.length === 0 && (
                <div className="px-4 py-12 text-center text-xs text-mist-500">
                  No symbols match this filter.
                </div>
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
