import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Columns3, Download, RotateCcw, Search, SlidersHorizontal } from "lucide-react";
import { toast } from "sonner";
import { screenCsvPath, useScreen, useScreenFields } from "@/api/queries";
import { downloadFile } from "@/api/client";
import { RowsSkeleton } from "@/components/ui/Skeleton";
import { changeColor, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ScreenField, ScreenFilters, ScreenResult } from "@/lib/types";
import { FilterPanel } from "./FilterPanel";
import { SavedScreens } from "./SavedScreens";
import {
  DEFAULT_COLUMNS,
  EMPTY_DRAFT,
  KNOWN_SECTORS,
  LIMIT_OPTIONS,
  SHORT_LABELS,
  draftBands,
  errorDetail,
  filtersToDraft,
  formatCell,
  isSignedField,
  useDebounced,
  type ScreenDraft,
} from "./screenerUtils";
import { InfoTip } from "@/components/ui/InfoTip";
import { type GlossaryKey, GLOSSARY } from "@/lib/glossary";

/** Map screener columns to glossary terms for column-header tips. */
const COL_TERM: Record<string, GlossaryKey> = {
  market_cap: "market_cap",
  pe_ttm: "pe",
  ev_to_ebitda: "ev_ebitda",
  ps_ratio: "ps",
  pb_ratio: "pb",
  profit_margin: "margins",
  gross_margin: "margins",
  revenue_growth: "growth",
  earnings_growth: "growth",
  roe: "roe",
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

const COLUMNS_KEY = "alphascope.screener.columns";

function loadColumns(): string[] {
  try {
    const raw = localStorage.getItem(COLUMNS_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    if (Array.isArray(parsed) && parsed.every((x) => typeof x === "string") && parsed.length) return parsed;
  } catch {
    /* ignore */
  }
  return DEFAULT_COLUMNS;
}

function buildFilters(draft: ScreenDraft, bands: NonNullable<ScreenFilters["bands"]>, search: string): ScreenFilters {
  const f: ScreenFilters = { sort: draft.sort, desc: draft.desc, limit: draft.limit };
  if (Object.keys(bands).length) f.bands = bands;
  if (draft.sectors.length) f.sectors = draft.sectors;
  if (search.trim()) f.search = search.trim();
  return f;
}

function ColumnChooser({
  fields,
  columns,
  onChange,
}: {
  fields: Record<string, ScreenField>;
  columns: string[];
  onChange: (cols: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  const toggle = (field: string) => {
    if (field === "symbol") return;
    const set = new Set(columns);
    if (set.has(field)) set.delete(field);
    else set.add(field);
    // keep the backend's field order so the table layout is stable
    onChange(Object.keys(fields).filter((f) => set.has(f)));
  };

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.02] px-2.5 text-[11px] font-semibold text-mist-300 transition hover:border-white/20 hover:text-mist-100"
        aria-expanded={open}
      >
        <Columns3 className="h-3.5 w-3.5" /> Columns
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-1.5 max-h-80 w-56 overflow-y-auto rounded-xl border border-white/10 bg-ink-900 p-1.5 shadow-2xl">
          {Object.entries(fields).map(([field, meta]) => (
            <label
              key={field}
              className={cn(
                "flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-[11px] text-mist-300 hover:bg-white/[0.04]",
                field === "symbol" && "cursor-default opacity-60",
              )}
            >
              <input
                type="checkbox"
                checked={columns.includes(field)}
                disabled={field === "symbol"}
                onChange={() => toggle(field)}
                className="accent-mint-400"
              />
              {meta.label}
            </label>
          ))}
          <button
            onClick={() => onChange(DEFAULT_COLUMNS)}
            className="mt-1 w-full rounded-md border-t border-white/[0.06] px-2 py-1.5 text-left text-[10.5px] text-mist-500 hover:text-mist-300"
          >
            Reset to defaults
          </button>
        </div>
      )}
    </div>
  );
}

export function Screener({
  draft,
  onDraftChange,
}: {
  draft: ScreenDraft;
  onDraftChange: (updater: (d: ScreenDraft) => ScreenDraft) => void;
}) {
  const { data: fieldsData, isError: fieldsError } = useScreenFields();
  const fields = useMemo(() => fieldsData?.fields ?? {}, [fieldsData]);
  const [panelOpen, setPanelOpen] = useState(false);
  const [columns, setColumns] = useState<string[]>(loadColumns);
  const [currentScreenId, setCurrentScreenId] = useState<number | null>(null);

  useEffect(() => {
    localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
  }, [columns]);

  // Typed inputs (bands, search) are debounced; clicks (sort, sectors, limit) apply immediately.
  const typedKey = JSON.stringify({ bands: draft.bands, search: draft.search });
  const debouncedKey = useDebounced(typedKey, 400);
  const debouncedTyped = useMemo(
    () => JSON.parse(debouncedKey) as Pick<ScreenDraft, "bands" | "search">,
    [debouncedKey],
  );

  const live = useMemo(() => draftBands(draft, fields), [draft, fields]);
  const liveFilters = useMemo(() => buildFilters(draft, live.bands, draft.search), [draft, live.bands]);
  const queryFilters = useMemo(() => {
    const { bands } = draftBands({ ...draft, bands: debouncedTyped.bands }, fields);
    return buildFilters(draft, bands, debouncedTyped.search);
  }, [draft, debouncedTyped, fields]);

  const { data, error, isLoading, isFetching } = useScreen(queryFilters);
  const [lastGood, setLastGood] = useState<ScreenResult | undefined>(undefined);
  useEffect(() => {
    if (data) setLastGood(data);
  }, [data]);
  const result = data ?? lastGood;
  const pending = typedKey !== debouncedKey || isFetching;

  const sectorOptions = useMemo(() => {
    const set = new Map<string, string>();
    for (const s of [...KNOWN_SECTORS, ...draft.sectors, ...(result?.rows ?? []).map((r) => r.sector)]) {
      if (s && !set.has(s.toLowerCase())) set.set(s.toLowerCase(), s);
    }
    return [...set.values()].sort();
  }, [draft.sectors, result]);

  const activeCount =
    Object.values(draft.bands).filter((b) => b.min.trim() || b.max.trim()).length + (draft.sectors.length ? 1 : 0);

  const visibleColumns = columns.filter((c) => c === "symbol" || fields[c] || !fieldsData);

  const onSort = (field: string) => {
    const meta = fields[field];
    onDraftChange((d) =>
      d.sort === field ? { ...d, desc: !d.desc } : { ...d, sort: field, desc: meta?.kind !== "str" },
    );
  };

  const exportCsv = async () => {
    try {
      await downloadFile(screenCsvPath(liveFilters), "screen.csv");
    } catch (err) {
      toast.error("CSV export failed", { description: errorDetail(err) });
    }
  };

  const errorText = error ? errorDetail(error) : null;

  return (
    <section className="panel">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] px-4 py-3">
        <div className="mr-auto">
          <h2 className="font-display text-[15px] font-semibold tracking-tight text-mist-100">Screener</h2>
          <p className="mt-0.5 text-[11px] text-mist-500">
            {result ? (
              <>
                <span className="num text-mist-300">{result.count.toLocaleString("en-US")}</span> shown of{" "}
                <span className="num text-mist-300">{result.total.toLocaleString("en-US")}</span> matches
                {result.as_of ? ` · data ${timeAgo(result.as_of)}` : ""}
              </>
            ) : (
              "Filter the universe by fundamentals, momentum, technicals and signals"
            )}
          </p>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-mist-500" />
          <input
            value={draft.search}
            onChange={(e) => {
              const v = e.target.value;
              onDraftChange((d) => ({ ...d, search: v }));
            }}
            placeholder="Symbol or name..."
            className="input h-8 w-40 py-0 pl-8 pr-2.5 text-[11px]"
            aria-label="Search symbol or name"
          />
        </div>

        <button
          onClick={() => setPanelOpen((o) => !o)}
          aria-expanded={panelOpen}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-semibold transition",
            panelOpen || activeCount
              ? "border-mint-400/30 bg-mint-400/[0.06] text-mint-300"
              : "border-white/10 bg-white/[0.02] text-mist-300 hover:border-white/20 hover:text-mist-100",
          )}
        >
          <SlidersHorizontal className="h-3.5 w-3.5" /> Filters
          {activeCount > 0 && <span className="num rounded-full bg-mint-400/20 px-1.5 text-[10px]">{activeCount}</span>}
        </button>

        {(activeCount > 0 || draft.search) && (
          <button
            onClick={() => {
              onDraftChange((d) => ({ ...EMPTY_DRAFT, sort: d.sort, desc: d.desc, limit: d.limit }));
              setCurrentScreenId(null);
            }}
            className="inline-flex h-8 items-center gap-1 rounded-lg px-2 text-[11px] text-mist-500 transition hover:text-mist-200"
            title="Clear all filters"
          >
            <RotateCcw className="h-3 w-3" /> Reset
          </button>
        )}

        <div className="flex h-8 items-center gap-1 rounded-lg border border-white/10 px-2">
          <span className="text-[10px] text-mist-500">Limit</span>
          <select
            value={draft.limit}
            onChange={(e) => {
              const v = Number(e.target.value);
              onDraftChange((d) => ({ ...d, limit: v }));
            }}
            className="num bg-transparent text-[11px] font-semibold text-mist-300 outline-none"
            aria-label="Row limit"
          >
            {LIMIT_OPTIONS.map((n) => (
              <option key={n} value={n} className="bg-ink-900">
                {n}
              </option>
            ))}
          </select>
        </div>

        <ColumnChooser fields={fields} columns={columns} onChange={setColumns} />

        <SavedScreens
          filters={liveFilters}
          currentId={currentScreenId}
          disabled={!fieldsData}
          onCurrentChange={setCurrentScreenId}
          onLoad={(screen) => {
            onDraftChange(() => filtersToDraft(screen.filters, fields));
            if (screen.filters.bands && Object.keys(screen.filters.bands).length) setPanelOpen(true);
          }}
        />

        <button
          onClick={exportCsv}
          className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.02] px-2.5 text-[11px] font-semibold text-mist-300 transition hover:border-white/20 hover:text-mist-100"
          title="Export the current screen as CSV"
        >
          <Download className="h-3.5 w-3.5" /> CSV
        </button>
      </div>

      {/* Active sector chips (visible even when the drawer is closed) */}
      {draft.sectors.length > 0 && !panelOpen && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-white/[0.06] px-4 py-2">
          <span className="text-[10px] text-mist-500">Sector</span>
          {draft.sectors.map((s) => (
            <button
              key={s}
              onClick={() => onDraftChange((d) => ({ ...d, sectors: d.sectors.filter((x) => x !== s) }))}
              className="rounded-full border border-mint-400/40 bg-mint-400/10 px-2.5 py-0.5 text-[10.5px] text-mint-300 transition hover:border-mint-400/60"
              title="Remove sector filter"
            >
              {s} x
            </button>
          ))}
        </div>
      )}

      {panelOpen && (
        <FilterPanel
          fields={fields}
          draft={draft}
          sectorOptions={sectorOptions}
          onBandChange={(field, band) => onDraftChange((d) => ({ ...d, bands: { ...d.bands, [field]: band } }))}
          onToggleSector={(s) =>
            onDraftChange((d) => {
              const has = d.sectors.some((x) => x.toLowerCase() === s.toLowerCase());
              return { ...d, sectors: has ? d.sectors.filter((x) => x.toLowerCase() !== s.toLowerCase()) : [...d.sectors, s] };
            })
          }
          onClearSectors={() => onDraftChange((d) => ({ ...d, sectors: [] }))}
        />
      )}

      {(errorText || live.invalid.length > 0 || fieldsError) && (
        <div className="border-b border-white/[0.06] px-4 py-2 text-[11px] text-rose-400" role="alert">
          {fieldsError && <div>Could not load screener fields.</div>}
          {live.invalid.length > 0 && <div>Not a number: {live.invalid.join(", ")} - those filters are ignored.</div>}
          {errorText && <div>Screen failed: {errorText}</div>}
        </div>
      )}

      {/* Results */}
      {isLoading && !result ? (
        <div className="p-4">
          <RowsSkeleton rows={8} />
        </div>
      ) : (
        <div className={cn("max-h-[640px] overflow-auto transition-opacity", pending && "opacity-60")}>
          <table className="w-full border-separate border-spacing-0 text-[11px]">
            <thead className="sticky top-0 z-10 bg-ink-900">
              <tr>
                {visibleColumns.map((col) => {
                  const meta = fields[col];
                  const numeric = meta && meta.kind !== "str";
                  const sorted = draft.sort === col;
                  return (
                    <th
                      key={col}
                      scope="col"
                      aria-sort={sorted ? (draft.desc ? "descending" : "ascending") : "none"}
                      className={cn(
                        "whitespace-nowrap border-b border-white/[0.06] px-3 py-2 text-[9.5px] font-semibold uppercase tracking-[0.12em]",
                        numeric ? "text-right" : "text-left",
                        col === "symbol" && "sticky left-0 z-10 bg-ink-900",
                      )}
                    >
                      <button
                        onClick={() => onSort(col)}
                        title={meta ? `Sort by ${meta.label}` : col}
                        className={cn(
                          "inline-flex items-center gap-1 uppercase transition",
                          sorted ? "text-mist-100" : "text-mist-500 hover:text-mist-300",
                        )}
                      >
                        {SHORT_LABELS[col] ?? meta?.label ?? col}
                        {sorted && (draft.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}
                        {!sorted && COL_TERM[col] && GLOSSARY[COL_TERM[col]] && (
                          <InfoTip term={COL_TERM[col]} size={10} className="normal-case tracking-normal" />
                        )}
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {(result?.rows ?? []).map((row) => (
                <tr key={row.symbol} className="group">
                  {visibleColumns.map((col) => {
                    const meta = fields[col];
                    const value = row[col];
                    if (col === "symbol") {
                      return (
                        <td
                          key={col}
                          className="sticky left-0 border-b border-white/[0.04] bg-ink-900 px-3 py-1.5 group-hover:bg-ink-850"
                        >
                          <Link to={`/ticker/${row.symbol}`} className="font-mono text-[11px] font-semibold text-mint-300 hover:underline">
                            {row.symbol}
                          </Link>
                        </td>
                      );
                    }
                    const numeric = meta && meta.kind !== "str";
                    return (
                      <td
                        key={col}
                        className={cn(
                          "border-b border-white/[0.04] px-3 py-1.5 group-hover:bg-white/[0.025]",
                          numeric
                            ? cn("num whitespace-nowrap text-right", isSignedField(col, meta) && typeof value === "number" ? changeColor(value) : "text-mist-200")
                            : "max-w-[220px] truncate text-mist-300",
                        )}
                        title={!numeric && typeof value === "string" ? value : undefined}
                      >
                        {formatCell(value, meta, col)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {result && result.rows.length === 0 && (
            <div className="px-4 py-12 text-center text-xs text-mist-500">No stocks match these filters.</div>
          )}
        </div>
      )}
    </section>
  );
}
