import type {
  SimDayOrders,
  SimGroupResponse,
  SimGroupWinner,
  SimOrderInstruction,
  SimResult,
  SimTrade,
} from "@/lib/types";

type ScoredRun = {
  score: number;
  basis: SimGroupWinner["selectionBasis"];
  result: SimResult | null;
  run: SimGroupResponse["runs"][number];
};

function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function scoreResult(result: SimResult | null | undefined): { score: number; basis: SimGroupWinner["selectionBasis"] } | null {
  if (!result) return null;
  const fitness = finite(result.ga?.fitness);
  if (fitness !== null) return { score: fitness, basis: "fitness" };
  const sharpe = finite(result.metrics?.sharpe);
  if (sharpe !== null) return { score: sharpe, basis: "sharpe" };
  const totalReturn = finite(result.metrics?.total_return_pct);
  if (totalReturn !== null) return { score: totalReturn, basis: "return" };
  return null;
}

export function selectWinnerFromGroup(group: SimGroupResponse | null | undefined): SimGroupWinner | null {
  if (!group) return null;
  if (group.winner?.result || group.winner?.metrics) return group.winner;

  const byBasis = new Map<SimGroupWinner["selectionBasis"], ScoredRun[]>();
  for (const run of group.runs ?? []) {
    if (run.status !== "done") continue;
    const result = run.result ?? null;
    const score = scoreResult(result);
    if (!score) continue;
    const candidates = byBasis.get(score.basis) ?? [];
    candidates.push({ score: score.score, basis: score.basis, result, run });
    byBasis.set(score.basis, candidates);
  }

  for (const basis of ["fitness", "sharpe", "return"] as const) {
    const candidates = byBasis.get(basis);
    if (!candidates?.length) continue;
    const winner = candidates.reduce((best, current) => current.score > best.score ? current : best);
    return {
      runId: winner.run.id,
      label: winner.run.label ?? `Run ${winner.run.id.slice(0, 8)}`,
      generation: winner.run.generation ?? null,
      selectionBasis: winner.basis,
      score: winner.score,
      genome: winner.result?.ga?.genome ?? null,
      metrics: winner.result?.metrics ?? null,
      result: winner.result,
    };
  }

  return null;
}

function normalizeSide(trade: SimTrade): SimOrderInstruction["side"] {
  const side = String(trade.side ?? trade.action ?? "").toLowerCase();
  if (side === "buy_to_cover") return "BUY_TO_COVER";
  if (side === "sell_short") return "SELL_SHORT";
  if (side === "sell") return "SELL";
  return "BUY";
}

export function deriveOrderInstructions(result: SimResult | null | undefined): SimOrderInstruction[] {
  if (!result) return [];

  const trades = result.trades ?? [];
  if (trades.length) {
    const lastDate = trades.reduce((latest, trade) => trade.date > latest ? trade.date : latest, trades[0].date);
    const finalTrades = trades.filter((trade) => trade.date === lastDate);
    const grouped = new Map<string, SimOrderInstruction>();

    for (const trade of finalTrades) {
      const shares = finite(trade.shares) ?? 0;
      const price = finite(trade.price) ?? 0;
      if (shares <= 0 || price <= 0) continue;
      const side = normalizeSide(trade);
      const key = `${trade.symbol}|${side}`;
      const existing = grouped.get(key);
      if (existing) {
        const totalShares = existing.shares + shares;
        existing.referencePrice = totalShares > 0
          ? (existing.referencePrice * existing.shares + price * shares) / totalShares
          : price;
        existing.shares = totalShares;
        existing.notional = totalShares * existing.referencePrice;
      } else {
        grouped.set(key, {
          symbol: trade.symbol,
          side,
          shares,
          referencePrice: price,
          notional: shares * price,
          note: "Final rebalance",
        });
      }
    }

    if (grouped.size) {
      return Array.from(grouped.values()).sort((a, b) => b.notional - a.notional);
    }
  }

  return (result.final_positions ?? [])
    .map((position): SimOrderInstruction | null => {
      const shares = finite(position.shares) ?? 0;
      const price = finite(position.current_price) ?? 0;
      if (Math.abs(shares) < 0.5 || price <= 0) return null;
      const long = shares > 0;
      return {
        symbol: position.symbol,
        side: long ? "BUY" : "SELL_SHORT",
        shares: Math.abs(shares),
        referencePrice: price,
        notional: Math.abs(shares) * price,
        note: "Target position",
      };
    })
    .filter((order): order is SimOrderInstruction => order !== null)
    .sort((a, b) => b.notional - a.notional);
}

export function groupOrderInstructionsByDay(result: SimResult | null | undefined): SimDayOrders[] {
  if (!result) return [];
  const byDay = new Map<string, Map<string, SimOrderInstruction>>();

  for (const trade of result.trades ?? []) {
    const shares = finite(trade.shares) ?? 0;
    const price = finite(trade.price) ?? 0;
    if (shares <= 0 || price <= 0) continue;
    const side = normalizeSide(trade);
    const key = `${trade.symbol}|${side}`;
    const date = trade.date;
    const orders = byDay.get(date) ?? new Map<string, SimOrderInstruction>();
    const existing = orders.get(key);
    if (existing) {
      const totalShares = existing.shares + shares;
      existing.referencePrice = (existing.referencePrice * existing.shares + price * shares) / totalShares;
      existing.shares = totalShares;
      existing.notional = totalShares * existing.referencePrice;
    } else {
      orders.set(key, {
        symbol: trade.symbol,
        side,
        shares,
        referencePrice: price,
        notional: shares * price,
        note: "Planned rebalance",
      });
    }
    byDay.set(date, orders);
  }

  return Array.from(byDay.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, orders]) => ({
      date,
      orders: Array.from(orders.values()).sort((a, b) => b.notional - a.notional),
    }));
}

export function winnerScoreLabel(winner: SimGroupWinner | null | undefined): string {
  if (!winner) return "";
  if (winner.selectionBasis === "fitness") return `Fitness ${winner.score.toFixed(3)}`;
  if (winner.selectionBasis === "return") return `Return ${winner.score.toFixed(2)}%`;
  return `Sharpe ${winner.score.toFixed(2)}`;
}
