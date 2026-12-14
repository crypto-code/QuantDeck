import { useState } from "react";
import {
  Briefcase,
  Edit2,
  Plus,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { toast } from "sonner";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  usePortfolio,
  usePortfolioSummary,
  useAddPosition,
  useUpdatePosition,
  useDeletePosition,
} from "@/api/queries";
import { Skeleton } from "@/components/ui/Skeleton";
import { PortfolioSwitcher, useSelectedPortfolio } from "@/components/portfolio/PortfolioSwitcher";
import { ImportDialog } from "@/components/portfolio/ImportDialog";
import { RiskSection } from "@/components/portfolio/RiskSection";
import { fmtPrice, fmtCompact, fmtPct } from "@/lib/format";
import { cn } from "@/lib/utils";
import { InfoTip, type InfoTipProps } from "@/components/ui/InfoTip";
import type { PortfolioPosition } from "@/lib/types";

const MINT = "#5EF2C0";
const ROSE = "#F87171";

// --- Summary tile ------------------------------------------------------------
function SummaryTile({
  label,
  value,
  sub,
  valueClass,
  info,
}: {
  label: string;
  value: string;
  sub?: string;
  valueClass?: string;
  info?: InfoTipProps;
}) {
  return (
    <div className="panel p-3.5">
      <div className="flex items-center justify-between gap-1">
        <span className="min-w-0 truncate text-[9.5px] uppercase tracking-[0.14em] text-mist-500">{label}</span>
        {info && <InfoTip size={11} {...info} />}
      </div>
      <div className={cn("num mt-1.5 text-lg font-semibold", valueClass ?? "text-mist-100")}>
        {value}
      </div>
      {sub && <div className="mt-0.5 truncate text-[9.5px] text-mist-500">{sub}</div>}
    </div>
  );
}

// --- Position form modal ------------------------------------------------------
interface PositionFormProps {
  initial?: PortfolioPosition;
  portfolioId: number | null;
  onClose: () => void;
}

function PositionModal({ initial, portfolioId, onClose }: PositionFormProps) {
  const [symbol, setSymbol] = useState(initial?.symbol ?? "");
  const [shares, setShares] = useState(String(initial?.shares ?? ""));
  const [costBasis, setCostBasis] = useState(String(initial?.cost_basis ?? ""));
  const [notes, setNotes] = useState(initial?.notes ?? "");

  const addMutation = useAddPosition();
  const updateMutation = useUpdatePosition();
  const isEdit = Boolean(initial);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const payload = {
      symbol: symbol.toUpperCase().trim(),
      shares: parseFloat(shares),
      cost_basis: parseFloat(costBasis),
      notes,
    };
    if (isEdit && initial) {
      updateMutation.mutate(
        { id: initial.id, body: payload },
        {
          onSuccess: () => {
            toast.success(`${payload.symbol} updated`);
            onClose();
          },
          onError: (err) => toast.error("Update failed", { description: err.message }),
        },
      );
    } else {
      addMutation.mutate({ ...payload, portfolio_id: portfolioId ?? undefined }, {
        onSuccess: () => {
          toast.success(`${payload.symbol} added to portfolio`);
          onClose();
        },
        onError: (err) => toast.error("Add failed", { description: err.message }),
      });
    }
  };

  const isPending = addMutation.isPending || updateMutation.isPending;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink-950/80 backdrop-blur-sm">
      <div className="panel w-full max-w-sm p-5">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-display text-sm font-semibold text-mist-100">
            {isEdit ? "Edit position" : "Add position"}
          </h2>
          <button onClick={onClose} className="text-mist-500 hover:text-mist-200">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <div>
            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-mist-500">
              Symbol
            </label>
            <input
              className="input w-full font-mono uppercase"
              placeholder="AAPL"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              required
              disabled={isEdit}
            />
          </div>
          <div>
            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-mist-500">
              Shares
            </label>
            <input
              type="number"
              step="any"
              min="0"
              className="input w-full"
              placeholder="100"
              value={shares}
              onChange={(e) => setShares(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-mist-500">
              Avg cost basis ($)
            </label>
            <input
              type="number"
              step="any"
              min="0"
              className="input w-full"
              placeholder="150.00"
              value={costBasis}
              onChange={(e) => setCostBasis(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-mist-500">
              Notes
            </label>
            <textarea
              className="input w-full resize-none"
              rows={2}
              placeholder="Optional notes..."
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>

          <div className="flex gap-2 pt-1">
            <button type="submit" disabled={isPending} className="btn-primary flex-1 py-2 text-xs">
              {isPending ? "Saving..." : isEdit ? "Save changes" : "Add position"}
            </button>
            <button type="button" onClick={onClose} className="btn-ghost py-2 text-xs">
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// --- Custom chart tooltip -----------------------------------------------------
function PnlTooltip({ active, payload }: { active?: boolean; payload?: { payload: { symbol: string; pnl: number; pnl_pct: number | null } }[] }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-white/[0.1] bg-ink-950/95 px-3 py-2 text-[10.5px] shadow-xl backdrop-blur">
      <div className="font-semibold text-mist-200">{d.symbol}</div>
      <div className={cn("mt-0.5 num", d.pnl >= 0 ? "text-mint-400" : "text-rose-400")}>
        {d.pnl >= 0 ? "+" : ""}${fmtPrice(d.pnl)} ({fmtPct(d.pnl_pct, 1)})
      </div>
    </div>
  );
}

// --- Main page ----------------------------------------------------------------
export function PortfolioPage() {
  const [modalOpen, setModalOpen] = useState(false);
  const [editTarget, setEditTarget] = useState<PortfolioPosition | undefined>(undefined);
  const [importOpen, setImportOpen] = useState(false);
  const {
    portfolios,
    selectedId,
    selected,
    select,
    isLoading: listLoading,
  } = useSelectedPortfolio();
  const { data: portfolioData, isLoading: posLoading } = usePortfolio(selectedId);
  const { data: summary, isLoading: sumLoading } = usePortfolioSummary(selectedId);
  const deletePosition = useDeletePosition();

  // Copy before sorting - sorting the react-query cache array in place corrupts it.
  const positions = [...(portfolioData?.positions ?? [])].sort(
    (a, b) => (b.weight_pct ?? 0) - (a.weight_pct ?? 0),
  );

  const chartData = positions
    .filter((p) => p.pnl_dollar != null)
    .sort((a, b) => (b.pnl_dollar ?? 0) - (a.pnl_dollar ?? 0))
    .map((p) => ({ symbol: p.symbol, pnl: p.pnl_dollar ?? 0, pnl_pct: p.pnl_pct }));
  const hasPositions = (summary?.positions ?? positions.length) > 0;

  const openAdd = () => {
    setEditTarget(undefined);
    setModalOpen(true);
  };

  const openEdit = (pos: PortfolioPosition) => {
    setEditTarget(pos);
    setModalOpen(true);
  };

  const handleDelete = (pos: PortfolioPosition) => {
    if (!confirm(`Remove ${pos.symbol}?`)) return;
    deletePosition.mutate(pos.id, {
      onSuccess: () => toast.success(`${pos.symbol} removed`),
      onError: (err) => toast.error("Delete failed", { description: err.message }),
    });
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-mist-500">
            <Briefcase className="h-3.5 w-3.5" /> Portfolio
          </div>
          <h1 className="mt-1 font-display text-[26px] font-semibold tracking-tight text-mist-100">
            Portfolio
          </h1>
          <p className="mt-0.5 text-xs text-mist-500">
            Track positions, P&amp;L and risk
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setImportOpen(true)} className="btn-ghost h-9 px-4 text-xs">
            <Upload className="h-3.5 w-3.5" /> Import
          </button>
          <button onClick={openAdd} className="btn-primary h-9 px-4 text-xs">
            <Plus className="h-3.5 w-3.5" /> Add position
          </button>
        </div>
      </div>

      <PortfolioSwitcher
        portfolios={portfolios}
        selectedId={selectedId}
        onSelect={select}
        isLoading={listLoading}
      />

      {/* Summary tiles */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {sumLoading ? (
          [...Array(4)].map((_, i) => <Skeleton key={i} className="h-20 w-full rounded-xl" />)
        ) : summary && hasPositions ? (
          <>
            <SummaryTile
              label="Total value"
              value={`$${fmtCompact(summary.total_market_value)}`}
              sub={`Cost $${fmtCompact(summary.total_cost)}`}
            />
            <SummaryTile
              label="Total P&L"
              value={`${summary.total_pnl_dollar >= 0 ? "+" : "-"}$${fmtCompact(Math.abs(summary.total_pnl_dollar))}`}
              sub={fmtPct(summary.total_pnl_pct, 2)}
              valueClass={summary.total_pnl_dollar >= 0 ? "text-mint-400" : "text-rose-400"}
              info={{
                term: "pnl",
                current:
                  summary.total_pnl_pct != null
                    ? `${summary.total_pnl_pct >= 0 ? "+" : ""}${fmtPct(summary.total_pnl_pct, 2)} unrealized vs cost basis of $${fmtCompact(summary.total_cost)}.`
                    : undefined,
              }}
            />
            <SummaryTile
              label="1-Day VaR (95%)"
              value={summary.var_1d_95 != null ? `$${fmtCompact(Math.abs(summary.var_1d_95))}` : "-"}
              sub="95% confidence"
              valueClass="text-amber-400"
              info={{
                term: "var",
                current:
                  summary.var_1d_95 != null && summary.total_market_value
                    ? `On 1 day in 20 you could lose more than $${fmtCompact(Math.abs(summary.var_1d_95))} (${((Math.abs(summary.var_1d_95) / summary.total_market_value) * 100).toFixed(2)}% of the portfolio).`
                    : undefined,
              }}
            />
            <SummaryTile
              label="Portfolio beta"
              value={summary.portfolio_beta != null ? summary.portfolio_beta.toFixed(2) : "-"}
              sub={`${summary.positions} position${summary.positions === 1 ? "" : "s"}`}
              info={{
                term: "portfolio_beta",
                current:
                  summary.portfolio_beta != null
                    ? `${summary.portfolio_beta.toFixed(2)}: for every 1% the market moves, the portfolio tends to move about ${summary.portfolio_beta.toFixed(1)}%.`
                    : undefined,
              }}
            />
          </>
        ) : (
          <div className="col-span-4 panel px-4 py-8 text-center text-xs text-mist-500">
            No portfolio data. Add a position to get started.
          </div>
        )}
      </div>

      {/* P&L chart */}
      {chartData.length > 0 && (
        <div className="panel p-4">
          <h3 className="mb-3 font-display text-[13px] font-semibold text-mist-100">
            P&amp;L by position
          </h3>
          <div className="h-[200px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
                <XAxis
                  dataKey="symbol"
                  tick={{ fill: "#8FA0B0", fontSize: 10 }}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fill: "#6B7B8F", fontSize: 9 }}
                  tickFormatter={(v) => `$${fmtCompact(v)}`}
                  axisLine={false}
                  tickLine={false}
                  width={56}
                />
                <Tooltip content={<PnlTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
                <Bar dataKey="pnl" radius={[3, 3, 0, 0]}>
                  {chartData.map((d, i) => (
                    <Cell key={i} fill={d.pnl >= 0 ? MINT : ROSE} fillOpacity={0.75} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Positions table */}
      <div className="panel overflow-x-auto">
        <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-2.5">
          <span className="font-display text-[13px] font-semibold text-mist-100">Positions</span>
          <span className="text-[10px] text-mist-500">sorted by weight</span>
        </div>

        {posLoading ? (
          <div className="space-y-2 p-4">
            {[...Array(4)].map((_, i) => (
              <Skeleton key={i} className="h-10 w-full" />
            ))}
          </div>
        ) : positions.length === 0 ? (
          <p className="px-4 py-10 text-center text-xs text-mist-500">
            No positions yet. Click "Add position" to begin.
          </p>
        ) : (
          <table className="w-full min-w-[800px] text-left">
            <thead>
              <tr className="border-b border-white/[0.04] text-[9px] uppercase tracking-[0.12em] text-mist-500">
                <th className="px-4 py-2 font-medium">Symbol</th>
                <th className="px-3 py-2 font-medium text-right">Shares</th>
                <th className="px-3 py-2 font-medium text-right">Avg Cost</th>
                <th className="px-3 py-2 font-medium text-right">Price</th>
                <th className="px-3 py-2 font-medium text-right">Mkt Value</th>
                <th className="px-3 py-2 font-medium text-right">
                  <span className="inline-flex items-center gap-1">P&amp;L $<InfoTip term="pnl" size={10} /></span>
                </th>
                <th className="px-3 py-2 font-medium text-right">P&amp;L %</th>
                <th className="px-3 py-2 font-medium text-right">
                  <span className="inline-flex items-center gap-1">Weight<InfoTip term="weight" size={10} /></span>
                </th>
                <th className="px-4 py-2 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {positions.map((pos) => (
                <tr key={pos.id} className="text-[11px] transition hover:bg-white/[0.02]">
                  <td className="px-4 py-2.5">
                    <span className="font-mono font-semibold text-mist-100">{pos.symbol}</span>
                    {pos.notes && (
                      <div className="mt-0.5 truncate max-w-[120px] text-[9px] text-mist-500">
                        {pos.notes}
                      </div>
                    )}
                  </td>
                  <td className="num px-3 py-2.5 text-right text-mist-300">{pos.shares}</td>
                  <td className="num px-3 py-2.5 text-right text-mist-400">
                    ${fmtPrice(pos.cost_basis)}
                  </td>
                  <td className="num px-3 py-2.5 text-right text-mist-300">
                    {pos.current_price != null ? `$${fmtPrice(pos.current_price)}` : "-"}
                  </td>
                  <td className="num px-3 py-2.5 text-right text-mist-300">
                    {pos.market_value != null ? `$${fmtCompact(pos.market_value)}` : "-"}
                  </td>
                  <td
                    className={cn(
                      "num px-3 py-2.5 text-right",
                      pos.pnl_dollar == null
                        ? "text-mist-500"
                        : pos.pnl_dollar >= 0
                          ? "text-mint-400"
                          : "text-rose-400",
                    )}
                  >
                    {pos.pnl_dollar != null
                      ? `${pos.pnl_dollar >= 0 ? "+" : "-"}$${fmtCompact(Math.abs(pos.pnl_dollar))}`
                      : "-"}
                  </td>
                  <td
                    className={cn(
                      "num px-3 py-2.5 text-right",
                      pos.pnl_pct == null
                        ? "text-mist-500"
                        : pos.pnl_pct >= 0
                          ? "text-mint-400"
                          : "text-rose-400",
                    )}
                  >
                    {fmtPct(pos.pnl_pct, 2)}
                  </td>
                  <td className="num px-3 py-2.5 text-right text-mist-400">
                    {pos.weight_pct != null ? `${pos.weight_pct.toFixed(1)}%` : "-"}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <div className="flex items-center justify-end gap-1">
                      <button
                        onClick={() => openEdit(pos)}
                        className="rounded-lg p-1.5 text-mist-500 transition hover:bg-white/[0.05] hover:text-mist-200"
                        title="Edit"
                      >
                        <Edit2 className="h-3 w-3" />
                      </button>
                      <button
                        onClick={() => handleDelete(pos)}
                        className="rounded-lg p-1.5 text-mist-500 transition hover:bg-rose-400/10 hover:text-rose-400"
                        title="Remove"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Risk analytics (lazy) */}
      {!posLoading && positions.length > 0 && (
        <RiskSection key={selectedId ?? "default"} portfolioId={selectedId} />
      )}

      {/* Modals */}
      {importOpen && (
        <ImportDialog
          portfolioId={selectedId}
          portfolioName={selected?.name}
          onClose={() => setImportOpen(false)}
        />
      )}
      {modalOpen && (
        <PositionModal
          initial={editTarget}
          portfolioId={selectedId}
          onClose={() => {
            setModalOpen(false);
            setEditTarget(undefined);
          }}
        />
      )}
    </div>
  );
}
