import { Bookmark, ExternalLink } from "lucide-react";
import { SentimentChip } from "@/components/SentimentChip";
import { fmtDateTime, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { NewsItem } from "@/lib/types";

export function NewsRow({
  item,
  onRead,
  compact = false,
}: {
  item: NewsItem;
  onRead?: (id: string) => void;
  compact?: boolean;
}) {
  return (
    <article
      className={cn(
        "group relative rounded-xl border px-3.5 py-3 transition",
        item.read
          ? "border-transparent hover:border-white/[0.06] hover:bg-white/[0.02]"
          : "border-white/[0.05] bg-white/[0.015] hover:border-white/[0.1]",
      )}
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            "mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full",
            item.sentiment_label === "positive"
              ? "bg-mint-400"
              : item.sentiment_label === "negative"
                ? "bg-rose-400"
                : "bg-mist-500",
          )}
        />
        <div className="min-w-0 flex-1">
          <a
            href={item.url || undefined}
            target="_blank"
            rel="noreferrer"
            onClick={() => onRead?.(item.id)}
            className="block"
          >
            <h4
              className={cn(
                "font-medium leading-snug text-mist-100 transition group-hover:text-white",
                compact ? "line-clamp-2 text-[12.5px]" : "line-clamp-2 text-sm",
              )}
            >
              {item.headline}
            </h4>
            {!compact && item.summary && (
              <p className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-mist-500">
                {item.summary}
              </p>
            )}
          </a>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <SentimentChip label={item.sentiment_label} score={item.sentiment} />
            {item.event_type && item.event_type !== "general" && (
              <span className="chip px-1.5 py-0 text-[9px] capitalize">{item.event_type.replace(/_/g, " ")}</span>
            )}
            <span className="truncate text-[10px] text-mist-500">{item.source}</span>
            <span className="text-mist-600">·</span>
            <span className="text-[10px] text-mist-500" title={fmtDateTime(item.published_at)}>
              {timeAgo(item.published_at)}
            </span>
            {item.symbols.slice(0, 2).map((symbol) => (
              <span key={symbol} className="font-mono text-[9.5px] text-mist-400">
                {symbol}
              </span>
            ))}
            {!item.read && onRead && (
              <button
                onClick={() => onRead(item.id)}
                className="ml-auto flex items-center gap-1 text-[9.5px] font-medium text-mist-500 opacity-0 transition hover:text-mint-300 group-hover:opacity-100"
              >
                <Bookmark className="h-3 w-3" /> Mark read
              </button>
            )}
          </div>
        </div>
        <a
          href={item.url || undefined}
          target="_blank"
          rel="noreferrer"
          className="mt-1 text-mist-600 opacity-0 transition hover:text-mint-300 group-hover:opacity-100"
        >
          <ExternalLink className="h-3.5 w-3.5" />
        </a>
      </div>
    </article>
  );
}

export function NewsList({
  items,
  loading,
  onRead,
  compact = false,
}: {
  items: NewsItem[];
  loading?: boolean;
  onRead?: (id: string) => void;
  compact?: boolean;
}) {
  if (loading) {
    return (
      <div className="space-y-2">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={index} className="rounded-xl border border-white/[0.04] p-3">
            <div className="h-3 w-5/6 animate-pulse rounded bg-white/[0.05]" />
            <div className="mt-2 h-2.5 w-1/3 animate-pulse rounded bg-white/[0.04]" />
          </div>
        ))}
      </div>
    );
  }
  if (items.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-[11px] text-mist-500">
        No headlines for this filter yet. Run a news scan to pull the latest.
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {items.map((item) => (
        <NewsRow key={item.id} item={item} onRead={onRead} compact={compact} />
      ))}
    </div>
  );
}
