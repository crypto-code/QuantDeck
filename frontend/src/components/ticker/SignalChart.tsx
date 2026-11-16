import { useMemo } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useSignals } from "@/api/queries";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";

function fmt2(v: number) {
  return v > 0 ? `+${v.toFixed(2)}` : v.toFixed(2);
}

export function SignalChart({ symbol, days = 90 }: { symbol: string; days?: number }) {
  const { data, isLoading } = useSignals(symbol);

  const rows = useMemo(() => {
    const items = data?.items ?? [];
    return items.slice(-days).map((row) => ({
      date:  row.date.slice(5),   // MM-DD
      sent:  parseFloat(row.sentiment_mean.toFixed(4)),
      pulse: parseFloat(row.news_pulse.toFixed(4)),
      count: row.news_count,
    }));
  }, [data, days]);

  if (isLoading) {
    return (
      <div className="panel animate-pulse p-4">
        <div className="mb-3 h-4 w-32 rounded bg-white/[0.04]" />
        <div className="h-28 rounded bg-white/[0.04]" />
      </div>
    );
  }

  if (rows.length < 3) {
    return (
      <div className="panel p-4">
        <h3 className="font-display text-[13px] font-semibold text-mist-100">Sentiment signals</h3>
        <p className="mt-2 text-[11px] text-mist-500">Not enough signal history yet.</p>
      </div>
    );
  }

  const latest = rows[rows.length - 1];

  return (
    <div className="panel p-4">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="flex items-center gap-1.5 font-display text-[13px] font-semibold text-mist-100">
          Sentiment signals
          <InfoTip
            term="news_pulse"
            current={`Latest: sentiment ${fmt2(latest.sent)}, pulse ${fmt2(latest.pulse)} from ${latest.count} article${
              latest.count === 1 ? "" : "s"
            } that day.${Math.abs(latest.pulse) > 1.5 ? " Pulse is unusually strong." : ""}`}
          />
        </h3>
        <div className="flex items-center gap-3 text-[9px] text-mist-500">
          <span className="flex items-center gap-1">
            <span className="inline-block h-1.5 w-3 rounded-full bg-sky-400/70" />
            Sentiment
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-1.5 w-3 rounded-full bg-mint-400/70" />
            News pulse
          </span>
        </div>
      </div>

      <ResponsiveContainer width="100%" height={112}>
        <AreaChart data={rows} margin={{ top: 4, right: 4, left: -28, bottom: 0 }}>
          <defs>
            <linearGradient id="sentGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%"  stopColor="#38bdf8" stopOpacity={0.3} />
              <stop offset="95%" stopColor="#38bdf8" stopOpacity={0.03} />
            </linearGradient>
            <linearGradient id="pulseGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%"  stopColor="#5ef2c0" stopOpacity={0.25} />
              <stop offset="95%" stopColor="#5ef2c0" stopOpacity={0.03} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
          <XAxis
            dataKey="date"
            tick={{ fill: "#6b7280", fontSize: 9 }}
            tickLine={false}
            axisLine={false}
            interval="preserveStartEnd"
          />
          <YAxis
            tick={{ fill: "#6b7280", fontSize: 9 }}
            tickLine={false}
            axisLine={false}
            tickFormatter={(v) => v.toFixed(1)}
          />
          <ReferenceLine y={0} stroke="rgba(255,255,255,0.12)" strokeDasharray="4 2" />
          <Tooltip
            contentStyle={{
              background: "#0d1117",
              border: "1px solid rgba(255,255,255,0.08)",
              borderRadius: 8,
              fontSize: 10,
              color: "#c9d1d9",
            }}
            formatter={(value: number, name: string) => [
              fmt2(value),
              name === "sent" ? "Sentiment" : "News pulse",
            ]}
            labelFormatter={(label) => `Date: ${label}`}
          />
          <Area
            type="monotone"
            dataKey="sent"
            stroke="#38bdf8"
            strokeWidth={1.5}
            fill="url(#sentGrad)"
            dot={false}
            activeDot={{ r: 3, fill: "#38bdf8" }}
          />
          <Area
            type="monotone"
            dataKey="pulse"
            stroke="#5ef2c0"
            strokeWidth={1.5}
            fill="url(#pulseGrad)"
            dot={false}
            activeDot={{ r: 3, fill: "#5ef2c0" }}
          />
        </AreaChart>
      </ResponsiveContainer>

      {/* Latest reading strip */}
      <div className="mt-2 flex items-center gap-4 border-t border-white/[0.05] pt-2">
        <div className="text-[9.5px] text-mist-500">
          Latest{" "}
          <span className="font-mono text-mist-300">{latest.date}</span>
        </div>
        <div className="flex gap-3 text-[9.5px]">
          <span>
            Sentiment{" "}
            <span className={cn("num font-semibold", latest.sent >= 0 ? "text-sky-400" : "text-rose-400")}>
              {fmt2(latest.sent)}
            </span>
          </span>
          <span>
            Pulse{" "}
            <span className={cn("num font-semibold", latest.pulse >= 0 ? "text-mint-400" : "text-rose-400")}>
              {fmt2(latest.pulse)}
            </span>
          </span>
          <span>
            News{" "}
            <span className="num font-semibold text-mist-200">{latest.count}</span>
          </span>
        </div>
      </div>
    </div>
  );
}
