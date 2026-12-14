"""TradingEnv - gymnasium.Env for portfolio allocation over a fixed budget.

Observation space: flat vector of (NxF ticker features, N portfolio weights, 3 market context).
Action space: continuous allocations in [0,1] (no-shorts) or [-1,1] (shorts enabled).
Reward: portfolio_return - λ_cost x turnover - λ_dd x drawdown.
"""
from __future__ import annotations

import logging
from typing import Any

import numpy as np

try:
    import gymnasium as gym
    from gymnasium import spaces
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "gymnasium is required for the RL simulator. "
        "Install it with: uv pip install 'gymnasium>=1.0,<2.0'"
    ) from exc

from app.ml.rl.data_loader import RLDataset

log = logging.getLogger(__name__)

COST_BPS_DEFAULT = 10  # transaction cost in basis points


class TradingEnv(gym.Env):
    """Single-user portfolio trading environment.

    Parameters
    ----------
    dataset : RLDataset
        Pre-loaded feature/price data for all symbols.
    start : str
        First trading date to include (YYYY-MM-DD).
    end : str
        Last trading date to include (YYYY-MM-DD).
    initial_capital : float
        Starting budget in dollars.
    allow_shorts : bool
        If True, negative allocations are allowed (abs-sum <= 1.5).
    cost_bps : int
        Round-trip transaction cost in basis points (e.g. 10 = 0.10%).
    lambda_cost : float
        Turnover penalty weight.
    lambda_dd : float
        Drawdown penalty weight.
    seq_len : int
        Number of days in the LSTM observation sequence (not used here - data_loader handles).
    """

    metadata = {"render_modes": []}

    def __init__(
        self,
        dataset: RLDataset,
        start: str,
        end: str,
        initial_capital: float = 10_000.0,
        allow_shorts: bool = False,
        cost_bps: int = COST_BPS_DEFAULT,
        lambda_cost: float = 0.001,
        lambda_dd: float = 0.01,
        forecast_engine: Any = None,
    ) -> None:
        super().__init__()
        self.dataset = dataset
        self.symbols = dataset.symbols
        self.n = len(self.symbols)
        self.feature_dim = dataset.feature_dim
        self.initial_capital = initial_capital
        self.allow_shorts = allow_shorts
        self.cost_bps = cost_bps
        self.lambda_cost = lambda_cost
        self.lambda_dd = lambda_dd
        # SyntheticPriceEngine for forecast mode; None -> real historical data
        self.forecast_engine = forecast_engine

        # In forecast mode, dates come from the engine's trading calendar;
        # in backtest mode, they come from the dataset's common_dates.
        if forecast_engine is not None:
            self.dates = [d for d in forecast_engine.dates if start <= d <= end]
        else:
            self.dates = [d for d in dataset.common_dates if start <= d <= end]
        if len(self.dates) < 2:
            raise ValueError(f"TradingEnv: fewer than 2 common trading days in [{start}, {end}]")

        # Observation dim: NxF ticker features + N portfolio weights + 3 market context
        self.obs_dim = self.n * self.feature_dim + self.n + 3
        # Action dim: N tickers + 1 cash slot
        self.action_dim = self.n + 1

        low_obs = np.full(self.obs_dim, -20.0, dtype=np.float32)
        high_obs = np.full(self.obs_dim, 20.0, dtype=np.float32)
        self.observation_space = spaces.Box(low_obs, high_obs, dtype=np.float32)

        if allow_shorts:
            self.action_space = spaces.Box(-1.0, 1.0, shape=(self.action_dim,), dtype=np.float32)
        else:
            self.action_space = spaces.Box(0.0, 1.0, shape=(self.action_dim,), dtype=np.float32)

        self._reset_state()

    # ------------------------------------------------------------------
    def _reset_state(self) -> None:
        self._step_idx = 0
        self.capital = self.initial_capital
        self.cash = self.initial_capital
        self.shares: np.ndarray = np.zeros(self.n, dtype=np.float64)
        self.peak_value = self.initial_capital
        self._prev_weights = np.zeros(self.action_dim, dtype=np.float32)
        self._prev_weights[-1] = 1.0  # start fully in cash

    def reset(self, *, seed: int | None = None, options: dict | None = None) -> tuple[np.ndarray, dict]:
        super().reset(seed=seed)
        self._reset_state()
        return self._obs(), {}

    def step(self, action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict]:
        date = self.dates[self._step_idx]
        prices = self._prices_at(date)  # current prices for execution
        weights = self._project(action)

        # Portfolio value before rebalance
        portfolio_value = self.cash + float(np.sum(self.shares * prices))
        if portfolio_value <= 0:
            portfolio_value = 1.0

        # Target dollar allocations (tickers only; last slot = cash)
        ticker_weights = weights[: self.n]
        cash_weight = weights[-1]
        target_values = ticker_weights * portfolio_value
        target_cash = cash_weight * portfolio_value

        # Compute trades
        current_values = self.shares * prices
        delta_values = target_values - current_values  # positive = buy, negative = sell

        # Transaction costs (one-way)
        turnover = float(np.sum(np.abs(delta_values))) / portfolio_value
        cost = turnover * (self.cost_bps / 10_000.0) * portfolio_value

        # Execute trades
        new_shares = target_values / np.where(prices > 0, prices, 1.0)
        self.shares = new_shares
        self.cash = max(0.0, target_cash - cost)

        # Advance to next day
        self._step_idx += 1
        done = self._step_idx >= len(self.dates)
        truncated = False

        if not done:
            next_date = self.dates[self._step_idx]
            next_prices = self._prices_at(next_date)
        else:
            next_prices = prices

        new_portfolio_value = self.cash + float(np.sum(self.shares * next_prices))
        port_return = (new_portfolio_value - portfolio_value) / portfolio_value

        # Drawdown penalty
        self.peak_value = max(self.peak_value, new_portfolio_value)
        drawdown_pct = max(0.0, (self.peak_value - new_portfolio_value) / self.peak_value)

        reward = float(port_return - self.lambda_cost * turnover - self.lambda_dd * drawdown_pct)

        self._prev_weights = weights.copy()

        info: dict[str, Any] = {
            "date": date,
            "portfolio_value_usd": round(new_portfolio_value, 2),
            "cash_usd": round(self.cash, 2),
            "portfolio_return": port_return,
            "turnover": turnover,
            "cost_usd": round(cost, 2),
            "drawdown_pct": drawdown_pct,
            "shares": {sym: float(self.shares[i]) for i, sym in enumerate(self.symbols)},
            "prices": {sym: float(next_prices[i]) for i, sym in enumerate(self.symbols)},
            "weights": {sym: float(ticker_weights[i]) for i, sym in enumerate(self.symbols)},
        }
        return self._obs(), reward, done, truncated, info

    # ------------------------------------------------------------------
    def _obs(self) -> np.ndarray:
        idx = min(self._step_idx, len(self.dates) - 1)
        date = self.dates[idx]
        obs = np.zeros(self.obs_dim, dtype=np.float32)

        # Ticker feature blocks - forecast engine takes priority when active
        for i, sym in enumerate(self.symbols):
            feat_start = i * self.feature_dim
            if self.forecast_engine is not None:
                feats = self.forecast_engine.get_features(sym)
                if feats is not None:
                    obs[feat_start: feat_start + self.feature_dim] = feats[: self.feature_dim]
            else:
                sd = self.dataset.data.get(sym)
                if sd is None or date not in set(sd.dates):
                    continue
                di = sd.dates.index(date)
                obs[feat_start: feat_start + self.feature_dim] = sd.features[di]

        # Portfolio weights (ticker portion of previous allocation)
        prices = self._prices_at(date)
        total = self.cash + float(np.sum(self.shares * prices))
        if total > 0:
            port_weights = self.shares * prices / total
        else:
            port_weights = np.zeros(self.n, dtype=np.float32)
        offset = self.n * self.feature_dim
        obs[offset: offset + self.n] = port_weights.astype(np.float32)

        # Market context (3): VIX pct, yield curve, SPY 20-day return - from macro in features
        # These are embedded in the ticker feature block already (macro_ columns); zeros are fine here.
        return obs

    def _prices_at(self, date: str) -> np.ndarray:
        prices = np.ones(self.n, dtype=np.float64)
        # Forecast engine provides synthetic prices for future dates
        if self.forecast_engine is not None:
            for i, sym in enumerate(self.symbols):
                p = self.forecast_engine.get_price(sym, date)
                if p is not None and p > 0:
                    prices[i] = p
            return prices
        # Backtest mode: use real historical closes
        for i, sym in enumerate(self.symbols):
            sd = self.dataset.data.get(sym)
            if sd is None:
                continue
            if date in set(sd.dates):
                di = sd.dates.index(date)
                p = float(sd.closes[di])
                if p > 0:
                    prices[i] = p
        return prices

    def _project(self, action: np.ndarray) -> np.ndarray:
        """Project raw action to valid allocation weights summing to 1."""
        a = np.array(action, dtype=np.float32)
        if self.allow_shorts:
            # Clamp to [-1, 1], ensure abs-sum <= 1.5, preserve cash slot >= 0
            a = np.clip(a, -1.0, 1.0)
            a[-1] = max(0.0, a[-1])  # cash can't be negative
            abs_sum = np.sum(np.abs(a))
            if abs_sum > 1.5:
                a = a * 1.5 / abs_sum
            # Normalize remaining to sum to 1
            total = np.sum(np.abs(a[:-1])) + a[-1]
            if total > 0:
                a = a / total
            else:
                a[-1] = 1.0
        else:
            a = np.clip(a, 0.0, 1.0)
            s = a.sum()
            if s > 0:
                a = a / s
            else:
                a[-1] = 1.0
        return a

    def portfolio_value(self) -> float:
        if not self.dates:
            return self.initial_capital
        idx = min(self._step_idx, len(self.dates) - 1)
        date = self.dates[idx]
        prices = self._prices_at(date)
        return self.cash + float(np.sum(self.shares * prices))
