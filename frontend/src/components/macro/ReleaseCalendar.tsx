import { AlertTriangle, CalendarCheck2, CalendarClock } from "lucide-react";
import type { MacroRelease, MacroReleases } from "@/lib/types";
import { RowsSkeleton } from "@/components/ui/Skeleton";
import { timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";

function weekOf(dateStr: string) {
  const d = new Date(`${dateStr.slice(0, 10)}T00:00:00`);
  const day = d.getDay();
  const mon = new Date(d);
  mon.setDate(d.getDate() + (day === 0 ? -6 : 1 - day));
  const sun = new Date(mon);
  sun.setDate(mon.getDate() + 6);
  const f = (x: Date) => x.toLocaleDateString("en-US", { month: "short", day: "numeric" });
  const key = `${mon.getFullYear()}-${String(mon.getMonth() + 1).padStart(2, "0")}-${String(mon.getDate()).padStart(2, "0")}`;
  return { key, label: `Week of ${f(mon)} – ${f(sun)}` };
}

function groupByWeek(events: MacroRelease[]) {
  const map = new Map<string, { label: string; events: MacroRelease[] }>();
  for (const ev of [...events].sort((a, b) => a.date.localeCompare(b.date))) {
    const { key, label } = weekOf(ev.date);
    if (!map.has(key)) map.set(key, { label, events: [] });
    map.get(key)!.events.push(ev);
  }
  return Array.from(map.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, v]) => ({ key, ...v }));
}

function StatusBadge({ confirmed }: { confirmed: boolean }) {
  const Icon = confirmed ? CalendarCheck2 : CalendarClock;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wide",
        confirmed
          ? "border border-mint-400/25 bg-mint-400/10 text-mint-300"
          : "border border-white/[0.08] text-mist-400",
      )}
    >
      <Icon className="h-3 w-3" aria-hidden="true" />
      {confirmed ? "Scheduled" : "Estimated"}
    </span>
  );
}

export function ReleaseCalendar({
  data,
  loading,
  error,
}: {
  data?: MacroReleases;
  loading: boolean;
  error?: unknown;
}) {
  if (loading) return <RowsSkeleton rows={6} />;

  if (error && !data) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-rose-400/20 bg-rose-400/5 px-3 py-2.5 text-xs text-rose-300">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> Could not load the release calendar.
      </div>
    );
  }

  const events = data?.events ?? [];
  const weeks = groupByWeek(events);

  return (
    <div className="space-y-4">
      {data?.error && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-400/20 bg-amber-400/5 px-3 py-2 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>{data.error}</span>
        </div>
      )}

      {weeks.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/10 px-4 py-10 text-center text-xs text-mist-500">
          No macro releases in the next 45 days.
        </div>
      ) : (
        weeks.map((w) => (
          <section key={w.key}>
            <div className="mb-1.5 flex items-center gap-2">
              <h3 className="text-[10px] font-semibold uppercase tracking-[0.16em] text-mist-500">{w.label}</h3>
              <span className="chip px-1.5 py-0 text-[8.5px]">{w.events.length}</span>
            </div>
            <ul className="divide-y divide-white/[0.04] rounded-xl border border-white/[0.05] bg-white/[0.015]">
              {w.events.map((ev, i) => (
                <li key={`${ev.date}-${ev.name}-${i}`} className="flex items-center gap-3 px-3 py-2">
                  <div className="w-[68px] shrink-0 text-[11px] text-mist-400">
                    {new Date(`${ev.date.slice(0, 10)}T00:00:00`).toLocaleDateString("en-US", {
                      weekday: "short",
                      month: "short",
                      day: "numeric",
                    })}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[12px] font-medium text-mist-100">{ev.name}</div>
                    <div className="truncate text-[10px] text-mist-500">
                      {ev.kind}
                      {ev.source ? ` · ${ev.source}` : ""}
                    </div>
                  </div>
                  <StatusBadge confirmed={ev.confirmed} />
                </li>
              ))}
            </ul>
          </section>
        ))
      )}

      {data && (
        <p className="text-[10px] text-mist-600">
          Source: {data.source === "FRED" ? "FRED release calendar" : "static schedule (estimated dates)"}
          {data.as_of ? ` · updated ${timeAgo(data.as_of)}` : ""}. “Scheduled” dates are confirmed by the publisher;
          “Estimated” dates follow the usual cadence and may shift.
        </p>
      )}
    </div>
  );
}
