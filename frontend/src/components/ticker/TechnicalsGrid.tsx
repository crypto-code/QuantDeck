import { ArrowUpRight, Gauge, TrendingDown, TrendingUp } from "lucide-react";
import { useTechnicals } from "@/api/queries";
import { fmtPct, fmtPrice } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";
import { describeRsi } from "@/lib/glossary";

function Tile({
  label,
  value,
  sub,
  tone = "neutral",
  info,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "mint" | "rose" | "amber" | "neutral";
  info?: InfoTipProps;
}) {
  return (
    <div className="rounded-xl border border-white/[0.05] bg-white/[0.015] px-3 py-2.5">
      <div className="flex items-center justify-between gap-1">
        <span className="min-w-0 truncate text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{label}</span>
        {info && <InfoTip size={11} {...info} />}
      </div>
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

export function TechnicalsGrid({ symbol, enabled = true }: { symbol: string; enabled?: boolean }) {
  const { data, isLoading, isError } = useTechnicals(symbol, enabled);

  if (!enabled || isError) {
    return (
      <p className="py-6 text-center text-xs text-mist-500">
        {enabled ? "No price history available for technicals." : "Technicals appear once this ticker finishes syncing."}
      </p>
    );
  }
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
  const trend = String(technicals.trend || "-");
  const fromHigh = Number(technicals.pct_from_high || 0);
  const fromLow = Number(technicals.pct_from_low || 0);
  const volumeZ = Number(technicals.volume_z || 0);

  const dist = (sma: number) => (close && sma ? ((close / sma - 1) * 100) : null);
  const d20 = dist(sma20);
  const d200 = dist(sma200);
  const smaRead = (d: number | null, days: number) =>
    d == null
      ? undefined
      : `Price is ${Math.abs(d).toFixed(1)}% ${d >= 0 ? "above" : "below"} its ${days}-day average${
          Math.abs(d) > (days >= 200 ? 20 : 8) ? ", which is stretched for this window." : "."
        }`;

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      <Tile
        label="RSI (14)"
        value={rsi.toFixed(1)}
        sub={rsi > 70 ? "Overbought" : rsi < 30 ? "Oversold" : "Neutral zone"}
        tone={rsi > 70 ? "rose" : rsi < 30 ? "mint" : "neutral"}
        info={{ term: "rsi", current: describeRsi(rsi) }}
      />
      <Tile
        label="MACD hist."
        value={macdHist > 0 ? `+${macdHist.toFixed(3)}` : macdHist.toFixed(3)}
        sub={macdHist > 0 ? "Bullish momentum" : "Bearish momentum"}
        tone={macdHist > 0 ? "mint" : "rose"}
        info={{
          term: "macd",
          current: `Histogram is ${macdHist >= 0 ? "positive" : "negative"}: short-term momentum is ${
            macdHist >= 0 ? "above" : "below"
          } its signal line.`,
        }}
      />
      <Tile
        label="Trend"
        value={trend.toUpperCase()}
        sub={
          technicals.golden_cross
            ? "Golden cross"
            : technicals.death_cross
              ? "Death cross"
              : `SMA50 ${dist(sma50)?.toFixed(1) ?? "-"}% away`
        }
        tone={trend === "up" ? "mint" : trend === "down" ? "rose" : "neutral"}
        info={{
          term: "trend",
          current: technicals.golden_cross
            ? "Golden cross: the 50-day average recently crossed above the 200-day, a classic long-term bullish signal."
            : technicals.death_cross
              ? "Death cross: the 50-day average recently crossed below the 200-day, a classic long-term bearish signal."
              : undefined,
        }}
      />
      <Tile
        label="ATR (14)"
        value={`${atrPct.toFixed(2)}%`}
        sub="Daily range volatility"
        tone={atrPct > 4 ? "amber" : "neutral"}
        info={{
          term: "atr",
          current: `A typical day moves about ${atrPct.toFixed(2)}% (${
            atrPct > 4 ? "high volatility" : atrPct > 2 ? "moderate volatility" : "low volatility"
          }).`,
        }}
      />
      <Tile
        label="vs SMA 20"
        value={dist(sma20) !== null ? fmtPct(dist(sma20)!) : "-"}
        sub={sma20 ? `$${fmtPrice(sma20)}` : "-"}
        tone={(dist(sma20) ?? 0) >= 0 ? "mint" : "rose"}
        info={{ term: "sma", current: smaRead(d20, 20) }}
      />
      <Tile
        label="vs SMA 200"
        value={dist(sma200) !== null ? fmtPct(dist(sma200)!) : "-"}
        sub={sma200 ? `$${fmtPrice(sma200)}` : "-"}
        tone={(dist(sma200) ?? 0) >= 0 ? "mint" : "rose"}
        info={{
          term: "sma",
          current:
            d200 == null
              ? undefined
              : `${smaRead(d200, 200)} ${d200 >= 0 ? "Long-term uptrend." : "Long-term downtrend."}`,
        }}
      />
      <Tile
        label="52W range"
        value={fmtPct(fromHigh)}
        sub={`${fmtPct(fromLow)} above low`}
        tone={fromHigh > -5 ? "mint" : fromHigh < -25 ? "rose" : "amber"}
        info={{
          term: "range_52w",
          current: `${Math.abs(fromHigh).toFixed(1)}% below the 52-week high and ${fromLow.toFixed(1)}% above the low${
            fromHigh > -5 ? ": trading near the highs." : fromHigh < -25 ? ": deep below the highs." : "."
          }`,
        }}
      />
      <Tile
        label="Volume z-score"
        value={volumeZ > 0 ? `+${volumeZ.toFixed(2)}` : volumeZ.toFixed(2)}
        sub={Math.abs(volumeZ) > 2 ? "Unusual activity" : "Normal activity"}
        tone={Math.abs(volumeZ) > 2 ? "amber" : "neutral"}
        info={{
          term: "volume_z",
          current: `${volumeZ >= 0 ? "+" : ""}${volumeZ.toFixed(2)}: volume is ${
            Math.abs(volumeZ) > 2 ? "unusually " : ""
          }${volumeZ >= 0 ? "above" : "below"} its recent average.`,
        }}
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
