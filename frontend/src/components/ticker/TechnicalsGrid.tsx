import { ArrowUpRight, Gauge, TrendingDown, TrendingUp } from "lucide-react";
import { useTechnicals } from "@/api/queries";
import { fmtPct, fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";

function Tile({
  label,
  value,
  sub,
  tone = "neutral",
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "mint" | "rose" | "amber" | "neutral";
}) {
  return (
    <div className="rounded-xl border border-white/[0.05] bg-white/[0.015] px-3 py-2.5">
      <div className="text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{label}</div>
      <div
        className={cn(
          "num mt-1 text-[13px] font-semibold",
          tone === "mint"
            ? "text-mint-400"
            : tone === "rose"
              ? "text-rose-400"
              : tone === "amber"
                ? "text-amber-400"
                : "text-mist-100",
        )}
      >
        {value}
      </div>
      {sub && <div className="mt-0.5 truncate text-[9.5px] text-mist-500">{sub}</div>}
    </div>
  );
}

export function TechnicalsGrid({ symbol }: { symbol: string }) {
  const { data, isLoading } = useTechnicals(symbol);
  const technicals = data?.technicals as Record<string, number | string | boolean | null> | undefined;

  if (isLoading || !technicals) {
    return (
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {Array.from({ length: 8 }).map((_, index) => (
          <div key={index} className="h-16 animate-pulse rounded-xl bg-white/[0.03]" />
        ))}
      </div>
    );
  }

  const close = Number(technicals.close || 0);
  const rsi = Number(technicals.rsi_14 || 50);
  const macdHist = Number(technicals.macd_hist || 0);
  const sma20 = Number(technicals.sma_20 || 0);
  const sma50 = Number(technicals.sma_50 || 0);
  const sma200 = Number(technicals.sma_200 || 0);
  const atrPct = Number(technicals.atr_pct || 0);
  const trend = String(technicals.trend || "—");
  const fromHigh = Number(technicals.pct_from_high || 0);
  const fromLow = Number(technicals.pct_from_low || 0);
  const volumeZ = Number(technicals.volume_z || 0);

  const dist = (sma: number) => (close && sma ? ((close / sma - 1) * 100) : null);

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      <Tile
        label="RSI (14)"
        value={rsi.toFixed(1)}
        sub={rsi > 70 ? "Overbought" : rsi < 30 ? "Oversold" : "Neutral zone"}
        tone={rsi > 70 ? "rose" : rsi < 30 ? "mint" : "neutral"}
      />
      <Tile
        label="MACD hist."
        value={macdHist > 0 ? `+${macdHist.toFixed(3)}` : macdHist.toFixed(3)}
        sub={macdHist > 0 ? "Bullish momentum" : "Bearish momentum"}
        tone={macdHist > 0 ? "mint" : "rose"}
      />
      <Tile
        label="Trend"
        value={trend.toUpperCase()}
        sub={
          technicals.golden_cross
            ? "Golden cross"
            : technicals.death_cross
              ? "Death cross"
              : `SMA50 ${dist(sma50)?.toFixed(1) ?? "—"}% away`
        }
        tone={trend === "up" ? "mint" : trend === "down" ? "rose" : "neutral"}
      />
      <Tile
        label="ATR (14)"
        value={`${atrPct.toFixed(2)}%`}
        sub="Daily range volatility"
        tone={atrPct > 4 ? "amber" : "neutral"}
      />
      <Tile
        label="vs SMA 20"
        value={dist(sma20) !== null ? fmtPct(dist(sma20)!) : "—"}
        sub={sma20 ? `$${fmtPrice(sma20)}` : "—"}
        tone={(dist(sma20) ?? 0) >= 0 ? "mint" : "rose"}
      />
      <Tile
        label="vs SMA 200"
        value={dist(sma200) !== null ? fmtPct(dist(sma200)!) : "—"}
        sub={sma200 ? `$${fmtPrice(sma200)}` : "—"}
        tone={(dist(sma200) ?? 0) >= 0 ? "mint" : "rose"}
      />
      <Tile
        label="52W range"
        value={fmtPct(fromHigh)}
        sub={`${fmtPct(fromLow)} above low`}
        tone={fromHigh > -5 ? "mint" : fromHigh < -25 ? "rose" : "amber"}
      />
      <Tile
        label="Volume z-score"
        value={volumeZ > 0 ? `+${volumeZ.toFixed(2)}` : volumeZ.toFixed(2)}
        sub={Math.abs(volumeZ) > 2 ? "Unusual activity" : "Normal activity"}
        tone={Math.abs(volumeZ) > 2 ? "amber" : "neutral"}
      />
    </div>
  );
}

export function TechnicalsHeader({ trend }: { trend?: string }) {
  return (
    <div className="flex items-center gap-2">
      {trend === "up" ? (
        <TrendingUp className="h-4 w-4 text-mint-400" />
      ) : trend === "down" ? (
        <TrendingDown className="h-4 w-4 text-rose-400" />
      ) : (
        <Gauge className="h-4 w-4 text-mist-400" />
      )}
      <span className="font-display text-[13px] font-semibold text-mist-100">Technicals</span>
      <ArrowUpRight className="h-3 w-3 text-mist-500" />
    </div>
  );
}
