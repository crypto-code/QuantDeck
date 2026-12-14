"""Pre-load all feature and price data for RL training into numpy arrays.

Loads once at construction time; no DB calls during rollout.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

FEATURE_VERSION = 1  # bump when feature schema changes to invalidate caches


@dataclass
class SymbolData:
    symbol: str
    dates: list[str]           # YYYY-MM-DD strings, trading days
    features: np.ndarray       # shape (T, F) - normalized feature matrix
    closes: np.ndarray         # shape (T,) - raw close prices
    opens: np.ndarray          # shape (T,) - open prices (execution price)
    feature_names: list[str]


@dataclass
class RLDataset:
    symbols: list[str]
    data: dict[str, SymbolData]  # symbol -> SymbolData
    common_dates: list[str]      # intersection of all symbols' trading dates
    feature_dim: int
    feature_names: list[str]
    macro_series: dict[str, np.ndarray] = field(default_factory=dict)  # macro_col -> aligned array


def load_rl_dataset(
    frames: dict[str, pd.DataFrame],
    feature_cols: list[str],
    start: str,
    end: str,
) -> RLDataset:
    """Build RLDataset from pre-loaded feature frames (one per symbol).

    `frames` maps symbol -> finalized feature frame (output of build_feature_frame).
    Only rows in [start, end] are kept.
    """
    if not frames:
        raise ValueError("No feature frames provided")

    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)

    all_dates: set[str] = set()
    symbol_data: dict[str, SymbolData] = {}
    symbols = sorted(frames.keys())

    for symbol, frame in frames.items():
        if frame is None or frame.empty:
            log.warning("Empty frame for %s - skipped", symbol)
            continue
        idx = pd.to_datetime(frame.index)
        mask = (idx >= start_ts) & (idx <= end_ts)
        sub = frame.loc[mask]
        if sub.empty:
            log.warning("No rows in [%s, %s] for %s", start, end, symbol)
            continue

        dates = [str(d)[:10] for d in sub.index]
        all_dates.update(dates)

        # Feature matrix - fill missing cols with 0
        feat_matrix = np.zeros((len(sub), len(feature_cols)), dtype=np.float32)
        for i, col in enumerate(feature_cols):
            if col in sub.columns:
                vals = pd.to_numeric(sub[col], errors="coerce").fillna(0.0).to_numpy(dtype=np.float32)
                feat_matrix[:, i] = vals

        closes = pd.to_numeric(sub.get("close", pd.Series(np.nan, index=sub.index)),
                               errors="coerce").ffill().fillna(0.0).to_numpy(dtype=np.float32)
        opens = pd.to_numeric(sub.get("open", pd.Series(np.nan, index=sub.index)),
                              errors="coerce").ffill().fillna(pd.Series(closes, index=sub.index)).to_numpy(dtype=np.float32)

        symbol_data[symbol] = SymbolData(
            symbol=symbol,
            dates=dates,
            features=feat_matrix,
            closes=closes,
            opens=opens,
            feature_names=feature_cols,
        )

    if not symbol_data:
        raise ValueError("All symbol frames were empty after date filtering")

    # Common dates: intersection of all loaded symbols
    common = sorted(
        d for d in all_dates
        if all(d in set(sd.dates) for sd in symbol_data.values())
    )
    if len(common) < 20:
        raise ValueError(f"Only {len(common)} common trading days - need >= 20")

    valid_symbols = [s for s in symbols if s in symbol_data]
    return RLDataset(
        symbols=valid_symbols,
        data=symbol_data,
        common_dates=common,
        feature_dim=len(feature_cols),
        feature_names=feature_cols,
    )


def get_obs_at(dataset: RLDataset, date: str, seq_len: int = 20) -> np.ndarray:
    """Return observation vector at `date` for all symbols.

    Shape: (N_symbols x (F + 2) + N_symbols + 3,) where +2 is H5/H10 placeholder (zeros for now).
    """
    n = len(dataset.symbols)
    f = dataset.feature_dim
    obs_per_sym = f  # feature vector per ticker (H5/H10 merged into features)
    obs = np.zeros(n * obs_per_sym + n + 3, dtype=np.float32)
    for i, sym in enumerate(dataset.symbols):
        sd = dataset.data.get(sym)
        if sd is None or date not in set(sd.dates):
            continue
        di = sd.dates.index(date)
        obs[i * obs_per_sym: (i + 1) * obs_per_sym] = sd.features[di]
    return obs
