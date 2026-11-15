import { Loader2, TriangleAlert } from "lucide-react";
import { SyncRing } from "@/components/sync/SyncRing";
import { stageLabel } from "@/lib/sync";
import type { SyncStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

export function SyncPill({ status, className }: { status?: SyncStatus; className?: string }) {
  if (!status) return null;
  if (status.status === "ready" || status.progress >= 100) return null;

  if (status.status === "failed") {
    return (
      <span
        className={cn(
          "inline-flex items-center gap-1 rounded-full border border-rose-400/25 bg-rose-400/10 px-2 py-0.5 text-[10px] font-medium text-rose-400",
          className,
        )}
      >
        <TriangleAlert className="h-3 w-3" /> Sync failed
      </span>
    );
  }

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-mint-400/20 bg-mint-400/[0.07] px-2 py-0.5 text-[10px] font-medium text-mint-300",
        className,
      )}
    >
      <Loader2 className="h-3 w-3 animate-spin" />
      {stageLabel(status.stage)}
      <span className="num text-mint-400/70">{Math.round(status.progress)}%</span>
    </span>
  );
}

export function SyncCorner({ status }: { status?: SyncStatus }) {
  if (!status) return null;
  if (status.status === "ready" || status.progress >= 100) return null;
  if (status.status === "failed") {
    return (
      <span className="absolute right-3 top-3 text-rose-400" title={status.message}>
        <TriangleAlert className="h-3.5 w-3.5" />
      </span>
    );
  }
  return (
    <div className="absolute -right-1 -top-1 opacity-80">
      <SyncRing progress={status.progress} size={30} stroke={2.5} />
    </div>
  );
}
