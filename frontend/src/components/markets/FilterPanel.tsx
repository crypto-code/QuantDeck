import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import { type GlossaryKey, GLOSSARY } from "@/lib/glossary";
import type { ScreenField } from "@/lib/types";

/** Map screener field names to glossary terms where the glossary has a matching entry. */
const FIELD_TERM: Record<string, GlossaryKey> = {
  market_cap: "market_cap",
  pe_ttm: "pe",
  forward_pe: "pe",
  ev_to_ebitda: "ev_ebitda",
  ps_ratio: "ps",
  pb_ratio: "pb",
  profit_margin: "margins",
  gross_margin: "margins",
  operating_margin: "margins",
  revenue_growth: "growth",
  earnings_growth: "growth",
  roe: "roe",
  roa: "roa",
  debt_to_equity: "debt_equity",
  dividend_yield: "dividend_yield",
  beta: "beta",
  ret_1m: "momentum",
  ret_3m: "momentum",
  ret_6m: "momentum",
  mom_12_1: "momentum",
  dist_sma50: "sma",
  dist_sma200: "sma",
  rsi_14: "rsi",
  atr_pct: "atr",
  volume_z: "volume_z",
  sentiment: "sentiment",
  forecast_h5: "forecast",
  forecast_h1: "forecast",
  forecast_h10: "forecast",
};

import { FILTER_GROUPS, parseInput, type BandDraft, type ScreenDraft } from "./screenerUtils";

function unitFor(meta: ScreenField): string {
  if (meta.kind === "pct") return "%";
  if (meta.kind === "ratio") return "x";
  if (meta.kind === "money") return "$";
  return "";
}

function placeholderFor(which: "min" | "max", field: string): string {
  if (field === "market_cap") return which === "min" ? "e.g. 10B" : "Max";
  return which === "min" ? "Min" : "Max";
}

function BandInput({
  value,
  placeholder,
  onChange,
  label,
}: {
  value: string;
  placeholder: string;
  onChange: (v: string) => void;
  label: string;
}) {
  const bad = Number.isNaN(parseInput(value));
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      inputMode="decimal"
      aria-label={label}
      aria-invalid={bad}
      className={cn(
        "num h-7 w-full min-w-0 rounded-lg border bg-ink-950/60 px-2 text-[11px] text-mist-100 outline-none transition placeholder:text-mist-600 focus:border-mint-400/50",
        bad ? "border-rose-400/60" : "border-white/10",
      )}
    />
  );
}

export function FilterPanel({
  fields,
  draft,
  sectorOptions,
  onBandChange,
  onToggleSector,
  onClearSectors,
}: {
  fields: Record<string, ScreenField>;
  draft: ScreenDraft;
  sectorOptions: string[];
  onBandChange: (field: string, band: BandDraft) => void;
  onToggleSector: (sector: string) => void;
  onClearSectors: () => void;
}) {
  const selected = new Set(draft.sectors.map((s) => s.toLowerCase()));
  return (
    <div className="space-y-4 border-b border-white/[0.06] px-4 py-4">
      <div>
        <div className="mb-2 flex items-center gap-2">
          <span className="text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">Sectors</span>
          {draft.sectors.length > 0 && (
            <button onClick={onClearSectors} className="text-[10px] text-mist-500 underline-offset-2 hover:text-mist-300 hover:underline">
              Clear
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {sectorOptions.map((s) => {
            const on = selected.has(s.toLowerCase());
            return (
              <button
                key={s}
                onClick={() => onToggleSector(s)}
                aria-pressed={on}
                className={cn(
                  "rounded-full border px-2.5 py-1 text-[10.5px] font-medium transition",
                  on
                    ? "border-mint-400/40 bg-mint-400/10 text-mint-300"
                    : "border-white/10 bg-white/[0.02] text-mist-400 hover:border-white/20 hover:text-mist-200",
                )}
              >
                {s}
              </button>
            );
          })}
        </div>
      </div>

      <div className="grid gap-x-6 gap-y-4 md:grid-cols-2 xl:grid-cols-4">
        {FILTER_GROUPS.map((group) => {
          const entries = Object.entries(fields).filter(([, m]) => m.group === group.key && m.kind !== "str");
          if (!entries.length) return null;
          return (
            <div key={group.key}>
              <div className="mb-2 text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">{group.label}</div>
              <div className="space-y-1.5">
                {entries.map(([field, meta]) => {
                  const band = draft.bands[field] ?? { min: "", max: "" };
                  const unit = unitFor(meta);
                  const active = band.min.trim() !== "" || band.max.trim() !== "";
                  return (
                    <div key={field} className="grid grid-cols-[minmax(0,1fr)_64px_64px_12px] items-center gap-1.5">
                      <span
                        className={cn("flex min-w-0 items-center gap-1 text-[11px]", active ? "font-semibold text-mist-100" : "text-mist-400")}
                      >
                        <span className="truncate" title={meta.label}>{meta.label}</span>
                        {FIELD_TERM[field] && GLOSSARY[FIELD_TERM[field]] && (
                          <InfoTip term={FIELD_TERM[field]} size={10} />
                        )}
                      </span>
                      <BandInput
                        value={band.min}
                        placeholder={placeholderFor("min", field)}
                        label={`${meta.label} minimum`}
                        onChange={(v) => onBandChange(field, { ...band, min: v })}
                      />
                      <BandInput
                        value={band.max}
                        placeholder={placeholderFor("max", field)}
                        label={`${meta.label} maximum`}
                        onChange={(v) => onBandChange(field, { ...band, max: v })}
                      />
                      <span className="text-[10px] text-mist-600">{unit}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
      <p className="text-[10px] text-mist-600">
        Percent fields are entered as percents (5 = 5%). Dollar amounts accept K / M / B / T suffixes.
      </p>
    </div>
  );
}
