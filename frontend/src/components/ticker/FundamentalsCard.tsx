import { useEarnings, useFundamentals } from "@/api/queries";
import { fmtCompact, fmtDate, fmtPct, fmtPrice } from "@/lib/format";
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

export function FundamentalsCard({ symbol, price }: { symbol: string; price?: number }) {
  const { data, isLoading } = useFundamentals(symbol);
  const { data: earnings } = useEarnings(symbol);

  if (isLoading) {
    return (
      <div className="panel space-y-2 p-4">
        {Array.from({ length: 8 }).map((_, index) => (
          <div key={index} className="h-4 w-full animate-pulse rounded bg-white/[0.04]" />
        ))}
      </div>
    );
  }

  const upside =
    data?.target_mean && price ? ((Number(data.target_mean) / price - 1) * 100) : null;

  return (
    <div className="panel p-4">
      <div className="flex items-center justify-between">
        <h3 className="font-display text-[13px] font-semibold text-mist-100">Fundamentals</h3>
        {data?.recommendation && (
          <span className="chip capitalize">{String(data.recommendation).replace(/_/g, " ")}</span>
        )}
      </div>

      <div className="mt-2 divide-y divide-white/[0.04]">
        <Row label="Market cap" value={fmtCompact(Number(data?.market_cap) || null)} />
        <Row label="Enterprise value" value={fmtCompact(Number(data?.enterprise_value) || null)} />
        <Row label="P/E (TTM)" value={data?.pe_ttm ? Number(data.pe_ttm).toFixed(1) : "—"} />
        <Row label="Forward P/E" value={data?.forward_pe ? Number(data.forward_pe).toFixed(1) : "—"} />
        <Row label="EPS (TTM)" value={data?.eps_ttm ? `$${Number(data.eps_ttm).toFixed(2)}` : "—"} />
        <Row label="Revenue (TTM)" value={fmtCompact(Number(data?.revenue_ttm) || null)} />
        <Row
          label="Revenue growth"
          value={data?.revenue_growth ? fmtPct(Number(data.revenue_growth) * 100) : "—"}
          tone={Number(data?.revenue_growth) >= 0 ? "mint" : "rose"}
        />
        <Row
          label="Gross margin"
          value={data?.gross_margin ? fmtPct(Number(data.gross_margin) * 100) : "—"}
        />
        <Row
          label="Profit margin"
          value={data?.profit_margin ? fmtPct(Number(data.profit_margin) * 100) : "—"}
          tone={Number(data?.profit_margin) >= 0 ? "mint" : "rose"}
        />
        <Row label="Beta" value={data?.beta ? Number(data.beta).toFixed(2) : "—"} />
        <Row
          label="Dividend yield"
          value={data?.dividend_yield ? fmtPct(Number(data.dividend_yield) * 100) : "—"}
        />
        <Row
          label="Analyst target"
          value={data?.target_mean ? `$${Number(data.target_mean).toFixed(2)}` : "—"}
          tone={upside !== null ? (upside >= 0 ? "mint" : "rose") : "neutral"}
        />
        {upside !== null && (
          <Row label="Target upside" value={fmtPct(upside)} tone={upside >= 0 ? "mint" : "rose"} />
        )}
      </div>

      {data?.description && (
        <p className="mt-3 line-clamp-4 border-t border-white/[0.05] pt-3 text-[10.5px] leading-relaxed text-mist-500">
          {String(data.description)}
        </p>
      )}

      {(earnings?.items ?? []).length > 0 && (
        <div className="mt-3 border-t border-white/[0.05] pt-3">
          <p className="mb-1.5 text-[9.5px] font-semibold uppercase tracking-[0.14em] text-mist-500">
            Earnings
          </p>
          <div className="space-y-1">
            {earnings!.items.slice(0, 4).map((event) => (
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
                  {event.eps_actual !== null && event.eps_actual !== undefined
                    ? `$${fmtPrice(event.eps_actual, 2)} actual`
                    : event.eps_estimate !== null && event.eps_estimate !== undefined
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
