from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

import numpy as np
import pandas as pd
import torch
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.features import FEATURE_COLUMNS, compute_features
from app.services import bars, signals
from app.services.symbols import canonical

log = logging.getLogger(__name__)


@dataclass
class Panel:
    symbols: list[str]
    arrays: list[np.ndarray]
    targets: list[np.ndarray]
    dates: list[list[date]]
    closes: list[np.ndarray]
    feature_cols: list[str]
    splits: list[tuple[int, int, int]]
    window: int
    horizon: int
    mean: np.ndarray
    std: np.ndarray
    meta: dict = field(default_factory=dict)

    def save_stats(self) -> dict:
        return {
            "feature_cols": self.feature_cols,
            "mean": [float(v) for v in self.mean],
            "std": [float(v) for v in self.std],
            "window": self.window,
            "horizon": self.horizon,
            "symbols": self.symbols,
        }


def _prepare_frame(
    frame: pd.DataFrame,
    spy: pd.DataFrame,
    signal_frame: pd.DataFrame,
) -> pd.DataFrame:
    featured = compute_features(frame, spy_df=spy, signal_df=signal_frame)
    if featured.empty:
        return featured
    featured = featured.replace([np.inf, -np.inf], np.nan)
    featured = featured.dropna(subset=["close"])
    feature_cols = [c for c in FEATURE_COLUMNS if c in featured.columns]
    featured[feature_cols] = featured[feature_cols].fillna(0.0).clip(-20, 20)
    return featured


async def ensure_signal_history(session: AsyncSession, symbols: Iterable[str]) -> None:
    for symbol in symbols:
        try:
            await signals.update_ticker_signals(session, canonical(symbol), days=400)
        except Exception as exc:  # pragma: no cover
            log.debug("Signal update failed for %s: %s", symbol, exc)


async def build_panel(
    session: AsyncSession,
    symbols: list[str],
    horizon: int = 5,
    window: int = 96,
    min_rows: int = 220,
    include_signals: bool = True,
) -> Panel:
    symbols = [canonical(s) for s in symbols]
    spy = await bars.load_daily_frame(session, "SPY", years=20)
    arrays: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    dates: list[list[date]] = []
    closes: list[np.ndarray] = []
    splits: list[tuple[int, int, int]] = []
    kept: list[str] = []
    feature_cols: list[str] = []
    pending: list[tuple[str, pd.DataFrame]] = []

    for symbol in symbols:
        frame = await bars.load_daily_frame(session, symbol, years=20)
        if frame.empty or len(frame) < min_rows:
            continue
        sig = await signals.load_signal_frame(session, symbol) if include_signals else pd.DataFrame()
        featured = _prepare_frame(frame, spy if symbol != "SPY" else pd.DataFrame(), sig)
        if featured.empty or len(featured) < min_rows:
            continue
        feature_cols = [c for c in FEATURE_COLUMNS if c in featured.columns]
        pending.append((symbol, featured))

    for symbol, featured in pending:
        values = featured[[c for c in feature_cols if c in featured.columns]].to_numpy(dtype=np.float32)
        if values.size == 0:
            continue
        target = featured[f"target_{horizon}"].to_numpy(dtype=np.float32)
        close = featured["close"].to_numpy(dtype=np.float32)
        index = list(featured.index)
        total = len(featured)
        train_end = int(total * 0.70)
        val_end = int(total * 0.80)
        arrays.append(values)
        targets.append(target)
        dates.append(index)
        closes.append(close)
        splits.append((train_end, val_end, total))
        kept.append(symbol)

    if not arrays:
        raise ValueError("No usable symbols with enough history for training")

    train_rows = []
    for values, target, (train_end, _, _) in zip(arrays, targets, splits):
        mask = ~np.isnan(target[:train_end])
        train_rows.append(values[:train_end][mask])
    stacked = np.concatenate(train_rows, axis=0)
    mean = np.nanmean(stacked, axis=0)
    std = np.nanstd(stacked, axis=0)
    std[std < 1e-6] = 1.0

    normalized = [np.clip((values - mean) / std, -8, 8).astype(np.float32) for values in arrays]

    return Panel(
        symbols=kept,
        arrays=normalized,
        targets=targets,
        dates=dates,
        closes=closes,
        feature_cols=feature_cols,
        splits=splits,
        window=window,
        horizon=horizon,
        mean=mean.astype(np.float32),
        std=std.astype(np.float32),
        meta={"rows": int(sum(len(a) for a in arrays)), "symbols": len(kept)},
    )


def _index_pairs(panel: Panel, split: str) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for symbol_index, (train_end, val_end, total) in enumerate(panel.splits):
        if split == "train":
            start, end = panel.window - 1, max(panel.window - 1, train_end - panel.horizon)
        elif split == "val":
            start, end = max(panel.window - 1, train_end), max(
                panel.window - 1, val_end - panel.horizon
            )
        else:
            start, end = max(panel.window - 1, val_end), total - panel.horizon - 1
        if end <= start:
            continue
        for t_end in range(start, end):
            target = panel.targets[symbol_index][t_end]
            if np.isnan(target):
                continue
            pairs.append((symbol_index, t_end))
    return pairs


class SequenceDataset(torch.utils.data.Dataset):
    def __init__(self, panel: Panel, split: str) -> None:
        self.panel = panel
        self.pairs = _index_pairs(panel, split)

    def __len__(self) -> int:
        return len(self.pairs)

    def __getitem__(self, index: int):
        symbol_index, t_end = self.pairs[index]
        start = t_end - self.panel.window + 1
        window = self.panel.arrays[symbol_index][start : t_end + 1]
        target = self.panel.targets[symbol_index][t_end]
        return torch.from_numpy(window), torch.tensor(target * 100.0, dtype=torch.float32)


class TabularSet:
    def __init__(self, panel: Panel, split: str) -> None:
        pairs = _index_pairs(panel, split)
        self.pairs = pairs
        if not pairs:
            self.x = np.zeros((0, len(panel.feature_cols)), dtype=np.float32)
            self.y = np.zeros((0,), dtype=np.float32)
            self.groups: list[str] = []
            return
        self.x = np.stack([panel.arrays[si][t] for si, t in pairs]).astype(np.float32)
        self.y = np.array([panel.targets[si][t] for si, t in pairs], dtype=np.float32)
        self.groups = [panel.symbols[si] for si, _ in pairs]

    def __len__(self) -> int:
        return len(self.y)


def last_window(panel: Panel, symbol_index: int) -> np.ndarray:
    values = panel.arrays[symbol_index]
    if len(values) < panel.window:
        pad = np.zeros((panel.window - len(values), values.shape[1]), dtype=np.float32)
        values = np.vstack([pad, values])
    return values[-panel.window :]
