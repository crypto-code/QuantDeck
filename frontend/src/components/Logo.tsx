import { cn } from "@/lib/utils";

export function Logo({ className, markOnly = false }: { className?: string; markOnly?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <img
        src="/logo.png"
        alt="QuantDeck"
        className="h-9 w-9 rounded-xl ring-1 ring-white/10"
        draggable={false}
      />
      {!markOnly && (
        <div className="leading-none">
          <div className="font-display text-[15px] font-bold tracking-tight text-mist-100">
            Quant<span className="text-mint-400">Deck</span>
          </div>
          <div className="mt-1 text-[9px] font-semibold uppercase tracking-[0.28em] text-mist-500">
            Market Intelligence
          </div>
        </div>
      )}
    </div>
  );
}
