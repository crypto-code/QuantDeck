import { motion } from "framer-motion";
import { CheckCircle2, Compass, Sparkles, TriangleAlert } from "lucide-react";
import { useInsights } from "@/api/queries";
import type { Insight } from "@/lib/types";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";

const COMPONENT_LABELS: Record<string, string> = {
  forecast: "Forecast",
  trend: "Trend",
  momentum: "Momentum",
  news: "News",
  technical: "Technicals",
};

export function StanceBadge({ stance }: { stance?: Insight["stance"] }) {
  const value = stance ?? "neutral";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider",
        value === "bullish" && "border-mint-400/30 bg-mint-400/10 text-mint-400",
        value === "bearish" && "border-rose-400/30 bg-rose-400/10 text-rose-400",
        value === "neutral" && "border-white/10 bg-white/[0.03] text-mist-300",
      )}
    >
      <Compass className="h-3 w-3" />
      {value}
    </span>
  );
}

export function InsightPanel({ symbol, enabled }: { symbol: string; enabled: boolean }) {
  const { data: insight, isLoading } = useInsights(symbol, enabled);

  if (!enabled || (isLoading && !insight)) {
    return (
      <div className="panel space-y-3 p-4">
        <div className="h-4 w-1/3 animate-pulse rounded bg-white/[0.05]" />
        <div className="h-3 w-2/3 animate-pulse rounded bg-white/[0.04]" />
        <div className="h-24 w-full animate-pulse rounded-xl bg-white/[0.03]" />
      </div>
    );
  }

  if (!insight?.available) {
    return (
      <div className="panel p-4">
        <h3 className="font-display text-[13px] font-semibold text-mist-100">Signal synthesis</h3>
        <p className="mt-2 text-[11px] text-mist-500">
          {insight?.error || "Not enough synced data for a composite read yet."}
        </p>
      </div>
    );
  }

  const score = insight.score ?? 0;
  const markerPosition = ((score + 1) / 2) * 100;

  return (
    <div className="panel overflow-hidden">
      <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-lg border border-mint-400/20 bg-mint-400/10 text-mint-300">
            <Sparkles className="h-3.5 w-3.5" />
          </span>
          <div>
            <h3 className="flex items-center gap-1.5 font-display text-[13px] font-semibold text-mist-100">
              Signal synthesis
              <InfoTip term="signal_synthesis" />
            </h3>
            <p className="text-[10px] text-mist-500">Composite of forecast, trend, momentum & news</p>
          </div>
        </div>
        <StanceBadge stance={insight.stance} />
      </div>

      <div className="space-y-4 p-4">
        <div>
          <div className="flex items-baseline justify-between">
            <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
              Composite score
              <InfoTip
                term="composite_score"
                size={11}
                current={`${score > 0 ? "+" : ""}${score.toFixed(3)} -> ${insight.stance ?? "neutral"} (bullish above +0.22, bearish below -0.22). Confidence ${Math.round(
                  (insight.confidence ?? 0) * 100,
                )}% reflects how many components agree.`}
              />
            </span>
            <span
              className={cn(
                "num text-lg font-semibold",
                score > 0.12 ? "text-mint-400" : score < -0.12 ? "text-rose-400" : "text-mist-200",
              )}
            >
              {score > 0 ? "+" : ""}
              {score.toFixed(3)}
            </span>
          </div>
          <div className="relative mt-2 h-2 rounded-full bg-gradient-to-r from-rose-400/30 via-white/[0.06] to-mint-400/30">
            <motion.span
              className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-ink-950 bg-mist-100"
              initial={{ left: "50%" }}
              animate={{ left: `${markerPosition}%` }}
              transition={{ type: "spring", stiffness: 80, damping: 16 }}
            />
          </div>
          <div className="mt-1 flex justify-between text-[9px] uppercase tracking-wider text-mist-500">
            <span>Bearish</span>
            <span>Confidence {Math.round((insight.confidence ?? 0) * 100)}%</span>
            <span>Bullish</span>
          </div>
        </div>

        {insight.components && (
          <div className="grid grid-cols-2 gap-x-4 gap-y-2">
            <div className="col-span-2 -mb-1 flex items-center justify-between text-[9px] uppercase tracking-wider text-mist-500">
              <span>Components (-1 to +1)</span>
              <InfoTip term="signal_components" size={10} />
            </div>
            {Object.entries(insight.components).map(([key, value]) => {
              const positive = value >= 0;
              return (
                <div key={key}>
                  <div className="flex items-center justify-between text-[10px]">
                    <span className="text-mist-400">{COMPONENT_LABELS[key] ?? key}</span>
                    <span className={cn("num", positive ? "text-mint-400/90" : "text-rose-400/90")}>
                      {value > 0 ? "+" : ""}
                      {value.toFixed(2)}
                    </span>
                  </div>
                  <div className="mt-1 h-1 overflow-hidden rounded-full bg-white/[0.05]">
                    <div
                      className={cn("h-full rounded-full", positive ? "bg-mint-400/70" : "bg-rose-400/70")}
                      style={{ width: `${Math.min(100, Math.abs(value) * 100)}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {(insight.thesis ?? []).length > 0 && (
          <div>
            <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
              Thesis
            </p>
            <ul className="space-y-1.5">
              {(insight.thesis ?? []).slice(0, 4).map((line) => (
                <li key={line} className="flex gap-2 text-[11px] leading-snug text-mist-300">
                  <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-mint-400/70" />
                  {line}
                </li>
              ))}
            </ul>
          </div>
        )}

        {(insight.risks ?? []).length > 0 && (
          <div>
            <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-mist-500">
              Risks
            </p>
            <ul className="space-y-1.5">
              {(insight.risks ?? []).slice(0, 3).map((line) => (
                <li key={line} className="flex gap-2 text-[11px] leading-snug text-mist-400">
                  <TriangleAlert className="mt-0.5 h-3 w-3 shrink-0 text-amber-400/70" />
                  {line}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
