import { useState } from "react";
import { CalendarDays } from "lucide-react";
import { useEarningsCalendar } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtCompact } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { CalendarEvent } from "@/lib/types";

// --- Helpers ------------------------------------------------------------------
function getWeekKey(dateStr: string) {
  const d = new Date(`${dateStr}T00:00:00`);
  // Monday of that week
  const day = d.getDay(); // 0=Sun
  const diff = day === 0 ? -6 : 1 - day;
  const mon = new Date(d);
  mon.setDate(d.getDate() + diff);
  const fri = new Date(mon);
  fri.setDate(mon.getDate() + 4);
  return {
    key: mon.toISOString().slice(0, 10),
    label: `${mon.toLocaleDateString("en-US", { month: "short", day: "numeric" })} - ${fri.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}`,
  };
}

function groupByWeek(events: CalendarEvent[]) {
  const map = new Map<string, { label: string; events: CalendarEvent[] }>();
  for (const ev of events) {
    const { key, label } = getWeekKey(ev.date);
    if (!map.has(key)) map.set(key, { label, events: [] });
    map.get(key)!.events.push(ev);
  }
  return Array.from(map.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([, v]) => v);
}

function fmtDay(dateStr: string) {
  return new Date(`${dateStr}T00:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

// --- Event card ---------------------------------------------------------------
function EventCard({ event }: { event: CalendarEvent }) {
  return (
    <div className="panel-hover rounded-xl border border-white/[0.06] bg-white/[0.02] p-3 transition">
      <div className="flex items-start justify-between gap-2">
        <span className="font-mono text-[12px] font-semibold text-mint-400">
          {event.symbol}
        </span>
        <span
          className={cn(
            "rounded px-1.5 py-0.5 text-[8px] font-semibold uppercase",
            event.confirmed
              ? "border border-mint-400/25 bg-mint-400/10 text-mint-300"
              : "border border-white/[0.08] text-mist-500",
          )}
        >
          {event.confirmed ? "scheduled" : "estimated"}
        </span>
      </div>

      {event.name && (
        <div className="mt-0.5 truncate text-[10px] text-mist-400">{event.name}</div>
      )}

      <div className="mt-2 text-[9.5px] text-mist-500">{fmtDay(event.date)}</div>

      <div className="mt-2 grid grid-cols-2 gap-1.5">
        <div className="rounded-lg bg-white/[0.03] px-2 py-1">
          <div className="text-[8px] uppercase tracking-wider text-mist-600">EPS est.</div>
          <div className="num text-[11px] font-semibold text-mist-300">
            {event.eps_estimate !== null && event.eps_estimate !== undefined
              ? `$${event.eps_estimate.toFixed(2)}`
              : "-"}
          </div>
        </div>
        <div className="rounded-lg bg-white/[0.03] px-2 py-1">
          <div className="text-[8px] uppercase tracking-wider text-mist-600">Rev est.</div>
          <div className="num text-[11px] font-semibold text-mist-300">
            {event.revenue_estimate !== null && event.revenue_estimate !== undefined
              ? `$${fmtCompact(event.revenue_estimate)}`
              : "-"}
          </div>
        </div>
      </div>
    </div>
  );
}

// --- Main page ----------------------------------------------------------------
export function CalendarPage() {
  const [watchlistOnly, setWatchlistOnly] = useState(false);
  const { data, isLoading } = useEarningsCalendar(watchlistOnly);

  const events = data?.events ?? [];
  const weeks = groupByWeek(events);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <CalendarDays className="h-3.5 w-3.5" /> Calendar
          </div>
          <h1 className="mt-1 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            Earnings Calendar
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            Upcoming earnings releases with analyst estimates
          </p>
        </div>

        {/* Filter toggle */}
        <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
          <button
            onClick={() => setWatchlistOnly(false)}
            className={cn(
              "rounded-md px-3 py-1 text-[10px] font-semibold transition",
              !watchlistOnly ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
            )}
          >
            All universe
          </button>
          <button
            onClick={() => setWatchlistOnly(true)}
            className={cn(
              "rounded-md px-3 py-1 text-[10px] font-semibold transition",
              watchlistOnly ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
            )}
          >
            My watchlist
          </button>
        </div>
      </div>

      {/* Content */}
      {isLoading ? (
        <div className="space-y-6">
          {[...Array(2)].map((_, i) => (
            <div key={i} className="space-y-3">
              <Skeleton className="h-5 w-48" />
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                {[...Array(4)].map((_, j) => (
                  <Skeleton key={j} className="h-28 w-full rounded-xl" />
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : events.length === 0 ? (
        <div className="panel px-4 py-16 text-center text-xs text-mist-500">
          No earnings events found
          {watchlistOnly ? " for your watchlist" : ""}.
        </div>
      ) : (
        <div className="space-y-6">
          {weeks.map((week) => (
            <section key={week.label}>
              <div className="mb-3 flex items-center gap-3">
                <h2 className="font-display text-[13px] font-semibold text-mist-200">
                  {week.label}
                </h2>
                <span className="chip px-1.5 py-0 text-[8.5px]">
                  {week.events.length}
                </span>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                {week.events.map((ev, i) => (
                  <EventCard key={`${ev.symbol}-${i}`} event={ev} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
