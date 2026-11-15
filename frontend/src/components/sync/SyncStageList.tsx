import { motion } from "framer-motion";
import { Check, Loader2 } from "lucide-react";
import { SYNC_STAGES, stageIndex } from "@/lib/sync";
import { cn } from "@/lib/utils";

export function SyncStageList({
  stage,
  progress,
  compact = false,
}: {
  stage?: string;
  progress: number;
  compact?: boolean;
}) {
  const active = stageIndex(stage, progress);

  return (
    <ol className={cn("flex flex-col", compact ? "gap-1.5" : "gap-2.5")}>
      {SYNC_STAGES.map((item, index) => {
        const done = index < active || progress >= 100;
        const current = index === active && progress < 100;
        return (
          <motion.li
            key={item.key}
            initial={false}
            animate={{ opacity: done ? 0.65 : current ? 1 : 0.4 }}
            className="flex items-center gap-3"
          >
            <span
              className={cn(
                "relative grid shrink-0 place-items-center rounded-full border",
                compact ? "h-5 w-5" : "h-6 w-6",
                done
                  ? "border-mint-400/30 bg-mint-400/10 text-mint-400"
                  : current
                    ? "border-mint-400/40 bg-mint-400/[0.08] text-mint-300"
                    : "border-white/10 bg-white/[0.02] text-mist-500",
              )}
            >
              {done ? (
                <Check className={compact ? "h-3 w-3" : "h-3.5 w-3.5"} />
              ) : current ? (
                <Loader2 className={cn("animate-spin", compact ? "h-3 w-3" : "h-3.5 w-3.5")} />
              ) : (
                <span className="h-1 w-1 rounded-full bg-current" />
              )}
              {current && (
                <span className="absolute inset-0 rounded-full border border-mint-400/40 [animation:pulse-ring_1.8s_infinite]" />
              )}
            </span>
            <div className="min-w-0 flex-1">
              <div
                className={cn(
                  "truncate font-medium",
                  compact ? "text-[11px]" : "text-xs",
                  current ? "text-mist-100" : done ? "text-mist-300" : "text-mist-500",
                )}
              >
                {item.label}
              </div>
              {!compact && (
                <div className="truncate text-[10.5px] text-mist-500">{item.detail}</div>
              )}
            </div>
            {current && (
              <span className="flex gap-0.5">
                {[0, 1, 2].map((dot) => (
                  <motion.span
                    key={dot}
                    className="h-1 w-1 rounded-full bg-mint-400"
                    animate={{ opacity: [0.2, 1, 0.2] }}
                    transition={{ duration: 1.2, repeat: Infinity, delay: dot * 0.18 }}
                  />
                ))}
              </span>
            )}
          </motion.li>
        );
      })}
    </ol>
  );
}
