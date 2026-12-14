import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Bar } from "@/lib/types";

function barTime(bar: Bar, intraday: boolean): Time {
  return intraday
    ? (Math.floor(new Date(bar.time).getTime() / 1000) as UTCTimestamp)
    : (bar.date as Time);
}

export function PriceChart({
  bars,
  intraday,
  loading,
  height = 360,
  livePrice,
}: {
  bars: Bar[];
  intraday: boolean;
  loading?: boolean;
  height?: number;
  livePrice?: number | null;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const chart = createChart(container, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#7C8CA3",
        fontFamily: "JetBrains Mono, monospace",
        fontSize: 10,
      },
      grid: {
        vertLines: { color: "rgba(255,255,255,0.035)" },
        horzLines: { color: "rgba(255,255,255,0.035)" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(94,242,192,0.35)", width: 1, labelBackgroundColor: "#121A25" },
        horzLine: { color: "rgba(94,242,192,0.35)", width: 1, labelBackgroundColor: "#121A25" },
      },
      rightPriceScale: {
        borderColor: "rgba(255,255,255,0.06)",
        scaleMargins: { top: 0.08, bottom: 0.22 },
      },
      timeScale: {
        borderColor: "rgba(255,255,255,0.06)",
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 4,
        barSpacing: 6,
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true },
      handleScale: { mouseWheel: true, pinch: true },
    });

    const candles = chart.addCandlestickSeries({
      upColor: "#5EF2C0",
      downColor: "#FF6B81",
      borderUpColor: "#5EF2C0",
      borderDownColor: "#FF6B81",
      wickUpColor: "rgba(94,242,192,0.75)",
      wickDownColor: "rgba(255,107,129,0.75)",
      priceLineColor: "rgba(94,242,192,0.4)",
    });

    const volume = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });

    chartRef.current = chart;
    candleRef.current = candles;
    volumeRef.current = volume;

    const observer = new ResizeObserver(() => {
      chart.applyOptions({ width: container.clientWidth });
    });
    observer.observe(container);

    return () => {
      observer.disconnect();
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
    };
  }, [height]);

  useEffect(() => {
    if (!candleRef.current || !volumeRef.current) return;
    const toTime = (bar: Bar) => barTime(bar, intraday);

    const candles = bars
      .filter((bar) => bar.close)
      .map((bar) => ({
        time: toTime(bar),
        open: bar.open,
        high: bar.high,
        low: bar.low,
        close: bar.close,
      }));

    const volumes = bars
      .filter((bar) => bar.close)
      .map((bar) => ({
        time: toTime(bar),
        value: bar.volume,
        color: bar.close >= bar.open ? "rgba(94,242,192,0.18)" : "rgba(255,107,129,0.18)",
      }));

    candleRef.current.setData(candles);
    volumeRef.current.setData(volumes);
    chartRef.current?.timeScale().fitContent();
  }, [bars, intraday]);

  useEffect(() => {
    if (!livePrice || !candleRef.current || bars.length === 0) return;
    const last = [...bars].reverse().find((bar) => bar.close);
    if (!last) return;
    if (!intraday && last.date !== new Date().toISOString().slice(0, 10)) return;
    const time = barTime(last, intraday);
    try {
      candleRef.current.update({
        time,
        open: last.open,
        high: Math.max(last.high, livePrice),
        low: Math.min(last.low, livePrice),
        close: livePrice,
      });
    } catch {
      /* chart may not be ready for an update yet */
    }
  }, [livePrice, bars, intraday]);

  return (
    <div className="relative">
      <div ref={containerRef} className="w-full" style={{ height }} />
      {loading && (
        <div className="absolute inset-0 grid place-items-center rounded-xl bg-ink-950/40 backdrop-blur-[2px]">
          <div className="flex items-center gap-2 text-[11px] text-mist-400">
            <span className="h-3 w-3 animate-spin rounded-full border-2 border-white/15 border-t-mint-400" />
            Loading candles...
          </div>
        </div>
      )}
      {!loading && bars.length === 0 && (
        <div className="absolute inset-0 grid place-items-center">
          <p className="text-[11px] text-mist-500">No bars for this timeframe yet.</p>
        </div>
      )}
    </div>
  );
}
