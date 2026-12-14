import { describe, expect, it } from "vitest";
import type { SimGroupResponse, SimResult, SimTrade } from "@/lib/types";
import { deriveOrderInstructions, groupOrderInstructionsByDay, selectWinnerFromGroup, winnerScoreLabel } from "./simulator";

function makeResult(overrides: Partial<SimResult> = {}): SimResult {
  return {
    equity_curve: [],
    trades: [],
    final_positions: [],
    metrics: {
      total_return_pct: 5,
      total_return_usd: 500,
      annualized_return: 0.05,
      sharpe: 1.2,
      max_drawdown: -0.1,
      win_rate: 0.5,
      n_trades: 2,
      n_days: 20,
    },
    benchmark: {
      name: "SPY",
      total_return_pct: 3,
      total_return_usd: 300,
      sharpe: 1,
      max_drawdown: -0.05,
    },
    ...overrides,
  };
}

function makeTrade(overrides: Partial<SimTrade>): SimTrade {
  return {
    date: "2026-11-18",
    symbol: "AAPL",
    action: "buy",
    side: "buy",
    shares: 10,
    price: 200,
    dollar_amount: 2000,
    reason_top3: [],
    ...overrides,
  };
}

function makeGroup(results: Array<{ id: string; result: SimResult; fitness?: number }>): SimGroupResponse {
  return {
    runs: results.map(({ id, result, fitness }) => ({
      id,
      label: id,
      status: "done",
      progress_pct: 100,
      partial_equity_curve: [],
      latest_pnl_usd: 0,
      sharpe: result.metrics.sharpe,
      fitness: fitness ?? null,
      error: null,
      result,
    })),
    best_sharpe: null,
    winner: null,
    all_done: true,
  };
}

describe("simulator result helpers", () => {
  it("selects the GA winner by fitness", () => {
    const gaWinner = makeResult({ metrics: { ...makeResult().metrics, sharpe: 0.4 }, ga: { fitness: 2.5 } });
    const highSharpe = makeResult({ metrics: { ...makeResult().metrics, sharpe: 3.1 } });

    const winner = selectWinnerFromGroup(makeGroup([
      { id: "high-sharpe", result: highSharpe },
      { id: "ga", result: gaWinner, fitness: 2.5 },
    ]));

    expect(winner?.runId).toBe("ga");
    expect(winner?.selectionBasis).toBe("fitness");
    expect(winnerScoreLabel(winner)).toBe("Fitness 2.500");
  });

  it("selects a population winner by Sharpe when fitness is absent", () => {
    const low = makeResult();
    const high = makeResult({ metrics: { ...makeResult().metrics, sharpe: 2.4 } });

    const winner = selectWinnerFromGroup(makeGroup([
      { id: "low", result: low },
      { id: "high", result: high },
    ]));

    expect(winner?.runId).toBe("high");
    expect(winner?.selectionBasis).toBe("sharpe");
  });

  it("groups final rebalance trades into actionable instructions", () => {
    const result = makeResult({
      trades: [
        makeTrade({ date: "2026-11-17", symbol: "OLD", shares: 5 }),
        makeTrade({ date: "2026-11-18", symbol: "AAPL", shares: 4, price: 210, dollar_amount: 840 }),
        makeTrade({ date: "2026-11-18", symbol: "AAPL", shares: 6, price: 220, dollar_amount: 1320 }),
        makeTrade({ date: "2026-11-18", symbol: "MSFT", action: "sell", side: "sell_short", shares: 3, price: 400, dollar_amount: 1200 }),
      ],
    });

    const orders = deriveOrderInstructions(result);

    expect(orders).toHaveLength(2);
    expect(orders[0]).toMatchObject({ symbol: "AAPL", side: "BUY", shares: 10 });
    expect(orders[0].referencePrice).toBeCloseTo(216);
    expect(orders[1]).toMatchObject({ symbol: "MSFT", side: "SELL_SHORT", shares: 3 });
  });

  it("falls back to final positions when no final-day trades exist", () => {
    const result = makeResult({
      final_positions: [
        { symbol: "AAPL", shares: 7, current_price: 190, market_value_usd: 1330, unrealized_pnl_usd: 0 },
        { symbol: "TSLA", shares: -2, current_price: 250, market_value_usd: -500, unrealized_pnl_usd: 0 },
      ],
    });

    const orders = deriveOrderInstructions(result);

    expect(orders.map((order) => order.side)).toEqual(["BUY", "SELL_SHORT"]);
    expect(orders[0].shares).toBe(7);
    expect(orders[1].shares).toBe(2);
  });

  it("groups every buy and sell by execution day", () => {
    const result = makeResult({
      trades: [
        makeTrade({ date: "2026-11-19", symbol: "AAPL", shares: 2, price: 200, dollar_amount: 400 }),
        makeTrade({ date: "2026-11-18", symbol: "MSFT", action: "sell", side: "sell", shares: 1, price: 500, dollar_amount: 500 }),
        makeTrade({ date: "2026-11-18", symbol: "AAPL", shares: 3, price: 210, dollar_amount: 630 }),
        makeTrade({ date: "2026-11-18", symbol: "AAPL", shares: 1, price: 220, dollar_amount: 220 }),
      ],
    });

    const days = groupOrderInstructionsByDay(result);

    expect(days.map((day) => day.date)).toEqual(["2026-11-18", "2026-11-19"]);
    expect(days[0].orders.map((order) => order.symbol)).toEqual(["AAPL", "MSFT"]);
    expect(days[0].orders[0]).toMatchObject({ side: "BUY", shares: 4 });
    expect(days[1].orders[0]).toMatchObject({ side: "BUY", shares: 2 });
  });
});
