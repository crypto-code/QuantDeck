from __future__ import annotations

from collections import deque
from typing import Any

import numpy as np

try:
    import gymnasium as gym
    from gymnasium import spaces
except ImportError as exc:
    raise ImportError(
        "gymnasium is required for the RL simulator. "
        "Install it with: uv pip install 'gymnasium>=1.0,<2.0'"
    ) from exc

from app.ml.rl.data_loader import RLDataset


class InvestorTradingEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(
        self,
        dataset: RLDataset,
        start: str,
        end: str,
        initial_capital: float = 10_000.0,
        allow_shorts: bool = False,
        cost_bps: int = 10,
        lambda_cost: float = 0.001,
        lambda_dd: float = 0.01,
        forecast_engine: Any = None,
        max_gross_leverage: float | None = None,
        maintenance_margin: float = 0.30,
        slippage_bps: float = 0.0,
        borrow_fee_bps: float = 0.0,
        initial_cash: float | None = None,
        initial_positions: dict[str, dict] | None = None,
    ) -> None:
        super().__init__()
        self.dataset = dataset
        self.symbols = list(dataset.symbols)
        self.n = len(self.symbols)
        self.feature_dim = dataset.feature_dim
        self.initial_capital = float(initial_capital)
        self.initial_cash = float(initial_cash if initial_cash is not None else initial_capital)
        self.initial_positions = {
            str(sym): dict(pos)
            for sym, pos in (initial_positions or {}).items()
            if str(sym) in self.symbols
        }
        self.allow_shorts = bool(allow_shorts)
        self.cost_bps = int(cost_bps)
        self.lambda_cost = float(lambda_cost)
        self.lambda_dd = float(lambda_dd)
        self.forecast_engine = forecast_engine
        self.max_gross_leverage = float(
            max_gross_leverage if max_gross_leverage is not None else (1.5 if allow_shorts else 1.0)
        )
        self.maintenance_margin = float(maintenance_margin)
        self.slippage_bps = float(slippage_bps)
        self.borrow_fee_bps = float(borrow_fee_bps)
        self.fee_rate = self.cost_bps / 10_000.0
        self.slippage_rate = self.slippage_bps / 10_000.0
        self.borrow_rate = self.borrow_fee_bps / 10_000.0

        if forecast_engine is not None:
            self.dates = [d for d in forecast_engine.dates if start <= d <= end]
        else:
            self.dates = [d for d in dataset.common_dates if start <= d <= end]
        if len(self.dates) < 2:
            raise ValueError(f"InvestorTradingEnv: fewer than 2 common trading days in [{start}, {end}]")

        self.obs_dim = self.n * self.feature_dim + self.n + 3
        self.action_dim = self.n + 1
        low_obs = np.full(self.obs_dim, -20.0, dtype=np.float32)
        high_obs = np.full(self.obs_dim, 20.0, dtype=np.float32)
        self.observation_space = spaces.Box(low_obs, high_obs, dtype=np.float32)
        if allow_shorts:
            self.action_space = spaces.Box(-1.0, 1.0, shape=(self.action_dim,), dtype=np.float32)
        else:
            self.action_space = spaces.Box(0.0, 1.0, shape=(self.action_dim,), dtype=np.float32)

        self._reset_state()

    def _reset_state(self) -> None:
        self._step_idx = 0
        self.cash = self.initial_cash
        self.shares = np.zeros(self.n, dtype=np.int64)
        self.lots: dict[str, deque[list[Any]]] = {sym: deque() for sym in self.symbols}
        for sym, pos in self.initial_positions.items():
            idx = self.symbols.index(sym)
            qty = max(0, int(round(float(pos.get("shares") or 0.0))))
            if qty <= 0:
                continue
            self.shares[idx] = qty
            basis = pos.get("cost_basis")
            try:
                basis_value = float(basis) if basis is not None and np.isfinite(float(basis)) else None
            except (TypeError, ValueError):
                basis_value = None
            if basis_value is None or basis_value <= 0:
                basis_value = float(self._prices_at(self.dates[0])[idx])
            self.lots[sym].append([qty, basis_value])
        start_prices = self._prices_at(self.dates[0])
        self.starting_equity_usd = float(self.cash + np.sum(self.shares.astype(np.float64) * start_prices))
        self.capital = self.starting_equity_usd
        self.peak_value = self.starting_equity_usd
        self.realized_pnl = 0.0
        self.realized_wins = 0
        self.realized_losses = 0

    def reset(self, *, seed: int | None = None, options: dict | None = None) -> tuple[np.ndarray, dict]:
        super().reset(seed=seed)
        self._reset_state()
        return self._obs(), {}

    def step(self, action: Any) -> tuple[np.ndarray, float, bool, bool, dict]:
        decision_date = self.dates[self._step_idx]
        exec_idx = min(self._step_idx + 1, len(self.dates) - 1)
        exec_date = self.dates[exec_idx]
        decision_prices = self._prices_at(decision_date)
        exec_prices = self._open_prices_at(exec_date)
        equity_before = self._equity(decision_prices)

        orders = self._normalize_action(action, decision_prices, equity_before)
        fills, turnover, realized_delta, fees, borrow_fees = self._execute(orders, exec_prices, equity_before)
        self.realized_pnl += realized_delta

        close_prices = self._prices_at(exec_date)
        equity_after = self._equity(close_prices)
        self.peak_value = max(self.peak_value, equity_after)
        drawdown = max(0.0, (self.peak_value - equity_after) / max(self.peak_value, 1.0))
        port_return = (equity_after - equity_before) / max(equity_before, 1.0)
        reward = float(port_return - self.lambda_cost * turnover - self.lambda_dd * drawdown)

        self._step_idx += 1
        done = self._step_idx >= len(self.dates)
        info: dict[str, Any] = {
            "date": decision_date,
            "execution_date": exec_date,
            "portfolio_value_usd": round(equity_after, 2),
            "cash_usd": round(self.cash, 2),
            "portfolio_return": port_return,
            "turnover": turnover,
            "cost_usd": round(fees + borrow_fees, 2),
            "fee_usd": round(fees, 2),
            "borrow_fee_usd": round(borrow_fees, 2),
            "drawdown_pct": drawdown,
            "orders": fills,
            "prices": {sym: float(close_prices[i]) for i, sym in enumerate(self.symbols)},
            "execution_prices": {sym: float(exec_prices[i]) for i, sym in enumerate(self.symbols)},
            "shares": {sym: int(self.shares[i]) for i, sym in enumerate(self.symbols)},
            "realized_pnl_usd": round(self.realized_pnl, 2),
            "realized_wins": self.realized_wins,
            "realized_losses": self.realized_losses,
        }
        return self._obs(), reward, done, False, info

    def portfolio_value(self) -> float:
        if not self.dates:
            return self.initial_capital
        idx = min(self._step_idx, len(self.dates) - 1)
        return self._equity(self._prices_at(self.dates[idx]))

    def _equity(self, prices: np.ndarray) -> float:
        return float(self.cash + np.sum(self.shares.astype(np.float64) * prices))

    def _gross(self, prices: np.ndarray) -> float:
        return float(np.sum(np.abs(self.shares.astype(np.float64) * prices)))

    def _margin_ok(self, cash: float, shares: np.ndarray, prices: np.ndarray) -> bool:
        equity = float(cash + np.sum(shares.astype(np.float64) * prices))
        if equity <= 0:
            return False
        gross = float(np.sum(np.abs(shares.astype(np.float64) * prices)))
        if gross > self.max_gross_leverage * equity:
            return False
        if self.allow_shorts and gross > 0 and equity / gross < self.maintenance_margin:
            return False
        if not self.allow_shorts and (np.any(shares < 0) or cash < 0):
            return False
        return True

    def _normalize_action(self, action: Any, prices: np.ndarray, equity: float) -> list[dict[str, Any]]:
        if isinstance(action, dict):
            explicit = action.get("orders")
            if explicit:
                orders: list[dict[str, Any]] = []
                for order in explicit:
                    sym = str(order.get("symbol", ""))
                    if sym not in self.symbols:
                        continue
                    side = str(order.get("side", "hold"))
                    qty = int(order.get("shares", 0))
                    idx = self.symbols.index(sym)
                    current = int(self.shares[idx])
                    if side == "sell":
                        qty = min(qty, max(0, current))
                    elif side == "buy_to_cover":
                        qty = min(qty, max(0, -current))
                    elif side == "sell_short" and not self.allow_shorts:
                        qty = 0
                    if side in {"buy", "sell", "sell_short", "buy_to_cover"} and qty > 0:
                        orders.append({"symbol": sym, "side": side, "shares": qty})
                return orders
            raw = action.get("target_weights")
            if raw is None:
                raw = action.get("targets")
            if raw is None:
                return []
            action = raw

        targets = np.asarray(action, dtype=np.float32)
        if targets.ndim > 1:
            targets = targets.reshape(-1)
        if len(targets) < self.n:
            return []

        orders = []
        for i, sym in enumerate(self.symbols):
            target_weight = float(targets[i])
            if not np.isfinite(target_weight):
                continue
            if not self.allow_shorts:
                target_weight = max(0.0, min(1.0, target_weight))
            else:
                target_weight = max(-1.0, min(1.0, target_weight))
            price = max(float(prices[i]), 1e-9)
            desired = int(target_weight * max(equity, 0.0) / price)
            current = int(self.shares[i])
            if desired == current:
                continue
            if desired > current:
                qty = desired - current
                if current < 0:
                    orders.append({"symbol": sym, "side": "buy_to_cover", "shares": min(qty, -current)})
                    qty = max(0, qty - min(qty, -current))
                if qty > 0:
                    orders.append({"symbol": sym, "side": "sell_short" if desired < 0 else "buy", "shares": qty})
            else:
                qty = current - desired
                if current > 0:
                    orders.append({"symbol": sym, "side": "sell", "shares": min(qty, current)})
                    qty = max(0, qty - min(qty, current))
                if qty > 0 and self.allow_shorts:
                    orders.append({"symbol": sym, "side": "sell_short", "shares": qty})
        return orders

    def _execute(
        self,
        orders: list[dict[str, Any]],
        prices: np.ndarray,
        equity_before: float,
    ) -> tuple[list[dict[str, Any]], float, float, float, float]:
        fills: list[dict[str, Any]] = []
        turnover_notional = 0.0
        fees = 0.0
        borrow_fees = 0.0
        realized_delta = 0.0

        for order in orders:
            idx = self.symbols.index(order["symbol"])
            side = order["side"]
            qty = int(order["shares"])
            if qty <= 0:
                continue

            base_price = float(prices[idx])
            is_buy = side in {"buy", "buy_to_cover"}
            fill_price = base_price * (1.0 + self.slippage_rate if is_buy else 1.0 - self.slippage_rate)
            fill_price = max(fill_price, 0.01)

            if side == "buy":
                affordable = int(self.cash / (fill_price * (1.0 + self.fee_rate)))
                qty = min(qty, max(0, affordable))
            elif side == "buy_to_cover":
                qty = min(qty, max(0, -int(self.shares[idx])))
                affordable = int(self.cash / (fill_price * (1.0 + self.fee_rate)))
                qty = min(qty, max(0, affordable))
            elif side == "sell":
                qty = min(qty, max(0, int(self.shares[idx])))
            elif side == "sell_short":
                if not self.allow_shorts:
                    qty = 0

            if qty <= 0:
                fills.append({
                    "symbol": order["symbol"],
                    "side": side,
                    "requested_shares": int(order["shares"]),
                    "filled_shares": 0,
                    "fill_price": round(fill_price, 4),
                    "status": "rejected",
                    "reason": "constraint",
                })
                continue

            trial_shares = self.shares.copy()
            if side in {"buy", "buy_to_cover"}:
                trial_shares[idx] += qty
            else:
                trial_shares[idx] -= qty
            trial_cash = self._cash_after(self.cash, side, qty, fill_price)
            if not self._margin_ok(trial_cash, trial_shares, prices):
                fills.append({
                    "symbol": order["symbol"],
                    "side": side,
                    "requested_shares": int(order["shares"]),
                    "filled_shares": 0,
                    "fill_price": round(fill_price, 4),
                    "status": "rejected",
                    "reason": "margin",
                })
                continue

            order_fee = qty * fill_price * self.fee_rate
            fee_share = order_fee / qty
            if side in {"buy", "buy_to_cover"}:
                realized_delta += self._open_or_reduce(order["symbol"], qty, fill_price, 1, fee_share)
            else:
                realized_delta += self._open_or_reduce(order["symbol"], qty, fill_price, -1, fee_share)

            self.cash = trial_cash
            self.shares = trial_shares
            fees += order_fee
            turnover_notional += qty * fill_price
            if self.allow_shorts and self.shares[idx] < 0:
                borrow_fees += abs(int(self.shares[idx])) * base_price * self.borrow_rate / 252.0
                self.cash -= abs(int(self.shares[idx])) * base_price * self.borrow_rate / 252.0

            fills.append({
                "symbol": order["symbol"],
                "side": side,
                "requested_shares": int(order["shares"]),
                "filled_shares": qty,
                "fill_price": round(fill_price, 4),
                "status": "filled",
                "reason": "",
            })

        return fills, turnover_notional / max(equity_before, 1.0), realized_delta, fees, borrow_fees

    def _cash_after(self, cash: float, side: str, qty: int, price: float) -> float:
        notional = qty * price
        fee = notional * self.fee_rate
        if side in {"buy", "buy_to_cover"}:
            return cash - notional - fee
        return cash + notional - fee

    def _open_or_reduce(self, symbol: str, qty: int, price: float, direction: int, fee_share: float) -> float:
        lots = self.lots[symbol]
        realized = 0.0
        remaining = qty
        for lot in list(lots):
            if remaining <= 0:
                break
            if int(lot[0]) == 0 or np.sign(lot[0]) != -direction:
                continue
            close_qty = min(remaining, abs(int(lot[0])))
            open_price = float(lot[1])
            pnl = (price - open_price) * close_qty * (1 if direction < 0 else -1) - fee_share * close_qty
            realized += pnl
            if pnl > 0:
                self.realized_wins += 1
            elif pnl < 0:
                self.realized_losses += 1
            lot[0] = lot[0] + direction * close_qty
            remaining -= close_qty
        self.lots[symbol] = deque(lot for lot in lots if int(lot[0]) != 0)
        if remaining > 0:
            self.lots[symbol].append([direction * remaining, price])
        return realized

    def _obs(self) -> np.ndarray:
        idx = min(self._step_idx, len(self.dates) - 1)
        date = self.dates[idx]
        obs = np.zeros(self.obs_dim, dtype=np.float32)

        for i, sym in enumerate(self.symbols):
            start = i * self.feature_dim
            feats: np.ndarray | None = None
            if self.forecast_engine is not None and hasattr(self.forecast_engine, "get_features"):
                feats = self.forecast_engine.get_features(sym, date)
            elif self.forecast_engine is not None:
                feats = self.forecast_engine.get_features(sym)
            if feats is None and self.forecast_engine is None:
                sd = self.dataset.data.get(sym)
                if sd is not None and date in set(sd.dates):
                    feats = sd.features[sd.dates.index(date)]
            if feats is not None:
                obs[start:start + self.feature_dim] = np.asarray(feats, dtype=np.float32)[:self.feature_dim]

        prices = self._prices_at(date)
        total = self._equity(prices)
        if total > 0:
            port_weights = self.shares.astype(np.float32) * prices.astype(np.float32) / total
        else:
            port_weights = np.zeros(self.n, dtype=np.float32)
        offset = self.n * self.feature_dim
        obs[offset:offset + self.n] = port_weights
        return obs

    def _prices_at(self, date: str) -> np.ndarray:
        prices = np.ones(self.n, dtype=np.float64)
        for i, sym in enumerate(self.symbols):
            price = None
            if self.forecast_engine is not None:
                price = self.forecast_engine.get_price(sym, date)
            else:
                sd = self.dataset.data.get(sym)
                if sd is not None and date in set(sd.dates):
                    price = float(sd.closes[sd.dates.index(date)])
            if price is not None and price > 0:
                prices[i] = float(price)
        return prices

    def _open_prices_at(self, date: str) -> np.ndarray:
        prices = np.ones(self.n, dtype=np.float64)
        for i, sym in enumerate(self.symbols):
            price = None
            if self.forecast_engine is not None and hasattr(self.forecast_engine, "get_open"):
                price = self.forecast_engine.get_open(sym, date)
            elif self.forecast_engine is not None:
                price = self.forecast_engine.get_price(sym, date)
            else:
                sd = self.dataset.data.get(sym)
                if sd is not None and date in set(sd.dates):
                    price = float(sd.opens[sd.dates.index(date)])
            if price is not None and price > 0:
                prices[i] = float(price)
        return prices
