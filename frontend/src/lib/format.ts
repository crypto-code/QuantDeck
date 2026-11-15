import { formatDistanceToNowStrict, parseISO } from "date-fns";

export function fmtPrice(value?: number | null, digits?: number): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const d = digits ?? (abs >= 1000 ? 2 : abs >= 1 ? 2 : 4);
  return value.toLocaleString("en-US", {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
}

export function fmtPct(value?: number | null, digits = 2): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

export function fmtSigned(value?: number | null, digits = 2): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${fmtPrice(value, digits)}`;
}

export function fmtCompact(value?: number | null): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${(value / 1e12).toFixed(2)}T`;
  if (abs >= 1e9) return `${(value / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${(value / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
  return value.toFixed(0);
}

export function fmtPctValue(value?: number | null, digits = 1): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function changeColor(value?: number | null): string {
  if (value === undefined || value === null || value === 0) return "text-mist-300";
  return value > 0 ? "text-mint-400" : "text-rose-400";
}

export function changeBg(value?: number | null): string {
  if (value === undefined || value === null || value === 0) return "bg-white/[0.04] text-mist-300";
  return value > 0
    ? "bg-mint-400/10 text-mint-400 border-mint-400/20"
    : "bg-rose-400/10 text-rose-400 border-rose-400/20";
}

export function timeAgo(value?: string | null): string {
  if (!value) return "—";
  try {
    return formatDistanceToNowStrict(parseISO(value), { addSuffix: true });
  } catch {
    return "—";
  }
}

export function fmtDate(value?: string | null, opts: Intl.DateTimeFormatOptions = {}): string {
  if (!value) return "—";
  try {
    const date = value.length <= 10 ? new Date(`${value}T00:00:00`) : parseISO(value);
    return date.toLocaleDateString("en-US", { month: "short", day: "numeric", ...opts });
  } catch {
    return "—";
  }
}

export function fmtDateTime(value?: string | null): string {
  if (!value) return "—";
  try {
    return parseISO(value).toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return "—";
  }
}

export function titleCase(value?: string | null): string {
  if (!value) return "";
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export function featureLabel(name: string): string {
  const map: Record<string, string> = {
    ret_1: "1D return",
    ret_5: "1W return",
    ret_20: "1M return",
    rsi_14: "RSI (14)",
    macd_norm: "MACD",
    macd_signal_norm: "MACD signal",
    macd_hist_norm: "MACD histogram",
    sma_20_ratio: "Distance to 20D SMA",
    sma_50_ratio: "Distance to 50D SMA",
    atr_pct: "ATR %",
    bb_pctb: "Bollinger %B",
    vol_20: "20D volatility",
    news_sent_ema_7: "News sentiment",
    news_pulse: "News pulse",
    log_ret_1: "Log return 1D",
    ema_26_ratio: "Distance to EMA 26",
    stoch_d: "Stochastic %D",
  };
  return map[name] ?? titleCase(name);
}
