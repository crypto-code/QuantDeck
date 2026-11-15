import { useState } from "react";
import { ChevronDown, ChevronUp, RefreshCw } from "lucide-react";
import { useEarnings, useFundamentals, useRefreshFundamentals } from "@/api/queries";
import { fmtCompact, fmtDate, fmtDateTime, fmtPct, fmtPrice, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";

function Row({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "mint" | "rose" | "neutral";
}) {
  return (
    <div className="flex items-center justify-between gap-2 py-1.5">
      <span className="text-[11px] text-mist-500">{label}</span>
      <span
        className={cn(
          "num text-[11.5px] font-medium",
          tone === "mint" ? "text-mint-400" : tone === "rose" ? "text-rose-400" : "text-mist-200",
        )}
      >
        {value}
      </span>
    </div>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="mb-1 mt-3 text-[9px] font-semibold uppercase tracking-[0.14em] text-mist-600 first:mt-0">
      {children}
    </p>
  );
}

function fmt(v: number | null | undefined, decimals = 2, suffix = ""): string {
  if (v == null) return "—";
  return `${Number(v).toFixed(decimals)}${suffix}`;
}
function fmtMult(v: number | null | undefined): string {
  if (v == null) return "—";
  return `${Number(v).toFixed(1)}×`;
}
function fmtPctField(v: number | null | undefined): string {
  if (v == null) return "—";
  return fmtPct(Number(v) * 100);
}
function tone(v: number | null | undefined): "mint" | "rose" | "neutral" {
  if (v == null) return "neutral";
  return Number(v) >= 0 ? "mint" : "rose";
}

export function FundamentalsCard({ symbol, price }: { symbol: string; price?: number }) {
  const { data, isLoading } = useFundamentals(symbol);
  const { data: earnings } = useEarnings(symbol);
  const refresh = useRefreshFundamentals();
  const [expanded, setExpanded] = useState(false);

  if (isLoading) {
    return (
      <div className="panel space-y-2 p-4">
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} className="h-4 w-full animate-pulse rounded bg-white/[0.04]" />
        ))}
      </div>
    );
  }

  const livePrice = price ?? Number(data?.price) ?? null;
  const upside =
    data?.target_mean && livePrice
      ? ((Number(data.target_mean) / livePrice - 1) * 100)
      : null;

  return (
    <div className="panel p-4">
      {/* Header */}
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-display text-[13px] font-semibold text-mist-100">Fundamentals</h3>
        <div className="flex items-center gap-1.5">
          {data?.recommendation && (
            <span className="chip capitalize">{String(data.recommendation).replace(/_/g, " ")}</span>
          )}
          <button
            type="button"
            onClick={() => refresh.mutate(symbol)}
            disabled={refresh.isPending}
            title="Refresh fundamentals"
            className="btn-ghost h-6 w-6 p-0"
          >
            <RefreshCw className={cn("h-3 w-3", refresh.isPending && "animate-spin")} />
          </button>
        </div>
      </div>

      <div className="mt-1.5 flex items-center gap-1.5 text-[9px] text-mist-500">
        <span className={data?.stale ? "text-amber-400" : "text-mint-400"}>
          {data?.stale ? "Stale" : data?.source ? "Live" : "Unavailable"}
        </span>
        {data?.source && <span className="truncate">· {data.source.replaceAll("+", " + ")}</span>}
        {data?.as_of && (
          <span className="ml-auto whitespace-nowrap" title={fmtDateTime(data.as_of)}>
            {timeAgo(data.as_of)}
          </span>
        )}
      </div>

      {data?.stale && data?.error && (
        <p className="mt-1 line-clamp-2 text-[9.5px] leading-relaxed text-amber-400/80">
          {data.error}
        </p>
      )}

      {/* Core valuation — always visible */}
      <div className="mt-2 divide-y divide-white/[0.04]">
        <SectionLabel>Valuation</SectionLabel>
        <Row label="Market cap"       value={fmtCompact(Number(data?.market_cap) || null)} />
        <Row label="Enterprise value" value={fmtCompact(Number(data?.enterprise_value) || null)} />
        <Row label="P/E (TTM)"        value={fmtMult(data?.pe_ttm)} />
        <Row label="Fwd P/E"          value={fmtMult(data?.forward_pe)} />
        <Row label="P/B"              value={fmtMult(data?.pb)} />
        <Row label="P/S"              value={fmtMult(data?.ps)} />
        <Row label="PEG ratio"        value={fmtMult(data?.peg)} />
        <Row label="EPS (TTM)"        value={data?.eps_ttm ? `$${fmt(data.eps_ttm)}` : "—"} />
        <Row label="Fwd EPS"          value={data?.eps_forward ? `$${fmt(data.eps_forward)}` : "—"} />

        <SectionLabel>Analyst</SectionLabel>
        <Row
          label="Target (mean)"
          value={data?.target_mean ? `$${fmt(data.target_mean)}` : "—"}
          tone={upside != null ? (upside >= 0 ? "mint" : "rose") : "neutral"}
        />
        {upside != null && (
          <Row label="Upside"       value={fmtPct(upside)}         tone={upside >= 0 ? "mint" : "rose"} />
        )}
        <Row label="Target high"    value={data?.target_high ? `$${fmt(data.target_high)}` : "—"} />
        <Row label="Target low"     value={data?.target_low  ? `$${fmt(data.target_low)}`  : "—"} />
        {data?.analyst_count != null && (
          <Row label="Analysts"     value={String(data.analyst_count)} />
        )}

        <SectionLabel>Income</SectionLabel>
        <Row label="Revenue (TTM)"   value={fmtCompact(Number(data?.revenue_ttm) || null)} />
        <Row label="Net income"      value={fmtCompact(Number(data?.net_income) || null)} />
        <Row label="Rev growth"      value={fmtPctField(data?.revenue_growth)}    tone={tone(data?.revenue_growth)} />
        <Row label="Earnings growth" value={fmtPctField(data?.earnings_growth)}   tone={tone(data?.earnings_growth)} />
        <Row label="Gross margin"    value={fmtPctField(data?.gross_margin)} />
        <Row label="Op margin"       value={fmtPctField(data?.operating_margin)}  tone={tone(data?.operating_margin)} />
        <Row label="Net margin"      value={fmtPctField(data?.profit_margin)}     tone={tone(data?.profit_margin)} />

        {/* Expandable: balance sheet, returns, share stats */}
        {expanded && (
          <>
            <SectionLabel>Balance Sheet</SectionLabel>
            <Row label="Total debt"     value={fmtCompact(Number(data?.total_debt) || null)} />
            <Row label="Total cash"     value={fmtCompact(Number(data?.total_cash) || null)} />
            <Row label="Total equity"   value={fmtCompact(Number(data?.total_equity) || null)} />
            <Row label="Book value/sh"  value={data?.book_value ? `$${fmt(data.book_value)}` : "—"} />
            <Row label="Debt / Equity"  value={fmt(data?.debt_to_equity, 2, "×")} />
            <Row label="Current ratio"  value={fmt(data?.current_ratio)} />

            <SectionLabel>Returns &amp; FCF</SectionLabel>
            <Row label="ROE"       value={fmtPctField(data?.roe)}       tone={tone(data?.roe)} />
            <Row label="ROA"       value={fmtPctField(data?.roa)}       tone={tone(data?.roa)} />
            <Row label="Free cash" value={fmtCompact(Number(data?.free_cashflow) || null)} />
            <Row label="FCF yield" value={fmtPctField(data?.fcf_yield)} tone={tone(data?.fcf_yield)} />

            <SectionLabel>Share Stats</SectionLabel>
            <Row label="Shares out"      value={fmtCompact(Number(data?.shares_outstanding) || null)} />
            <Row label="Float"           value={fmtCompact(Number(data?.float_shares) || null)} />
            <Row label="52W high"        value={data?.fifty_two_week_high ? `$${fmt(data.fifty_two_week_high)}` : "—"} />
            <Row label="52W low"         value={data?.fifty_two_week_low  ? `$${fmt(data.fifty_two_week_low)}`  : "—"} />
            {livePrice && data?.fifty_two_week_high && (
              <Row
                label="From 52W high"
                value={fmtPct(((livePrice - Number(data.fifty_two_week_high)) / Number(data.fifty_two_week_high)) * 100)}
                tone={livePrice >= Number(data.fifty_two_week_high) ? "mint" : "rose"}
              />
            )}
            <Row label="Beta"            value={fmt(data?.beta)} />
            <Row label="Div yield"       value={fmtPctField(data?.dividend_yield)} />
            {data?.employees != null && (
              <Row label="Employees"     value={fmtCompact(data.employees)} />
            )}
          </>
        )}
      </div>

      {/* Expand / collapse */}
      <button
        onClick={() => setExpanded((v) => !v)}
        className="mt-2 flex w-full items-center justify-center gap-1 rounded-lg border border-white/[0.05] py-1.5 text-[9.5px] font-medium text-mist-500 transition hover:bg-white/[0.03] hover:text-mist-300"
      >
        {expanded ? (
          <><ChevronUp className="h-3 w-3" /> Show less</>
        ) : (
          <><ChevronDown className="h-3 w-3" /> Show all fields</>
        )}
      </button>

      {data?.description && (
        <p className="mt-3 line-clamp-4 border-t border-white/[0.05] pt-3 text-[10.5px] leading-relaxed text-mist-500">
          {String(data.description)}
        </p>
      )}

      {(earnings?.items ?? []).length > 0 && (
        <div className="mt-3 border-t border-white/[0.05] pt-3">
          <p className="mb-1.5 text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">
            Earnings history
          </p>
          <div className="space-y-1">
            {earnings!.items.slice(0, 6).map((event) => (
              <div key={event.date} className="flex items-center justify-between text-[10.5px]">
                <span className="flex items-center gap-1.5 text-mist-400">
                  {fmtDate(event.date, { year: "numeric" })}
                  {event.upcoming && (
                    <span className="rounded bg-amber-400/10 px-1 py-0.5 text-[8.5px] font-semibold uppercase text-amber-400">
                      Upcoming
                    </span>
                  )}
                </span>
                <span className="num text-mist-500">
                  {event.eps_actual != null
                    ? `$${fmtPrice(event.eps_actual, 2)} actual`
                    : event.eps_estimate != null
                      ? `$${fmtPrice(event.eps_estimate, 2)} est.`
                      : "—"}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
