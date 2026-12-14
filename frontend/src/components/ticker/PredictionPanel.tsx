import { useMemo, useState } from "react";
import { motion } from "framer-motion";
import { ArrowDownRight, ArrowUpRight, BrainCircuit, Minus, RefreshCw } from "lucide-react";
import { usePredictions, usePredictionHistory } from "@/api/queries";
import { SyncRing } from "@/components/sync/SyncRing";
import { fmtDateTime, fmtPct, fmtPrice, featureLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import { describeIc } from "@/lib/glossary";
import type { Prediction, PredictionHistoryPoint } from "@/lib/types";

const MODEL_LABELS: Record<string, string> = {
  patchtst: "PatchTST",
  moderntcn: "ModernTCN",
  ridge: "Ridge",
  lightgbm: "LightGBM",
  histgb: "HistGB",
  extratrees: "ExtraTrees",
  chronos: "Chronos-2",
};

const HORIZONS = [
  { days: 1, label: "1D" },
  { days: 5, label: "5D" },
  { days: 10, label: "10D" },
];

function QuantileBar({ prediction }: { prediction: Prediction }) {
  const q10 = (prediction.quantiles?.q10 ?? prediction.expected_return) * 100;
  const q90 = (prediction.quantiles?.q90 ?? prediction.expected_return) * 100;
  const mid = prediction.expected_return * 100;
  const low = Math.min(q10, 0, mid);
  const high = Math.max(q90, 0, mid);
  const span = high - low || 1;
  const position = (value: number) => ((value - low) / span) * 100;

  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between text-[10px] text-mist-500">
        <span>10th pct</span>
        <span>Median</span>
        <span>90th pct</span>
      </div>
      <div className="relative h-2.5 rounded-full bg-white/[0.05]">
        <div
          className="absolute inset-y-0 rounded-full bg-gradient-to-r from-rose-400/40 via-mint-400/40 to-mint-400/60"
          style={{ left: `${Math.max(0, position(q10))}%`, width: `${Math.max(4, position(q90) - position(q10))}%` }}
        />
        <div
          className="absolute w-0.5 rounded-full bg-mist-100"
          style={{ left: `${position(mid)}%`, height: "18px", top: "-4px" }}
        />
        <div
          className="absolute top-1/2 h-1 w-1 -translate-y-1/2 rounded-full bg-ink-950 ring-2 ring-mist-100"
          style={{ left: `calc(${position(0)}% - 2px)` }}
        />
      </div>
      <div className="mt-1 flex justify-between text-[10px] num text-mist-500">
        <span>{fmtPct(q10)}</span>
        <span className="text-mist-200">{fmtPct(mid)}</span>
        <span>{fmtPct(q90)}</span>
      </div>
    </div>
  );
}

// Feature block prefixes for attribution grouping
const FEATURE_BLOCKS: Array<{ label: string; prefixes: string[]; color: string }> = [
  { label: "Price/Tech", prefixes: ["ret_", "sma_", "ema_", "rsi", "macd", "bb_", "atr", "stoch", "vol_", "obv", "range", "dist_", "beta", "spy_", "adx", "roc", "log_ret", "gap", "cal_"], color: "#60a5fa" },
  { label: "News/Sent.", prefixes: ["news_", "ev_"], color: "#a78bfa" },
  { label: "Macro", prefixes: ["macro_"], color: "#fb923c" },
  { label: "Fundamentals", prefixes: ["fund_"], color: "#34d399" },
  { label: "Earnings", prefixes: ["earn_"], color: "#fbbf24" },
  { label: "Sector", prefixes: ["sect_"], color: "#f472b6" },
];

function getBlock(feature: string): number {
  for (let i = 0; i < FEATURE_BLOCKS.length; i++) {
    if (FEATURE_BLOCKS[i].prefixes.some((p) => feature.startsWith(p))) return i;
  }
  return 0;
}

function AttributionBar({ drivers }: { drivers: Prediction["drivers"] }) {
  const totals = useMemo(() => {
    const sums = new Array(FEATURE_BLOCKS.length).fill(0);
    for (const d of drivers) {
      sums[getBlock(d.feature)] += Math.abs(d.impact);
    }
    return sums;
  }, [drivers]);
  const grand = totals.reduce((a, b) => a + b, 0) || 1;
  return (
    <div>
      <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
        Attribution by signal block
      </p>
      <div className="flex h-3 w-full overflow-hidden rounded-full">
        {FEATURE_BLOCKS.map((block, i) => (
          <div
            key={block.label}
            style={{ width: `${(totals[i] / grand) * 100}%`, background: block.color }}
            title={`${block.label}: ${((totals[i] / grand) * 100).toFixed(1)}%`}
          />
        ))}
      </div>
      <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
        {FEATURE_BLOCKS.map((block, i) =>
          totals[i] > 0 ? (
            <span key={block.label} className="flex items-center gap-1 text-[9px] text-mist-500">
              <span className="inline-block h-2 w-2 rounded-sm" style={{ background: block.color }} />
              {block.label} {((totals[i] / grand) * 100).toFixed(0)}%
            </span>
          ) : null
        )}
      </div>
    </div>
  );
}

function AccuracySparkline({ history }: { history: PredictionHistoryPoint[] }) {
  const realized = history.filter((h) => h.realized_return !== null);
  if (realized.length < 3) return null;
  const hits = realized.filter(
    (h) => Math.sign(h.expected_return) === Math.sign(h.realized_return!)
  ).length;
  const hitRate = hits / realized.length;
  const pts = realized.slice(0, 10).reverse();
  const w = 60;
  const h = 16;
  const points = pts.map((p, i) => {
    const x = (i / (pts.length - 1)) * w;
    const correct = Math.sign(p.expected_return) === Math.sign(p.realized_return!);
    return { x, correct };
  });
  return (
    <div className="flex items-center gap-2" title={`${realized.length} realized predictions, ${(hitRate * 100).toFixed(0)}% directionally correct`}>
      <svg width={w} height={h} className="shrink-0">
        {points.map((pt, i) => (
          <circle key={i} cx={pt.x} cy={h / 2} r={3} fill={pt.correct ? "#34d399" : "#f87171"} opacity={0.9} />
        ))}
      </svg>
      <span className={cn("num text-[10px] font-semibold", hitRate >= 0.55 ? "text-mint-400" : hitRate >= 0.45 ? "text-mist-300" : "text-rose-400")}>
        {(hitRate * 100).toFixed(0)}% hit rate
      </span>
      <span className="text-[9px] text-mist-600">({realized.length} realized)</span>
    </div>
  );
}

export function PredictionPanel({ symbol, enabled }: { symbol: string; enabled: boolean }) {
  const [days, setDays] = useState(5);
  const { data, isLoading, isFetching, refetch } = usePredictions(symbol, enabled);
  const { data: histData } = usePredictionHistory(symbol, days, enabled);
  const prediction = data?.items?.[String(days)];

  const modelRows = useMemo(() => {
    if (!prediction) return [];
    return Object.entries(prediction.models ?? {})
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
      .map(([key, value]) => ({
        key,
        label: MODEL_LABELS[key] ?? key,
        value,
        weight: prediction.weights?.[key] ?? 0,
      }));
  }, [prediction]);

  const maxImpact = Math.max(
    ...(prediction?.drivers ?? []).map((driver) => Math.abs(driver.impact)),
    0.0001,
  );

  const up = (prediction?.expected_return ?? 0) > 0;
  const flat = prediction?.direction === "neutral";
  const returnPct = (prediction?.expected_return ?? 0) * 100;
  const validation = prediction?.ensemble?.validation;
  const test = prediction?.ensemble?.test;
  const hasEnsemble = Boolean(prediction?.ensemble);
  const q10 = prediction ? (prediction.quantiles?.q10 ?? prediction.expected_return) * 100 : 0;
  const q90 = prediction ? (prediction.quantiles?.q90 ?? prediction.expected_return) * 100 : 0;
  const rangeRead = !prediction
    ? undefined
    : q10 < 0 && q90 > 0
      ? `Range ${fmtPct(q10)} to ${fmtPct(q90)} straddles zero, so the direction is uncertain.`
      : `Range ${fmtPct(q10)} to ${fmtPct(q90)} sits entirely ${q10 >= 0 ? "above" : "below"} zero.`;

  return (
    <div className="panel overflow-hidden">
      <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-lg border border-sky-400/20 bg-sky-400/10 text-sky-400">
            <BrainCircuit className="h-3.5 w-3.5" />
          </span>
          <div>
            <h3 className="flex items-center gap-1.5 font-display text-[13px] font-semibold text-mist-100">
              Forecast ensemble
              <InfoTip
                term="forecast"
                current={
                  prediction
                    ? `${fmtPct(returnPct)} expected over ${days} session${days === 1 ? "" : "s"}. ${rangeRead ?? ""}`
                    : undefined
                }
              />
            </h3>
            <p className="text-[10px] text-mist-500">
              {prediction?.model_version ? prediction.model_version : "Multi-model blend"}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
        <InfoTip term="horizon" size={11} />
        <div className="flex gap-0.5 rounded-lg border border-white/[0.07] p-0.5">
          {HORIZONS.map((horizon) => (
            <button
              key={horizon.days}
              onClick={() => setDays(horizon.days)}
              className={cn(
                "rounded-md px-2 py-1 text-[10px] font-semibold transition",
                days === horizon.days ? "bg-white/[0.08] text-mist-100" : "text-mist-500 hover:text-mist-300",
              )}
            >
              {horizon.label}
            </button>
          ))}
        </div>
        </div>
      </div>

      <div className="p-4">
        {!enabled ? (
          <div className="flex flex-col items-center py-8 text-center">
            <RefreshCw className="h-5 w-5 animate-spin text-mint-400/60" />
            <p className="mt-3 text-xs font-medium text-mist-300">Warming up the models</p>
            <p className="mt-1 text-[11px] text-mist-500">
              Forecasts appear automatically when the sync reaches the prediction stage.
            </p>
          </div>
        ) : isLoading || !prediction ? (
          <div className="space-y-3 py-2">
            <div className="h-10 w-1/2 animate-pulse rounded-lg bg-white/[0.05]" />
            <div className="h-3 w-2/3 animate-pulse rounded bg-white/[0.04]" />
            <div className="h-2.5 w-full animate-pulse rounded bg-white/[0.04]" />
            <div className="h-16 w-full animate-pulse rounded-lg bg-white/[0.03]" />
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <span
                    className={cn(
                      "grid h-8 w-8 place-items-center rounded-xl",
                      flat
                        ? "bg-white/[0.05] text-mist-300"
                        : up
                          ? "bg-mint-400/10 text-mint-400"
                          : "bg-rose-400/10 text-rose-400",
                    )}
                  >
                    {flat ? (
                      <Minus className="h-4 w-4" />
                    ) : up ? (
                      <ArrowUpRight className="h-4 w-4" />
                    ) : (
                      <ArrowDownRight className="h-4 w-4" />
                    )}
                  </span>
                  <div>
                    <div
                      className={cn(
                        "num text-2xl font-semibold tracking-tight",
                        flat ? "text-mist-200" : up ? "text-mint-400" : "text-rose-400",
                      )}
                    >
                      {fmtPct(returnPct)}
                    </div>
                    <div className="text-[10px] text-mist-500">
                      expected over {days} session{days === 1 ? "" : "s"} · target{" "}
                      <span className="num text-mist-300">${fmtPrice(prediction.expected_price)}</span>
                    </div>
                  </div>
                </div>
              </div>
              <div className="flex flex-col items-center">
                <SyncRing progress={prediction.confidence * 100} size={54} stroke={4} />
                <span className="mt-1 flex items-center gap-1 text-[9px] uppercase tracking-wider text-mist-500">
                  conf.
                  <InfoTip
                    term="confidence"
                    size={10}
                    current={`${Math.round(prediction.confidence * 100)}%: ${
                      prediction.confidence >= 0.66
                        ? "relatively high agreement for this forecast."
                        : prediction.confidence >= 0.45
                          ? "moderate conviction."
                          : "low conviction; treat the direction as tentative."
                    }`}
                  />
                </span>
              </div>
            </div>

            <p className="text-[11px] leading-relaxed text-mist-400">
              The ensemble expects {symbol} to {flat ? "trade roughly flat" : up ? "rise" : "fall"}{" "}
              <span className={cn("num font-semibold", flat ? "text-mist-200" : up ? "text-mint-300" : "text-rose-300")}>
                {Math.abs(returnPct).toFixed(2)}%
              </span>{" "}
              over the next {days} session{days === 1 ? "" : "s"}, with a target near{" "}
              <span className="num text-mist-200">${fmtPrice(prediction.expected_price)}</span>.
            </p>

            {prediction.fallback && (
              <div className="rounded-lg border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-[10px] leading-relaxed text-amber-200/90">
                Trained models are not available for this horizon yet, so this is a statistical baseline.
                Train the {days}D models from the Models page for a full ensemble forecast.
              </div>
            )}

            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
                  80% likely range
                </p>
                <span className="flex items-center gap-1 text-[9.5px] text-mist-500">
                  model error band
                  <InfoTip term="forecast_interval" size={11} current={rangeRead} />
                </span>
              </div>
              <QuantileBar prediction={prediction} />
            </div>

            {modelRows.length > 0 && (
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
                    Model blend
                  </p>
                  <span className="flex items-center gap-1 text-[9.5px] text-mist-500">
                    weight · call
                    <InfoTip
                      term="model_blend"
                      size={11}
                      current={(() => {
                        const ups = modelRows.filter((r) => r.value > 0).length;
                        return `${ups} of ${modelRows.length} models expect a rise${
                          ups === 0 || ups === modelRows.length ? ": the models agree on direction." : "."
                        }`;
                      })()}
                    />
                  </span>
                </div>
                <div className="space-y-1.5">
                  {modelRows.map((row) => (
                    <div key={row.key} className="flex items-center gap-2">
                      <span className="w-[72px] shrink-0 text-[10.5px] text-mist-400">{row.label}</span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.05]">
                        <motion.div
                          initial={{ width: 0 }}
                          animate={{ width: `${Math.min(100, row.weight * 100)}%` }}
                          transition={{ duration: 0.5 }}
                          className="h-full rounded-full bg-gradient-to-r from-sky-400/60 to-mint-400/80"
                        />
                      </div>
                      <span
                        className={cn(
                          "num w-14 text-right text-[10.5px]",
                          row.value >= 0 ? "text-mint-400/90" : "text-rose-400/90",
                        )}
                      >
                        {fmtPct(row.value * 100)}
                      </span>
                      <span className="num w-9 text-right text-[9.5px] text-mist-500">
                        {Math.round(row.weight * 100)}%
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {(prediction.drivers ?? []).length > 0 && (
              <div className="space-y-3">
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
                      Key drivers
                    </p>
                    <InfoTip term="drivers" size={11} />
                  </div>
                  <div className="space-y-1.5">
                    {prediction.drivers.slice(0, 7).map((driver) => {
                      const positive = driver.impact >= 0;
                      const width = Math.max(6, (Math.abs(driver.impact) / maxImpact) * 100);
                      const hasValue = driver.value !== undefined && driver.value !== null;
                      return (
                        <div key={driver.feature} className="flex items-center gap-2">
                          <span className="w-[108px] shrink-0 truncate text-[10.5px] text-mist-400">
                            {featureLabel(driver.feature)}
                          </span>
                          {hasValue && (
                            <span className="shrink-0 rounded bg-white/[0.05] px-1 py-0.5 text-[8.5px] num text-mist-500">
                              {typeof driver.value === "number" ? driver.value.toFixed(2) : String(driver.value)}
                            </span>
                          )}
                          <div className="flex h-1.5 flex-1 items-center rounded-full bg-white/[0.04]">
                            <div
                              className={cn(
                                "h-full rounded-full",
                                positive ? "bg-mint-400/70" : "bg-rose-400/70",
                              )}
                              style={{ width: `${width}%` }}
                            />
                          </div>
                          <span className="num w-14 text-right text-[9.5px] text-mist-500">
                            {positive ? "+" : ""}
                            {driver.impact.toFixed(4)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
                <AttributionBar drivers={prediction.drivers} />
              </div>
            )}

            {histData?.history && histData.history.length > 2 && (
              <div className="border-t border-white/[0.05] pt-2.5">
                <div className="mb-1.5 flex items-center justify-between">
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
                    Realized accuracy
                  </p>
                </div>
                <AccuracySparkline history={histData.history} />
              </div>
            )}

            {hasEnsemble && (
              <div className="grid grid-cols-2 gap-2 rounded-lg border border-white/[0.06] bg-white/[0.015] px-3 py-2">
                <div>
                  <div className="flex items-center gap-1 text-[8.5px] uppercase tracking-wider text-mist-500">
                    Validation IC
                    <InfoTip term="val_ic" size={10} current={describeIc(validation?.ic)} />
                  </div>
                  <div className="num text-[11px] font-semibold text-mist-200">
                    {validation?.ic !== undefined ? validation.ic.toFixed(4) : "-"}
                  </div>
                </div>
                <div>
                  <div className="flex items-center gap-1 text-[8.5px] uppercase tracking-wider text-mist-500">
                    Holdout IC
                    <InfoTip term="test_ic" size={10} current={describeIc(test?.ic)} />
                  </div>
                  <div
                    className={cn(
                      "num text-[11px] font-semibold",
                      (test?.ic ?? 0) >= 0 ? "text-mint-300" : "text-rose-300",
                    )}
                  >
                    {test?.ic !== undefined ? test.ic.toFixed(4) : "-"}
                  </div>
                </div>
                <div className="col-span-2 text-[9px] leading-relaxed text-mist-600">
                  Selected by {prediction.ensemble?.selection ?? "validation"} · best torch:{" "}
                  {prediction.ensemble?.preferred_torch ?? "-"} · hit rate{" "}
                  {test?.hit !== undefined ? `${(test.hit * 100).toFixed(1)}%` : "-"}
                  <InfoTip
                    term="hit_rate"
                    size={10}
                    className="ml-1 align-middle"
                    current={
                      test?.hit !== undefined
                        ? `${(test.hit * 100).toFixed(1)}% of holdout calls had the right direction (50% = coin flip).`
                        : undefined
                    }
                  />
                </div>
                {(prediction.ensemble?.slices ?? []).length > 0 && (
                  <div className="col-span-2 flex flex-wrap gap-1 border-t border-white/[0.05] pt-1.5">
                    {(prediction.ensemble?.slices ?? []).map((slice) => (
                      <span
                        key={`${slice.from}-${slice.to}`}
                        className="chip px-1.5 py-0 text-[8.5px] text-mist-500"
                        title={`${slice.from} -> ${slice.to}`}
                      >
                        {slice.from.slice(0, 4)} ·{" "}
                        <span className={cn((slice.ic ?? 0) >= 0 ? "text-mint-400" : "text-rose-400")}>
                          IC {slice.ic !== undefined ? slice.ic.toFixed(2) : "-"}
                        </span>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.05] pt-2.5 text-[9.5px] text-mist-500">
              <span>
                as of {fmtDateTime(prediction.as_of)} · vol {fmtPct((prediction.volatility ?? 0) * 100)}
              </span>
              <div className="flex items-center gap-2">
                {prediction.cached && <span className="chip px-1.5 py-0 text-[9px]">cached</span>}
                <button
                  onClick={() => refetch()}
                  className="text-mist-500 transition hover:text-mint-300"
                  title="Refresh forecast"
                >
                  <RefreshCw className={cn("h-3 w-3", isFetching && "animate-spin")} />
                </button>
              </div>
            </div>
            <p className="text-[9px] leading-relaxed text-mist-600">
              {prediction.disclaimer || "Research output, not investment advice."}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
