import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import { Star } from "lucide-react";
import { Sparkline } from "@/components/Sparkline";
import { SyncCorner, SyncPill } from "@/components/sync/SyncPill";
import { useUpdateWatchlist } from "@/api/queries";
import type { Quote, SyncStatus, WatchlistItem } from "@/lib/types";
import { changeColor, fmtPct, fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";

export function QuoteCard({
  item,
  quote,
  status,
  index = 0,
}: {
  item: WatchlistItem;
  quote?: Quote;
  status?: SyncStatus;
  index?: number;
}) {
  const update = useUpdateWatchlist();
  const live = quote ?? item.quote;
  const change = live?.change_pct ?? null;
  const spark = item.sparkline ?? [];

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: Math.min(index * 0.04, 0.3) }}
    >
      <Link
        to={`/ticker/${item.symbol}`}
        className="panel panel-hover group relative block overflow-hidden p-4"
      >
        <SyncCorner status={status} />
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-white/[0.06] bg-white/[0.03] font-mono text-[10px] font-semibold text-mint-300">
              {item.symbol.slice(0, 4)}
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="text-sm font-semibold tracking-tight text-mist-100">
                  {item.symbol}
                </span>
                {item.is_favorite && <Star className="h-3 w-3 fill-amber-400 text-amber-400" />}
              </div>
              <div className="truncate text-[11px] text-mist-500">{item.name}</div>
            </div>
          </div>
          <button
            onClick={(event) => {
              event.preventDefault();
              event.stopPropagation();
              update.mutate({ symbol: item.symbol, body: { is_favorite: !item.is_favorite } });
            }}
            className={cn(
              "grid h-7 w-7 place-items-center rounded-lg text-mist-500 opacity-0 transition hover:bg-white/[0.06] hover:text-amber-400 group-hover:opacity-100",
              item.is_favorite && "text-amber-400 opacity-100",
            )}
            title={item.is_favorite ? "Remove favorite" : "Favorite"}
          >
            <Star className={cn("h-3.5 w-3.5", item.is_favorite && "fill-amber-400")} />
          </button>
        </div>

        <div className="mt-3.5 flex items-end justify-between gap-2">
          <div>
            <div className="num text-xl font-semibold tracking-tight text-mist-100">
              {live?.price ? `$${fmtPrice(live.price)}` : "-"}
            </div>
            <div className={cn("num mt-0.5 text-[11px] font-medium", changeColor(change))}>
              {live ? `${change && change > 0 ? "+" : ""}${fmtPrice(live.change)}` : "-"}
              <span className="ml-1.5">{fmtPct(change)}</span>
            </div>
          </div>
          {spark.length > 1 ? (
            <Sparkline data={spark} positive={(change ?? 0) >= 0} height={38} className="w-[42%]" />
          ) : (
            <div className="h-[38px] w-[42%] rounded-md bg-white/[0.02]" />
          )}
        </div>

        <div className="mt-3 flex items-center justify-between gap-2 border-t border-white/[0.05] pt-2.5">
          <span className="truncate text-[10px] uppercase tracking-wider text-mist-500">
            {item.sector || item.exchange || "US equity"}
          </span>
          <SyncPill status={status} />
        </div>
      </Link>
    </motion.div>
  );
}
