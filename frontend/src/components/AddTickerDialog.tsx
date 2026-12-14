import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Check, Plus, RotateCcw, Search, Sparkles, X } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/api/client";
import { keys, useAddWatchlist, usePredictions, useSearch, useSyncStatuses } from "@/api/queries";
import { SyncRing } from "@/components/sync/SyncRing";
import { SyncStageList } from "@/components/sync/SyncStageList";
import { useUi } from "@/store/ui";
import { cn } from "@/lib/utils";
import { fmtPct } from "@/lib/format";
import { stageLabel } from "@/lib/sync";
import type { SyncStatus } from "@/lib/types";

export function AddTickerDialog() {
  const { addOpen, addSymbol, closeAdd } = useUi();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [mode, setMode] = useState<"search" | "progress">("search");
  const [symbol, setSymbol] = useState<string>("");
  const [search, setSearch] = useState("");
  const addWatchlist = useAddWatchlist();
  const { data: searchData } = useSearch(search);
  const statuses = useSyncStatuses(symbol ? [symbol] : []);
  const status: SyncStatus | undefined = statuses.data?.items?.[0];
  const ready = status?.status === "ready" || (status?.progress ?? 0) >= 100;
  const failed = status?.status === "failed";
  const predictions = usePredictions(symbol, Boolean(symbol) && ready);

  useEffect(() => {
    if (!addOpen) return;
    const clean = addSymbol.trim().toUpperCase();
    if (clean) begin(clean);
    else {
      setMode("search");
      setSymbol("");
      setSearch("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [addOpen, addSymbol]);

  useEffect(() => {
    if (!ready || !symbol) return;
    toast.success(`${symbol} is ready`, {
      description: "Price history, news sentiment and forecasts are synced.",
    });
    qc.invalidateQueries({ queryKey: keys.watchlist });
    qc.invalidateQueries({ queryKey: keys.summary(symbol) });
    qc.invalidateQueries({ queryKey: keys.insights(symbol) });
    qc.invalidateQueries({ queryKey: keys.predictions(symbol) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, symbol]);

  const begin = (raw: string) => {
    const clean = raw.trim().toUpperCase().replace(/[^A-Z0-9.\-]/g, "");
    if (!clean) return;
    setSymbol(clean);
    setMode("progress");
    addWatchlist.mutate({ symbol: clean });
  };

  const prediction = ready ? predictions.data?.items?.["5"] : undefined;
  const progress = ready ? 100 : (status?.progress ?? 0);
  const results = searchData?.results ?? [];

  return (
    <AnimatePresence>
      {addOpen && (
        <motion.div
          className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink-950/70 px-4 py-10 backdrop-blur-md sm:items-center"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeAdd();
          }}
        >
          <motion.div
            initial={{ opacity: 0, y: 18, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.98 }}
            transition={{ type: "spring", stiffness: 320, damping: 30 }}
            className="panel relative w-full max-w-[600px] overflow-hidden"
          >
            <div className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-mint-400/10 blur-3xl" />
            <div className="pointer-events-none absolute -left-24 bottom-0 h-56 w-56 rounded-full bg-sky-400/10 blur-3xl" />

            <div className="relative flex items-center justify-between border-b border-white/[0.06] px-5 py-4">
              <div className="flex items-center gap-2.5">
                <span className="grid h-8 w-8 place-items-center rounded-lg border border-mint-400/20 bg-mint-400/10 text-mint-300">
                  <Sparkles className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="font-display text-sm font-semibold text-mist-100">
                    {mode === "search" ? "Track a new ticker" : `Preparing ${symbol}`}
                  </h2>
                  <p className="text-[11px] text-mist-500">
                    {mode === "search"
                      ? "30 days of context, scored and modeled automatically."
                      : "Syncing data and warming the models in the background."}
                  </p>
                </div>
              </div>
              <button onClick={closeAdd} className="btn-icon h-8 w-8">
                <X className="h-4 w-4" />
              </button>
            </div>

            {mode === "search" ? (
              <div className="relative p-5">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500" />
                  <input
                    autoFocus
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && results[0]) begin(results[0].symbol);
                    }}
                    placeholder="Ticker or company name (AAPL, Nvidia...)"
                    className="input h-11 pl-10"
                  />
                </div>

                <div className="mt-3 max-h-[330px] space-y-1 overflow-y-auto pr-1">
                  {results.map((item) => (
                    <button
                      key={item.symbol}
                      onClick={() => begin(item.symbol)}
                      className="group flex w-full items-center gap-3 rounded-xl border border-transparent px-2.5 py-2.5 text-left transition hover:border-white/[0.06] hover:bg-white/[0.03]"
                    >
                      <span className="grid h-9 w-9 place-items-center rounded-lg bg-white/[0.04] font-mono text-[10px] font-semibold text-mint-300">
                        {item.symbol.slice(0, 4)}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-semibold text-mist-100">{item.symbol}</span>
                        <span className="block truncate text-[11px] text-mist-500">{item.name}</span>
                      </span>
                      <span className="flex items-center gap-1 rounded-lg border border-white/10 px-2 py-1 text-[10px] font-medium text-mist-400 opacity-0 transition group-hover:opacity-100">
                        <Plus className="h-3 w-3" /> Add
                      </span>
                    </button>
                  ))}
                  {search.trim() && results.length === 0 && (
                    <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center">
                      <p className="text-xs text-mist-500">No cached matches. Try the raw symbol.</p>
                      <button onClick={() => begin(search)} className="btn-primary mt-3 h-8 px-3 py-0 text-xs">
                        Add {search.trim().toUpperCase()}
                      </button>
                    </div>
                  )}
                  {!search.trim() && (
                    <div className="rounded-xl border border-white/[0.06] bg-white/[0.015] p-4">
                      <p className="text-[11px] uppercase tracking-[0.16em] text-mist-500">What happens next</p>
                      <ul className="mt-2.5 space-y-1.5 text-xs text-mist-400">
                        <li>· Daily + intraday bars for the last 30 days</li>
                        <li>· Headlines scored with FinBERT sentiment</li>
                        <li>· PatchTST + ModernTCN + LightGBM ensemble forecast</li>
                      </ul>
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="relative p-5">
                <div className="grid gap-5 sm:grid-cols-[168px_1fr]">
                  <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-white/[0.06] bg-white/[0.015] py-6">
                    <SyncRing
                      progress={progress}
                      size={116}
                      tone={failed ? "rose" : ready ? "mint" : "mint"}
                    />
                    <div className="text-center">
                      <div className="num text-sm font-semibold text-mist-100">{symbol}</div>
                      <div
                        className={cn(
                          "mt-0.5 text-[10.5px] font-medium",
                          failed ? "text-rose-400" : ready ? "text-mint-400" : "text-mist-400",
                        )}
                      >
                        {ready ? "Fully synced" : failed ? "Sync failed" : stageLabel(status?.stage)}
                      </div>
                    </div>
                    {!ready && !failed && (
                      <div className="flex gap-1">
                        {[0, 1, 2, 3].map((bar) => (
                          <motion.span
                            key={bar}
                            className="w-1 rounded-full bg-mint-400/60"
                            animate={{ height: [6, 14, 6], opacity: [0.35, 1, 0.35] }}
                            transition={{ duration: 1.1, repeat: Infinity, delay: bar * 0.12 }}
                          />
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="min-w-0">
                    {ready ? (
                      <div className="flex h-full flex-col justify-center">
                        <div className="flex items-center gap-2 text-mint-400">
                          <span className="grid h-6 w-6 place-items-center rounded-full bg-mint-400/15">
                            <Check className="h-3.5 w-3.5" />
                          </span>
                          <span className="text-sm font-semibold">Ready to research</span>
                        </div>
                        <p className="mt-1.5 text-xs text-mist-400">
                          {prediction
                            ? `5-day ensemble expects ${fmtPct(prediction.expected_return * 100)} with ${Math.round(
                                prediction.confidence * 100,
                              )}% confidence.`
                            : "Forecasts are cached and the ticker is on your watchlist."}
                        </p>
                        <div className="mt-4 flex gap-2">
                          <button
                            onClick={() => {
                              closeAdd();
                              navigate(`/ticker/${symbol}`);
                            }}
                            className="btn-primary h-9 px-3.5 py-0 text-xs"
                          >
                            Open {symbol} <ArrowRight className="h-3.5 w-3.5" />
                          </button>
                          <button onClick={closeAdd} className="btn-ghost h-9 px-3.5 py-0 text-xs">
                            Done
                          </button>
                        </div>
                      </div>
                    ) : failed ? (
                      <div className="flex h-full flex-col justify-center">
                        <p className="text-sm font-semibold text-rose-400">Could not finish the sync</p>
                        <p className="mt-1 text-xs text-mist-400">
                          {status?.message || "A data source timed out. Retry to resume from the last stage."}
                        </p>
                        <button
                          onClick={() => {
                            api.post(`/api/tickers/${symbol}/sync`).catch(() => {});
                            toast.message("Retrying sync...");
                          }}
                          className="btn-ghost mt-4 h-9 w-fit px-3.5 py-0 text-xs"
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> Retry
                        </button>
                      </div>
                    ) : (
                      <SyncStageList stage={status?.stage} progress={progress} compact />
                    )}
                  </div>
                </div>

                {!ready && !failed && (
                  <div className="mt-4 flex items-center justify-between rounded-xl border border-white/[0.06] bg-ink-950/40 px-3.5 py-2.5">
                    <p className="text-[11px] text-mist-500">
                      This runs in the background - you can keep browsing.
                    </p>
                    <button onClick={closeAdd} className="text-[11px] font-semibold text-mint-300 hover:text-mint-400">
                      Minimize
                    </button>
                  </div>
                )}
              </div>
            )}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
