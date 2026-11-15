import { cn } from "@/lib/utils";

export function Logo({ className, markOnly = false }: { className?: string; markOnly?: boolean }) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <div className="relative grid h-9 w-9 place-items-center rounded-xl bg-ink-800 ring-1 ring-white/10">
        <svg viewBox="0 0 64 64" className="h-6 w-6" aria-hidden>
          <defs>
            <linearGradient id="logo-grad" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stopColor="#5EF2C0" />
              <stop offset="1" stopColor="#3ED1FF" />
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="17" fill="none" stroke="url(#logo-grad)" strokeWidth="3" opacity="0.9" />
          <path
            d="M21 37l7-10 6 7 7-12"
            fill="none"
            stroke="url(#logo-grad)"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="41" cy="22" r="2.6" fill="#5EF2C0" />
        </svg>
        <span className="absolute inset-0 rounded-xl bg-mint-400/10 blur-md" aria-hidden />
      </div>
      {!markOnly && (
        <div className="leading-none">
          <div className="font-display text-[15px] font-bold tracking-tight text-mist-100">
            Alpha<span className="text-mint-400">Scope</span>
          </div>
          <div className="mt-1 text-[9px] font-semibold uppercase tracking-[0.28em] text-mist-500">
            Market Intelligence
          </div>
        </div>
      )}
    </div>
  );
}
