import { useOwnership } from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { fmtCompact, fmtDate, fmtPctValue } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip } from "@/components/ui/InfoTip";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const MINT = "#5EF2C0";

function fmtMoney(v: number | null | undefined) {
  return v == null ? "-" : `$${fmtCompact(v)}`;
}

function fmtHolderValue(value: number | null, kind: "pct" | "count") {
  if (value == null) return "-";
  return kind === "pct" ? fmtPctValue(value, 2) : fmtCompact(value);
}

function CustomTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: { payload: { holder: string; pct_out: number; value: number | null } }[];
}) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-white/[0.1] bg-ink-950/95 px-3 py-2 text-[10.5px] shadow-xl backdrop-blur">
      <div className="font-semibold text-mist-200">{d.holder}</div>
      <div className="mt-0.5 text-mist-400">
        {fmtPctValue(d.pct_out, 2)} · {fmtMoney(d.value)}
      </div>
    </div>
  );
}

export function OwnershipPanel({ symbol }: { symbol: string }) {
  const { data, isLoading } = useOwnership(symbol);

  if (isLoading) {
    return (
      <div className="space-y-3 p-1">
        <Skeleton className="h-6 w-48" />
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-6 w-48" />
        {[...Array(5)].map((_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
    );
  }

  const major_holders = data?.major_holders ?? [];
  const institutional = data?.institutional ?? [];
  const insider_transactions = data?.insider_transactions ?? [];

  if (!data || (major_holders.length + institutional.length + insider_transactions.length === 0)) {
    return (
      <p className="py-8 text-center text-xs text-mist-500">
        {data?.error ? "Ownership data is unavailable right now." : "No ownership data available."}
      </p>
    );
  }

  const recentInsider = insider_transactions.slice(0, 10);
  const insiderBuys = recentInsider.filter((tx) => /buy|purchase/i.test(tx.transaction || "")).length;
  const insiderSales = recentInsider.filter((tx) => /sale|sell/i.test(tx.transaction || "")).length;
  const topInstitutional = institutional.slice(0, 8);
  const top8Pct = topInstitutional.reduce((acc, h) => acc + (h.pct_out ?? 0), 0);
  const chartData = topInstitutional
    .filter((h) => h.pct_out != null)
    .map((h) => ({
      holder: h.holder.length > 20 ? h.holder.slice(0, 20) + "..." : h.holder,
      pct_out: h.pct_out as number,
      value: h.value,
    }));

  return (
    <div className="space-y-5">
      {/* Major holder summary chips */}
      {major_holders.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {major_holders.map((mh) => (
            <div
              key={mh.label}
              className="rounded-lg border border-white/[0.07] bg-white/[0.03] px-3 py-1.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate text-[9px] uppercase tracking-wider text-mist-500">{mh.label}</span>
                <InfoTip term={/insider/i.test(mh.label) ? "insider" : "ownership_breakdown"} size={10} />
              </div>
              <div className="num text-[13px] font-semibold text-mist-100">
                {fmtHolderValue(mh.value, mh.kind)}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Institutional holders */}
      <section>
        <h4 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-mist-400">
          Institutional holders (top 8)
          <InfoTip
            term="institutional"
            size={11}
            current={
              top8Pct > 0
                ? `The top ${topInstitutional.length} holders own ${fmtPctValue(top8Pct, 1)} of shares outstanding${
                    top8Pct > 0.4 ? ": ownership is concentrated." : "."
                  }`
                : undefined
            }
          />
        </h4>
        {topInstitutional.length > 0 ? (
          <>
            {chartData.length > 0 && (
              <div className="h-[180px]">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={chartData}
                    layout="vertical"
                    margin={{ top: 0, right: 8, bottom: 0, left: 8 }}
                  >
                    <XAxis
                      type="number"
                      tick={{ fill: "#6B7B8F", fontSize: 9 }}
                      tickFormatter={(v) => `${(v * 100).toFixed(1)}%`}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      type="category"
                      dataKey="holder"
                      width={130}
                      tick={{ fill: "#8FA0B0", fontSize: 9.5 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
                    <Bar dataKey="pct_out" radius={[0, 3, 3, 0]}>
                      {chartData.map((_, i) => (
                        <Cell key={i} fill={MINT} fillOpacity={0.6 - i * 0.05} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}

            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[500px] text-left">
                <thead>
                  <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                    <th className="px-2 py-1.5 font-medium">Holder</th>
                    <th className="px-2 py-1.5 font-medium text-right">Shares</th>
                    <th className="px-2 py-1.5 font-medium text-right">
                      <span className="inline-flex items-center gap-1">
                        % Out
                        <InfoTip
                          title="% of shares outstanding"
                          body="The holder's position as a share of all shares outstanding, as of their latest 13F filing."
                          size={10}
                        />
                      </span>
                    </th>
                    <th className="px-2 py-1.5 font-medium text-right">Value</th>
                    <th className="px-2 py-1.5 font-medium text-right">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.04]">
                  {topInstitutional.map((h, i) => (
                    <tr key={`${h.holder}-${i}`} className="text-[11px] transition hover:bg-white/[0.02]">
                      <td className="px-2 py-2 text-mist-200">{h.holder}</td>
                      <td className="num px-2 py-2 text-right text-mist-400">{fmtCompact(h.shares)}</td>
                      <td className="num px-2 py-2 text-right text-mist-300">{fmtPctValue(h.pct_out, 2)}</td>
                      <td className="num px-2 py-2 text-right text-mist-400">{fmtMoney(h.value)}</td>
                      <td className="num px-2 py-2 text-right text-mist-500">{fmtDate(h.date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="text-xs text-mist-500">No institutional data.</p>
        )}
      </section>

      {/* Insider transactions */}
      <section>
        <h4 className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-mist-400">
          Insider transactions (last 10)
          <InfoTip
            term="insider"
            size={11}
            current={
              recentInsider.length > 0
                ? `${insiderBuys} buy${insiderBuys === 1 ? "" : "s"} and ${insiderSales} sale${
                    insiderSales === 1 ? "" : "s"
                  } among the last ${recentInsider.length} filings.${
                    insiderBuys === 0 && insiderSales > 0 ? " Routine selling is common and weakly informative." : ""
                  }`
                : undefined
            }
          />
        </h4>
        {insider_transactions.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left">
              <thead>
                <tr className="border-b border-white/[0.06] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                  <th className="px-2 py-1.5 font-medium">Date</th>
                  <th className="px-2 py-1.5 font-medium">Insider</th>
                  <th className="px-2 py-1.5 font-medium">Relation</th>
                  <th className="px-2 py-1.5 font-medium">Action</th>
                  <th className="px-2 py-1.5 font-medium text-right">Shares</th>
                  <th className="px-2 py-1.5 font-medium text-right">Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.04]">
                {insider_transactions.slice(0, 10).map((tx, i) => {
                  const action = (tx.transaction || "").toLowerCase();
                  const isBuy = action.includes("buy") || action.includes("purchase");
                  const isSale = action.includes("sale") || action.includes("sell");
                  return (
                    <tr key={i} className="text-[11px] transition hover:bg-white/[0.02]">
                      <td className="num px-2 py-2 text-mist-500">{fmtDate(tx.date)}</td>
                      <td className="px-2 py-2 text-mist-200">{tx.insider || "-"}</td>
                      <td className="px-2 py-2 text-[10px] text-mist-500">{tx.relation}</td>
                      <td className="px-2 py-2">
                        <span
                          title={tx.transaction}
                          className={cn(
                            "block max-w-[260px] truncate rounded px-1.5 py-0.5 text-[8.5px] font-semibold",
                            isBuy
                              ? "bg-mint-400/15 text-mint-300"
                              : isSale
                                ? "bg-rose-400/15 text-rose-400"
                                : "bg-white/[0.06] text-mist-400",
                          )}
                        >
                          {tx.transaction || "-"}
                        </span>
                      </td>
                      <td className="num px-2 py-2 text-right text-mist-400">{fmtCompact(tx.shares)}</td>
                      <td className="num px-2 py-2 text-right text-mist-400">{fmtMoney(tx.value)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-mist-500">No insider transactions reported.</p>
        )}
      </section>
    </div>
  );
}
