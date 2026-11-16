import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";

export function SentimentChip({
  label,
  score,
  className,
}: {
  label?: string | null;
  score?: number | null;
  className?: string;
}) {
  const normalized = (label || "neutral").toLowerCase();
  const positive = normalized === "positive";
  const negative = normalized === "negative";

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize",
        positive && "border-mint-400/25 bg-mint-400/10 text-mint-400",
        negative && "border-rose-400/25 bg-rose-400/10 text-rose-400",
        !positive && !negative && "border-white/10 bg-white/[0.03] text-mist-400",
        className,
      )}
    >
      {positive ? (
        <ArrowUpRight className="h-3 w-3" />
      ) : negative ? (
        <ArrowDownRight className="h-3 w-3" />
      ) : (
        <Minus className="h-3 w-3" />
      )}
      {normalized}
      {score !== null && score !== undefined && (
        <InfoTip
          term="sentiment"
          size={9}
          current={`Score ${score.toFixed(3)}: ${positive ? "positive tone" : negative ? "negative tone" : "neutral"} (scale −1 to +1).`}
          className="ml-0.5"
        />
      )}
    </span>
  );
}
