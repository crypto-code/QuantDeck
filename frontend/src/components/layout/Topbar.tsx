import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { Bell, Clock3, Plus, Search, X } from "lucide-react";
import { useAlerts, useMarketStatus, useSearch } from "@/api/queries";
import { Logo } from "@/components/Logo";
import { useUi } from "@/store/ui";
import { cn } from "@/lib/utils";

function MarketPill() {
  const { data } = useMarketStatus();
  const status = (data?.status as string) || "closed";
  const label = (data?.label as string) || (data?.is_open ? "Market Open" : "Market Closed");
  const isOpen = status === "open";
  const extended = status === "pre" || status === "after";

  return (
    <div className="hidden items-center gap-2 rounded-full border border-white/[0.08] bg-white/[0.02] px-3 py-1.5 md:flex">
      <span className="relative flex h-2 w-2">
        {isOpen && (
          <span className="absolute inline-flex h-full w-full rounded-full bg-mint-400 opacity-70 [animation:pulse-ring_2s_infinite]" />
        )}
        <span
          className={cn(
            "relative inline-flex h-2 w-2 rounded-full",
            isOpen ? "bg-mint-400" : extended ? "bg-amber-400" : "bg-mist-500",
          )}
        />
      </span>
      <span className="text-[11px] font-semibold tracking-wide text-mist-300">{label}</span>
      <Clock3 className="h-3 w-3 text-mist-500" />
    </div>
  );
}

export function Topbar() {
  const navigate = useNavigate();
  const openAdd = useUi((s) => s.openAdd);
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const { data, isFetching } = useSearch(query);
  const { data: alertData } = useAlerts(60);
  const unread = alertData?.unread ?? 0;
  const results = data?.results ?? [];
  const showResults = focused && query.trim().length > 0;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
      }
      if (event.key === "Escape") {
        setFocused(false);
        inputRef.current?.blur();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const go = (symbol: string) => {
    setQuery("");
    setFocused(false);
    navigate(`/ticker/${symbol}`);
  };

  return (
    <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-ink-950/80 backdrop-blur-xl">
      <div className="flex h-16 items-center gap-3 px-4 md:px-8">
        <div className="lg:hidden">
          <Logo markOnly />
        </div>

        <div className="relative w-full max-w-[440px]">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-mist-500" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onFocus={() => setFocused(true)}
            onBlur={() => setTimeout(() => setFocused(false), 160)}
            placeholder="Search tickers, companies..."
            className="input h-10 pl-10 pr-16"
          />
          {query ? (
            <button
              onClick={() => setQuery("")}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-mist-500 hover:text-mist-200"
            >
              <X className="h-4 w-4" />
            </button>
          ) : (
            <span className="kbd absolute right-3 top-1/2 -translate-y-1/2">⌘K</span>
          )}

          <AnimatePresence>
            {showResults && (
              <motion.div
                initial={{ opacity: 0, y: -6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.15 }}
                className="panel absolute left-0 right-0 top-12 z-50 overflow-hidden p-1.5"
              >
                {results.length === 0 && (
                  <div className="px-3 py-4 text-center text-xs text-mist-500">
                    {isFetching ? "Searching..." : "No matches yet"}
                  </div>
                )}
                {results.map((item) => (
                  <button
                    key={item.symbol}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => go(item.symbol)}
                    className="flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.05]"
                  >
                    <span className="grid h-8 w-8 place-items-center rounded-lg bg-white/[0.04] font-mono text-[10px] font-semibold text-mint-300">
                      {item.symbol.slice(0, 4)}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-semibold text-mist-100">{item.symbol}</span>
                      <span className="block truncate text-[11px] text-mist-500">{item.name}</span>
                    </span>
                    <span className="text-[10px] text-mist-500">{item.exchange || "US"}</span>
                  </button>
                ))}
                {query.trim() && (
                  <button
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => {
                      const symbol = query.trim().toUpperCase();
                      setQuery("");
                      setFocused(false);
                      openAdd(symbol);
                    }}
                    className="mt-1 flex w-full items-center gap-2 rounded-lg border border-mint-400/20 bg-mint-400/[0.07] px-2.5 py-2 text-left text-xs font-semibold text-mint-300 transition hover:bg-mint-400/10"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add "{query.trim().toUpperCase()}" to watchlist
                  </button>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <div className="ml-auto flex items-center gap-2.5">
          <MarketPill />
          <button
            onClick={() => navigate("/alerts")}
            className="btn-icon relative"
            title="Alerts"
          >
            <Bell className="h-[18px] w-[18px]" />
            {unread > 0 && (
              <span className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-rose-400 px-1 text-[9px] font-bold text-ink-950">
                {unread > 9 ? "9+" : unread}
              </span>
            )}
          </button>
          <button onClick={() => openAdd()} className="btn-primary hidden h-9 px-3.5 py-0 text-xs sm:inline-flex">
            <Plus className="h-4 w-4" />
            Add ticker
          </button>
        </div>
      </div>
    </header>
  );
}
