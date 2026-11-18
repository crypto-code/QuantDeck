"""Tests for RL simulation pipeline: equity curve fields, trade datetime, pacing, and agent fallback."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.ml.rl.data_loader import load_rl_dataset, SymbolData, RLDataset
from app.ml.rl.simulate import run_simulation, _random_market_time
from app.ml.rl.rule_agent import MomentumAgent
from pathlib import Path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_dataset(n_days: int = 30, n_syms: int = 2) -> RLDataset:
    """Build a minimal RLDataset from synthetic price data."""
    base = pd.Timestamp("2026-01-02")
    dates = [str((base + pd.tseries.offsets.BDay(i)).date()) for i in range(n_days)]
    feature_cols = ["ret_1", "ret_5", "vol_20"]
    sym_data: dict[str, SymbolData] = {}
    all_symbols = ["AAPL", "MSFT", "SPY"][:n_syms + 1]  # always include SPY
    for sym in all_symbols:
        rng = np.random.default_rng(42 + hash(sym) % 100)
        closes = np.cumprod(1 + rng.normal(0.001, 0.01, n_days)).astype(np.float32) * 150.0
        opens = closes * rng.uniform(0.998, 1.002, n_days).astype(np.float32)
        feats = rng.normal(0, 1, (n_days, len(feature_cols))).astype(np.float32)
        sym_data[sym] = SymbolData(
            symbol=sym,
            dates=dates,
            features=feats,
            closes=closes,
            opens=opens,
            feature_names=feature_cols,
        )
    common = dates
    return RLDataset(
        symbols=all_symbols,
        data=sym_data,
        common_dates=common,
        feature_dim=len(feature_cols),
        feature_names=feature_cols,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_random_market_time_format():
    t = _random_market_time("2026-11-18")
    assert t.startswith("2026-11-18T"), t
    parts = t.split("T")
    assert len(parts) == 2
    h, m, s = (int(x) for x in parts[1].split(":"))
    assert 9 <= h <= 15
    assert 0 <= m <= 59
    assert 0 <= s <= 59


def test_simulate_equity_curve_has_new_fields():
    ds = _make_dataset(n_days=30)
    agent_path = Path("/nonexistent/agent.pt")  # triggers MomentumAgent fallback

    result = run_simulation(
        dataset=ds,
        agent_path=agent_path,
        start=ds.common_dates[0],
        end=ds.common_dates[-1],
        initial_capital=5000.0,
        animate_delay_s=0.0,  # no sleep in tests
    )

    assert result["agent_type"] == "rule_based"
    curve = result["equity_curve"]
    assert len(curve) >= 1

    # Every equity point should have datetime and symbol_prices
    for pt in curve:
        assert "datetime" in pt, f"Missing datetime in {pt}"
        assert pt["datetime"].endswith("T16:00:00"), pt["datetime"]
        assert "symbol_prices" in pt, f"Missing symbol_prices in {pt}"
        assert isinstance(pt["symbol_prices"], dict)
        assert len(pt["symbol_prices"]) > 0
        # All prices should be positive
        for sym, price in pt["symbol_prices"].items():
            assert price > 0, f"{sym} price {price} not positive"


def test_simulate_trades_have_datetime():
    ds = _make_dataset(n_days=30)
    agent_path = Path("/nonexistent/agent.pt")

    result = run_simulation(
        dataset=ds,
        agent_path=agent_path,
        start=ds.common_dates[0],
        end=ds.common_dates[-1],
        initial_capital=5000.0,
        animate_delay_s=0.0,
    )

    for trade in result["trades"]:
        assert "datetime" in trade, f"Trade missing datetime: {trade}"
        # datetime should be intraday (not 16:00:00)
        t = trade["datetime"]
        assert "T" in t
        h = int(t.split("T")[1].split(":")[0])
        assert 9 <= h <= 15, f"Trade hour {h} outside market hours"


def test_simulate_progress_callback_called():
    ds = _make_dataset(n_days=25)
    agent_path = Path("/nonexistent/agent.pt")

    calls: list[dict] = []

    def cb(pct, msg, **kwargs):
        calls.append({
            "pct": pct,
            "has_curve": len(kwargs.get("equity_curve", [])) > 0,
            "has_trades": "trades" in kwargs,
        })

    # With animate_delay_s=0 and n_dates=25, callback every max(1, 25//20)=1 step
    run_simulation(
        dataset=ds,
        agent_path=agent_path,
        start=ds.common_dates[0],
        end=ds.common_dates[-1],
        initial_capital=5000.0,
        animate_delay_s=0.0,
        progress_callback=cb,
    )

    assert len(calls) > 0, "progress_callback was never called"
    # All calls should pass equity_curve and trades kwargs
    for call in calls:
        assert call["has_curve"], "equity_curve not passed in callback"
        assert call["has_trades"], "trades not passed in callback"
    # Progress should be monotonically non-decreasing
    pcts = [c["pct"] for c in calls]
    assert pcts == sorted(pcts), f"Progress not monotonic: {pcts}"


def test_momentum_agent_no_negative_allocations():
    n = 5
    agent = MomentumAgent(n_tickers=n, feature_dim=10)
    rng = np.random.default_rng(0)
    obs = rng.normal(0, 1, n * 10 + n + 3).astype(np.float32)
    action = agent.select_action(obs)
    assert action.shape == (n + 1,)
    assert np.all(action >= 0), f"Negative allocations: {action}"
    assert abs(action.sum() - 1.0) < 1e-5, f"Does not sum to 1: {action.sum()}"


def test_simulate_symbol_prices_match_symbols():
    """symbol_prices keys should be exactly the dataset's symbols."""
    ds = _make_dataset(n_days=22)
    agent_path = Path("/nonexistent/agent.pt")

    result = run_simulation(
        dataset=ds,
        agent_path=agent_path,
        start=ds.common_dates[0],
        end=ds.common_dates[-1],
        initial_capital=10000.0,
        animate_delay_s=0.0,
    )

    for pt in result["equity_curve"]:
        prices = pt.get("symbol_prices", {})
        for sym in ds.symbols:
            assert sym in prices, f"Symbol {sym} missing from symbol_prices"


def test_simulate_metrics_present():
    ds = _make_dataset(n_days=22)
    agent_path = Path("/nonexistent/agent.pt")

    result = run_simulation(
        dataset=ds,
        agent_path=agent_path,
        start=ds.common_dates[0],
        end=ds.common_dates[-1],
        initial_capital=10000.0,
        animate_delay_s=0.0,
    )

    m = result["metrics"]
    for key in ("total_return_pct", "sharpe", "max_drawdown", "n_trades", "n_days"):
        assert key in m, f"Missing metric: {key}"
    assert m["n_days"] >= 1
