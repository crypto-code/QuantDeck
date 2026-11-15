import { motion } from "framer-motion";
import { cn } from "@/lib/utils";

export function SyncRing({
  progress,
  size = 96,
  stroke = 7,
  className,
  label,
  tone = "mint",
}: {
  progress: number;
  size?: number;
  stroke?: number;
  className?: string;
  label?: string;
  tone?: "mint" | "amber" | "rose";
}) {
  const clamped = Math.max(0, Math.min(100, progress));
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - clamped / 100);
  const colors = {
    mint: ["#5EF2C0", "#3ED1FF"],
    amber: ["#FFB86B", "#FF8A5B"],
    rose: ["#FF6B81", "#FF4D6D"],
  }[tone];

  return (
    <div className={cn("relative grid place-items-center", className)} style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <defs>
          <linearGradient id={`ring-${tone}-${size}`} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={colors[0]} />
            <stop offset="1" stopColor={colors[1]} />
          </linearGradient>
        </defs>
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="rgba(255,255,255,0.07)"
          strokeWidth={stroke}
        />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={`url(#ring-${tone}-${size})`}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={circumference}
          initial={{ strokeDashoffset: circumference }}
          animate={{ strokeDashoffset: offset }}
          transition={{ type: "spring", stiffness: 60, damping: 18 }}
        />
      </svg>
      <div className="absolute inset-0 grid place-items-center">
        {label ? (
          <span className="text-[10px] font-semibold uppercase tracking-wider text-mist-400">{label}</span>
        ) : (
          <span className="num text-lg font-semibold text-mist-100">
            {Math.round(clamped)}
            <span className="text-[10px] text-mist-500">%</span>
          </span>
        )}
      </div>
      <span
        className="pointer-events-none absolute inset-1 rounded-full opacity-40 blur-xl"
        style={{ background: `radial-gradient(circle, ${colors[0]}22, transparent 70%)` }}
      />
    </div>
  );
}
