import { useMemo, useRef, useState } from "react";
import { AlertTriangle, Landmark } from "lucide-react";
import { useMacro, useMacroHistory, useMacroReleases } from "@/api/queries";
import { SectionHeader } from "@/components/ui/Section";
import { Skeleton } from "@/components/ui/Skeleton";
import { MacroStatTiles } from "@/components/macro/MacroStatTiles";
import { YieldCurveChart } from "@/components/macro/YieldCurveChart";
import { MacroSmallMultiples, RANGES, RangeSelector, type RangeKey } from "@/components/macro/MacroSmallMultiples";
import { ReleaseCalendar } from "@/components/macro/ReleaseCalendar";
import { sortSeries } from "@/components/macro/macroFormat";
import { changeColor, fmtDate, fmtPct, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { MacroHistory } from "@/lib/types";

function LiveStrip() {
  const { data, isLoading } = useMacro();
  if (isLoading) return <Skeleton className="h-9 w-full rounded-xl" />;
  const items = data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <div className="panel flex flex-wrap items-center gap-x-5 gap-y-1.5 px-4 py-2.5">
      <span className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-mist-500">Live</span>
      {items.map((it) => (
        <span key={it.symbol} className="flex items-baseline gap-1.5 text-[11px]" title={it.description}>
          <span className="text-mist-400">{it.label}</span>
          <span className="num font-semibold text-mist-100">{fmtPrice(it.price)}</span>
          <span className={cn("num text-[10px]", changeColor(it.change_pct))}>{fmtPct(it.change_pct)}</span>
        </span>
      ))}
      <span className="ml-auto text-[9.5px] text-mist-600">Intraday quotes · {timeAgo(data?.as_of)}</span>
    </div>
  );
}

export function MacroPage() {
  const [range, setRange] = useState<RangeKey>("1Y");
  const months = RANGES.find((r) => r.key === range)!.months;
  const days = range === "5Y" ? 1825 : 730;

  const history = useMacroHistory([], days);
  const releases = useMacroReleases(45);

  // Hold the previous render while a new range's data loads (no skeleton flash on refetch).
  const lastHistory = useRef<MacroHistory | undefined>(undefined);
  if (history.data) lastHistory.current = history.data;
  const hist = history.data ?? lastHistory.current;
  const initialLoading = !hist && history.isLoading;
  const refreshing = !history.data && !!hist && history.isFetching;

  const series = useMemo(() => sortSeries(hist?.series ?? []), [hist]);
  const curve = hist?.curve;
  const latestDate = series.reduce<string | null>((acc, s) => (s.date && (!acc || s.date > acc) ? s.date : acc), null);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <Landmark className="h-3.5 w-3.5" /> Macro
          </div>
          <h1 className="mt-1 font-display text-[26px] font-semibold tracking-tight text-mist-100">Macro dashboard</h1>
          <p className="mt-0.5 text-xs text-mist-500">
            Rates, credit, risk and dollar/commodity backdrop · Source: {hist?.source ?? "FRED"} (daily, published with ~1
            day lag)
            {latestDate ? ` · latest observation ${fmtDate(latestDate, { year: "numeric" })}` : ""}
          </p>
        </div>
      </div>

      <LiveStrip />

      {history.isError && !hist ? (
        <div className="panel flex items-center gap-2 px-4 py-6 text-xs text-rose-300">
          <AlertTriangle className="h-4 w-4 shrink-0" /> Could not load FRED macro history.
          <button onClick={() => history.refetch()} className="ml-2 underline underline-offset-2 hover:text-rose-200">
            Retry
          </button>
        </div>
      ) : !initialLoading && series.length === 0 ? (
        <div className="panel px-4 py-12 text-center text-xs text-mist-500">
          No macro series available yet. The backend fetches FRED data on demand; try again shortly.
        </div>
      ) : (
        <>
          {/* 1. Stat tiles */}
          <section>
            <SectionHeader
              title="Latest readings"
              subtitle="Last FRED observation · change over the previous 20 observations (bp for rates)"
              info={{ term: "rates", title: "Macro indicators", body: "Key US macro data from FRED: rates, credit spreads, the VIX, dollar and commodities. Each tile shows the latest reading and the change over the past 20 trading days." }}
            />
            <MacroStatTiles series={series} loading={initialLoading} />
          </section>

          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            {/* 2. Yield curve */}
            <section className="panel p-4">
              <SectionHeader
                title="Treasury yield curve"
                subtitle="Constant-maturity yields by tenor · latest vs ~1 month earlier"
                info={{ term: "yield_curve" }}
              />
              {initialLoading || !curve ? (
                <Skeleton className="h-[284px] w-full rounded-xl" />
              ) : (
                <YieldCurveChart curve={curve} />
              )}
            </section>

            {/* 4. Release calendar */}
            <section className="panel p-4">
              <SectionHeader title="Release calendar" subtitle="Major US data releases · next 45 days" info={{ term: "release_calendar" }} />
              <div className="max-h-[420px] overflow-y-auto pr-1">
                <ReleaseCalendar data={releases.data} loading={releases.isLoading} error={releases.error} />
              </div>
            </section>
          </div>

          {/* 3. History small multiples */}
          <section>
            <SectionHeader
              title="History"
              subtitle={`One chart per series, each on its own scale · ${RANGES.find((r) => r.key === range)!.label} window`}
              action={<RangeSelector value={range} onChange={setRange} />}
            />
            <MacroSmallMultiples series={series} months={months} loading={initialLoading} refreshing={refreshing} />
          </section>
        </>
      )}
    </div>
  );
}
