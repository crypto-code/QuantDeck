import { useId } from "react";
import { Area, AreaChart, ResponsiveContainer } from "recharts";

export function Sparkline({
  data,
  height = 46,
  positive,
  className,
}: {
  data: number[];
  height?: number;
  positive?: boolean;
  className?: string;
}) {
  const id = useId().replace(/:/g, "");
  if (!data || data.length < 2) {
    return <div className={className} style={{ height }} />;
  }
  const up = positive ?? data[data.length - 1] >= data[0];
  const color = up ? "#5EF2C0" : "#FF6B81";
  const points = data.map((value, index) => ({ index, value }));

  return (
    <div className={className} style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={`spark-${id}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.28} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <Area
            type="monotone"
            dataKey="value"
            stroke={color}
            strokeWidth={1.75}
            fill={`url(#spark-${id})`}
            isAnimationActive={false}
            dot={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
