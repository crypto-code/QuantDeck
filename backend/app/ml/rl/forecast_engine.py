"""SyntheticPriceEngine - generate future price paths from H1 ensemble predictions.

For forecast mode: prices are simulated by chaining the ensemble's H1 expected return
as drift plus calibrated historical-volatility noise, so the RL agent sees a plausible
forward scenario rather than a replay of historical data.

price[t+1] = price[t] x (1 + H1_forecast[t] + ε[t])
ε[t] ~ N(0, σ_hist)   where σ_hist = 60-day realised daily vol
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

HISTORY_DAYS = 60   # days of real history used to compute realised volatility
SEED = 42           # reproducible noise for a given simulation run


def _next_trading_days(start: str, n: int) -> list[str]:
    """Return the next n business days (Mon-Fri) starting from start (inclusive)."""
    days: list[str] = []
    current = date.fromisoformat(start)
    while len(days) < n:
        if current.weekday() < 5:  # Mon=0 ... Fri=4
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _h1_prediction_from_dataset(sd, feature_names: list[str]) -> float:
    """Lightweight H1 prediction using the ML registry and last known feature vector.

    Loads tabular H1 ensemble models directly (no DB, no SHAP, no async).
    Falls back to 0.0 (neutral drift) if models are unavailable.
    """
    try:
        from app.ml import registry

        artifacts = registry.load_artifacts(horizon=1)
        models = artifacts.get("models", {})
        weights = artifacts.get("weights") or {}
        if not models:
            return 0.0

        last_feat = sd.features[-1]  # shape (F,)
        row_df = pd.DataFrame([last_feat], columns=feature_names)

        preds: dict[str, float] = {}
        for arch in ("ridge", "lightgbm", "histgb", "extratrees"):
            model = models.get(arch)
            if model is None:
                continue
            from app.ml import registry as _reg
            meta = _reg.arch_meta(arch, 1)
            if not meta:
                continue
            feat_cols = meta.get("feature_cols", feature_names)
            # Align columns: fill missing with 0
            x_df = row_df.reindex(columns=feat_cols, fill_value=0.0)
            x = x_df.to_numpy(dtype=np.float32)
            if x.shape[1] != len(feat_cols):
                continue
            try:
                val = float(model.predict(x)[0])
                if np.isfinite(val):
                    preds[arch] = val
            except Exception:
                pass

        if not preds:
            return 0.0

        # Weighted blend; fall back to equal weights
        if weights:
            total_w = sum(float(weights.get(a, 0.0)) for a in preds)
            if total_w > 0:
                blended = sum(float(weights.get(a, 0.0)) * v for a, v in preds.items()) / total_w
                return float(blended)
        return float(np.mean(list(preds.values())))

    except Exception as exc:
        log.debug("H1 prediction failed (%s), using 0 drift", exc)
        return 0.0


class SyntheticPriceEngine:
    """Pre-generates synthetic price paths for all symbols over [start, end].

    Parameters
    ----------
    dataset : RLDataset
        Pre-loaded real historical data (used for last real prices and vol).
    start : str
        First forecast date (YYYY-MM-DD). Should be close to or after today.
    end : str
        Last forecast date (YYYY-MM-DD).
    seed : int
        Random seed for reproducibility within a simulation run.
    """

    def __init__(self, dataset, start: str, end: str, seed: int = SEED) -> None:
        self.dataset = dataset
        self.start = start
        self.end = end

        # Build a trading-day calendar for [start, end]
        from pandas.tseries.offsets import BDay
        start_ts = pd.Timestamp(start)
        end_ts = pd.Timestamp(end)
        bdays = pd.date_range(start_ts, end_ts, freq=BDay())
        self.dates: list[str] = [str(d.date()) for d in bdays]

        if not self.dates:
            raise ValueError(f"SyntheticPriceEngine: no business days in [{start}, {end}]")

        n_days = len(self.dates)
        rng = np.random.default_rng(seed)

        # Per-symbol: price path + latest feature vector
        self._prices: dict[str, dict[str, float]] = {}   # {sym: {date: price}}
        self._features: dict[str, np.ndarray | None] = {}

        for sym in dataset.symbols:
            sd = dataset.data.get(sym)
            if sd is None or len(sd.closes) == 0:
                self._prices[sym] = {d: 1.0 for d in self.dates}
                self._features[sym] = None
                continue

            # Last known real close
            last_close = float(sd.closes[-1])
            if last_close <= 0:
                last_close = 1.0

            # Realised daily volatility (last HISTORY_DAYS closes)
            hist = sd.closes[-HISTORY_DAYS:].astype(np.float64)
            if len(hist) >= 2:
                daily_rets = np.diff(hist) / np.maximum(hist[:-1], 1e-9)
                vol = float(np.std(daily_rets))
            else:
                vol = 0.01  # 1% fallback

            # H1 expected return from ensemble (drift per day)
            drift = _h1_prediction_from_dataset(sd, dataset.feature_names)

            # Clip drift to avoid extreme paths (ensemble returns are fractional, e.g. 0.002)
            drift = float(np.clip(drift, -0.05, 0.05))

            # Simulate price path
            noise = rng.normal(0.0, vol, size=n_days)
            path: dict[str, float] = {}
            price = last_close
            for i, day in enumerate(self.dates):
                price = price * (1.0 + drift + noise[i])
                price = max(price, 0.01)  # floor to avoid negative prices
                path[day] = round(price, 4)

            self._prices[sym] = path
            # Store last real feature vector for obs
            self._features[sym] = sd.features[-1].copy()

        log.info(
            "SyntheticPriceEngine ready: %d symbols x %d days [%s -> %s]",
            len(dataset.symbols), n_days, start, end,
        )

    # ------------------------------------------------------------------
    def get_price(self, symbol: str, date: str) -> float | None:
        """Return the synthetic close price for symbol on date, or None if unavailable."""
        return self._prices.get(symbol, {}).get(date)

    def get_features(self, symbol: str) -> np.ndarray | None:
        """Return the last known (real) feature vector for symbol."""
        return self._features.get(symbol)
