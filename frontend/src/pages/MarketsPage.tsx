import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDownRight, ArrowUpRight, Plus } from "lucide-react";
import { useBreadth, useMacro, useMarketOverview } from "@/api/queries";
import { Sparkline } from "@/components/Sparkline";
import { BreadthTiles } from "@/components/markets/BreadthTiles";
import { SectorHeatmap } from "@/components/markets/SectorHeatmap";
import { Screener } from "@/components/markets/Screener";
import { UniverseList } from "@/components/markets/UniverseList";
import { EMPTY_DRAFT, type ScreenDraft } from "@/components/markets/screenerUtils";
import { useUi } from "@/store/ui";
import { changeColor, fmtPct, fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { MacroItem, MarketOverview } from "@/lib/types";

type Tab = "screener" | "quotes";

function MacroTile({ item }: { item: MacroItem }) {
  const up = item.change_pct >= 0;
  const isVix = item.label === "VIX";
  // VIX: rising = bad (rose), falling = mint; others: rising = mint
  const positive = isVix ? !up : up;
  return (
    <div className="panel flex flex-col gap-1.5 p-3.5">
      <div className="flex items-center justify-between">
        <span className="text-[9.5px] font-semibold uppercase tracking-wider text-mist-500">
          {item.label}
        </span>
        <span
          className={cn(
            "flex items-center gap-0.5 text-[10px] font-semibold",
            positive ? "text-mint-400" : "text-rose-400",
          )}
        >
          {up ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
          {fmtPct(item.change_pct)}
        </span>
      </div>
      <div className="num text-lg font-semibold text-mist-100">
        {item.label === "10Y" || item.label === "30Y" || item.label === "3M"
          ? `${item.price.toFixed(2)}%`
          : item.label === "VIX"
            ? item.price.toFixed(2)
            : item.price < 10
              ? item.price.toFixed(4)
              : `$${fmtPrice(item.price)}`}
      </div>
      <div className="text-[9px] text-mist-600">{item.description}</div>
    </div>
  );
}

export function MarketsPage() {
  const { data: overview } = useMarketOverview();
  const { data: macro } = useMacro();
  const { data: breadth } = useBreadth();
  const openAdd = useUi((s) => s.openAdd);
  const [tab, setTab] = useState<Tab>("screener");
  const [draft, setDraft] = useState<ScreenDraft>(EMPTY_DRAFT);
  const screenerRef = useRef<HTMLDivElement>(null);

  const selectSector = (sector: string | null) => {
    setDraft((d) => {
      if (sector === null) return { ...d, sectors: [] };
      const only = d.sectors.length === 1 && d.sectors[0].toLowerCase() === sector.toLowerCase();
      return { ...d, sectors: only ? [] : [sector] };
    });
    setTab("screener");
    screenerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-[26px] font-semibold tracking-tight text-mist-100">Markets</h1>
          <p className="mt-0.5 text-xs text-mist-500">
            {breadth
              ? `${breadth.universe} large-cap names · ${breadth.advancers} advancing · ${breadth.decliners} declining`
              : "Large-cap universe"}
          </p>
        </div>
        <button onClick={() => openAdd()} className="btn-primary h-9 px-3.5 py-0 text-xs">
          <Plus className="h-4 w-4" /> Add ticker
        </button>
      </div>

      {/* Index overview */}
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

      {/* Macro dashboard */}
      {(macro?.items ?? []).length > 0 && (
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="font-display text-[13px] font-semibold text-mist-300">Macro</h2>
            {macro?.as_of && (
              <span className="text-[9px] text-mist-600">
                Updated {new Date(macro.as_of).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
            )}
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8">
            {macro!.items.map((item) => (
              <MacroTile key={item.symbol} item={item} />
            ))}
          </div>
        </section>
      )}

      <BreadthTiles />

      <SectorHeatmap activeSectors={draft.sectors} onSelectSector={selectSector} />

      <div ref={screenerRef} className="scroll-mt-4 space-y-3">
        <div className="inline-flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5" role="tablist">
          {([
            ["screener", "Screener"],
            ["quotes", "Live quotes"],
          ] as [Tab, string][]).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={cn(
                "rounded-md px-3 py-1 text-[11px] font-semibold transition",
                tab === key ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        {tab === "screener" ? <Screener draft={draft} onDraftChange={setDraft} /> : <UniverseList />}
      </div>
    </div>
  );
}
