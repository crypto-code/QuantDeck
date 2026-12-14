from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

import numpy as np
import pandas as pd
import torch
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ml import cross_section, embedding_features, feature_pipeline, macro_features
from app.ml.feature_pipeline import build_feature_frame
from app.ml.features import (
    EMBEDDING_MISSING_FLAG,
    EMBEDDING_PCA_COLUMNS,
    EMB_PCA_COMPONENTS,
    EMB_RAW_DIM,
    EVENT_FLAGS,
    FEATURE_COLUMNS,
    MIN_EMBEDDING_COVERAGE,
    NEWS_FEATURES,
)
from app.services import bars, signals
from app.services.symbols import canonical

log = logging.getLogger(__name__)

MIN_NEWS_COVERAGE = 0.02
MIN_EVENT_COVERAGE = 0.005
MIN_FEATURE_STD = 0.03  # minimum std on signal-active training rows for news features
GATED_NEWS_FEATURES = set(NEWS_FEATURES + [f"ev_{flag}" for flag in EVENT_FLAGS])


@dataclass
class SplitBounds:
    train_end: int
    val_start: int
    val_end: int
    test_start: int
    total: int


@dataclass
class Panel:
    symbols: list[str]
    arrays: list[np.ndarray]
    targets: list[np.ndarray]
    dates: list[list[date]]
    closes: list[np.ndarray]
    feature_cols: list[str]
    splits: list[SplitBounds]
    window: int
    horizon: int
    mean: np.ndarray
    std: np.ndarray
    meta: dict = field(default_factory=dict)
    rank_targets: list[np.ndarray] = field(default_factory=list)
    excess_targets: list[np.ndarray] = field(default_factory=list)
    pca: object = field(default=None, repr=False)  # sklearn PCA fitted on training rows; None when embeddings off

    def save_stats(self) -> dict:
        return {
            "feature_cols": self.feature_cols,
            "mean": [float(v) for v in self.mean],
            "std": [float(v) for v in self.std],
            "window": self.window,
            "horizon": self.horizon,
            "symbols": self.symbols,
            "split": self.meta.get("split"),
        }


def _prepare_frame(
    frame: pd.DataFrame,
    spy: pd.DataFrame,
    signal_frame: pd.DataFrame,
) -> pd.DataFrame:
    """Base features only (no extra blocks) through the shared train/serve pipeline."""
    return build_feature_frame(frame, spy, signal_frame, include_extra=False)


def _gate_feature_columns(
    pending: list[tuple[str, pd.DataFrame, pd.DataFrame]],
    feature_cols: list[str],
) -> tuple[list[str], dict[str, dict[str, float | int]], dict[str, str]]:
    coverage: dict[str, dict[str, float | int]] = {}
    excluded: dict[str, str] = {}
    for column in feature_cols:
        if column not in GATED_NEWS_FEATURES:
            continue
        nonzero = 0
        total = 0
        active_vals: list[np.ndarray] = []
        for _symbol, featured, _sig in pending:
            train_end = int(len(featured) * 0.70)
            window = featured[column].iloc[:train_end]
            mask = window.abs() > 1e-9
            nonzero += int(mask.sum())
            total += int(len(window))
            if not column.startswith("ev_"):
                # collect values on signal-active rows for variance check
                active_vals.append(window[mask].to_numpy(dtype=np.float32))
        ratio = float(nonzero / total) if total else 0.0
        coverage[column] = {
            "nonzero_rows": nonzero,
            "total_rows": total,
            "nonzero_fraction": ratio,
        }
        minimum = MIN_EVENT_COVERAGE if column.startswith("ev_") else MIN_NEWS_COVERAGE
        if ratio < minimum:
            excluded[column] = f"coverage {ratio:.3f} < {minimum:.2f}"
            continue
        # for continuous news features also require sufficient variance on active rows
        if active_vals:
            combined = np.concatenate(active_vals)
            feat_std = float(np.std(combined)) if len(combined) > 1 else 0.0
            coverage[column]["active_std"] = round(feat_std, 6)
            if feat_std < MIN_FEATURE_STD:
                excluded[column] = f"active_std {feat_std:.4f} < {MIN_FEATURE_STD:.2f}"
    included = [column for column in feature_cols if column not in excluded]
    return included, coverage, excluded


async def ensure_signal_history(session: AsyncSession, symbols: Iterable[str]) -> None:
    for symbol in symbols:
        try:
            await signals.update_ticker_signals(
                session, canonical(symbol), days=settings.news_signal_lookback_days
            )
        except Exception as exc:  # pragma: no cover
            log.debug("Signal update failed for %s: %s", symbol, exc)


def _global_split_definition(date_lists: list[list[date]], horizon: int) -> dict:
    unique = sorted({day for series in date_lists for day in series})
    total = len(unique)
    if total < max(60, horizon * 3):
        raise ValueError("Not enough calendar history for global split")
    train_boundary = max(1, min(total - horizon - 2, int(total * 0.70)))
    val_start_index = min(total - 1, train_boundary + horizon)
    val_boundary = max(val_start_index + 1, min(total - 1, int(total * 0.80)))
    test_start_index = min(total - 1, val_boundary + horizon)
    if test_start_index >= total - horizon - 1:
        test_start_index = max(val_boundary, total - horizon - 2)
    test_end_index = max(test_start_index, total - horizon - 2)
    return {
        "method": "global_calendar",
        "horizon": horizon,
        "purge_days": horizon,
        "embargo_days": horizon,
        "unique_dates": total,
        "folds": [
            {
                "train_end": unique[train_boundary - 1].isoformat(),
                "purge_start": unique[train_boundary].isoformat(),
                "val_start": unique[val_start_index].isoformat(),
                "val_end": unique[val_boundary - 1].isoformat(),
                "test_start": unique[test_start_index].isoformat(),
                "test_end": unique[test_end_index].isoformat(),
                "purge_days": horizon,
                "embargo_days": horizon,
            }
        ],
        "_indices": {
            "train_boundary": train_boundary,
            "val_start": val_start_index,
            "val_boundary": val_boundary,
            "test_start": test_start_index,
        },
        "_dates": unique,
    }


def _winsorize_targets(
    targets: list[np.ndarray], splits: list[SplitBounds]
) -> tuple[list[np.ndarray], float, float]:
    pooled = np.concatenate(
        [
            target[: bounds.train_end][np.isfinite(target[: bounds.train_end])]
            for target, bounds in zip(targets, splits)
        ]
    )
    if len(pooled) >= 20:
        lower, upper = np.quantile(pooled, [0.01, 0.99])
    else:
        lower, upper = -np.inf, np.inf
    clipped = [np.clip(target, lower, upper).astype(np.float32) for target in targets]
    return clipped, float(lower), float(upper)


def _cross_sectional_targets(
    targets: list[np.ndarray], dates: list[list[date]]
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    rank_targets = [np.full(len(target), np.nan, dtype=np.float32) for target in targets]
    excess_targets = [np.full(len(target), np.nan, dtype=np.float32) for target in targets]
    by_date: dict[date, list[tuple[int, int, float]]] = {}
    for symbol_index, series in enumerate(dates):
        for row, day in enumerate(series):
            value = float(targets[symbol_index][row])
            if np.isfinite(value):
                by_date.setdefault(day, []).append((symbol_index, row, value))
    for rows in by_date.values():
        if len(rows) < 2:
            continue
        values = np.asarray([row[2] for row in rows], dtype=np.float64)
        order = values.argsort(kind="mergesort")
        ranks = np.empty(len(values), dtype=np.float64)
        ranks[order] = np.arange(len(values), dtype=np.float64)
        centered = (ranks + 0.5) / len(values) - 0.5
        excess = values - values.mean()
        for (symbol_index, row, _value), rank_value, excess_value in zip(rows, centered, excess):
            rank_targets[symbol_index][row] = rank_value
            excess_targets[symbol_index][row] = excess_value
    return rank_targets, excess_targets


async def build_panel(
    session: AsyncSession,
    symbols: list[str],
    horizon: int = 5,
    window: int = 96,
    min_rows: int = 220,
    include_signals: bool = True,
    extra_features: bool = True,
    prefetch: bool = True,
) -> Panel:
    """Build the training panel.

    extra_features: add macro / PIT fundamentals / earnings / sector-relative blocks (plus
    `_missing` flags) via app.ml.feature_pipeline - the same code the predictor uses.
    prefetch: warm the fundamentals/earnings disk caches first (bounded, rate-limited network);
    with warm caches nothing here touches the network. With prefetch=False only cached data is used.
    """
    symbols = [canonical(s) for s in symbols]
    spy = await bars.load_daily_frame(session, "SPY", years=20)
    arrays: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    dates: list[list[date]] = []
    closes: list[np.ndarray] = []
    kept: list[str] = []
    feature_cols: list[str] = []
    pending: list[tuple[str, pd.DataFrame, pd.DataFrame]] = []

    groups = set(feature_pipeline.ALL_GROUPS) if extra_features else None
    macro_wide = None
    sectors: dict[str, str] = {}
    if extra_features:
        macro_wide = await macro_features.load_macro_wide(session)
        sectors = await cross_section.load_sectors(session, symbols)
        if prefetch:
            await feature_pipeline.prefetch_extras(symbols, groups)

    raw_frames: list[tuple[str, pd.DataFrame, pd.DataFrame]] = []
    for symbol in symbols:
        frame = await bars.load_daily_frame(session, symbol, years=20)
        if frame.empty or len(frame) < min_rows:
            continue
        sig = await signals.load_signal_frame(session, symbol) if include_signals else pd.DataFrame()
        raw = await feature_pipeline.load_raw_feature_frame(
            session,
            symbol,
            20,
            spy=spy,
            macro_frame=macro_wide,
            frame=frame,
            signal_frame=sig,
            groups=groups,
            allow_network=False,  # caches were warmed above (or deliberately not)
        )
        if raw.empty or len(raw) < min_rows:
            continue
        raw_frames.append((symbol, raw, sig))

    if extra_features and raw_frames:
        medians = cross_section.sector_medians(
            {symbol: raw["close"] for symbol, raw, _ in raw_frames},
            sectors,
            {symbol: raw["fund_earnings_yield"] for symbol, raw, _ in raw_frames},
        )
        raw_frames = [
            (
                symbol,
                feature_pipeline.add_sector_relative(
                    raw, cross_section.medians_for_symbol(medians, sectors.get(symbol))
                ),
                sig,
            )
            for symbol, raw, sig in raw_frames
        ]

    # Load raw embedding frames per symbol when embedding features are enabled
    emb_raw_frames: dict[str, pd.DataFrame] = {}
    if settings.use_embedding_features and extra_features:
        for symbol, _raw, _sig in raw_frames:
            try:
                ef = await embedding_features.load_embedding_frame(session, symbol, years=20)
                if not ef.empty:
                    emb_raw_frames[symbol] = ef
            except Exception as exc:
                log.warning("embedding frame failed for %s: %s", symbol, exc)

    for symbol, raw, sig in raw_frames:
        featured = feature_pipeline.finalize(raw, include_extra=extra_features)
        # Join raw embedding columns if available; dates with no news stay NaN
        if symbol in emb_raw_frames:
            ef = emb_raw_frames[symbol].reindex(featured.index)
            for col in embedding_features.EMB_RAW_COLS:
                featured[col] = ef[col].values if col in ef.columns else np.nan
        feature_cols = [c for c in FEATURE_COLUMNS if c in featured.columns]
        pending.append((symbol, featured, sig))

    feature_cols, feature_coverage, excluded_features = _gate_feature_columns(pending, feature_cols)
    extra_excluded: dict[str, str] = {}
    extra_flags: list[str] = []
    if extra_features and pending:
        rates = feature_pipeline.missing_rates(featured for _s, featured, _sig in pending)
        extra_cols, extra_flags, extra_excluded = feature_pipeline.select_extra_columns(rates)
        for column, info in rates.items():
            feature_coverage[column] = {
                **info,
                "coverage": round(1.0 - info["missing_fraction"], 6),
                "flagged": f"{column}_missing" in extra_flags,
                "included": column in extra_cols,
            }
        feature_cols = feature_cols + extra_cols + extra_flags
    signal_days = news_days = news_items = 0
    symbols_with_news = 0
    for _symbol, featured, sig in pending:
        if sig.empty:
            continue
        current = sig[sig.index.isin(set(featured.index))]
        signal_days += int(len(current))
        days_with_news = int((current.get("news_count", pd.Series(dtype=float)) > 0).sum())
        news_days += days_with_news
        news_items += int(current.get("news_count", pd.Series(dtype=float)).sum())
        if days_with_news:
            symbols_with_news += 1

    for symbol, featured, _sig in pending:
        values = featured[[c for c in feature_cols if c in featured.columns]].to_numpy(dtype=np.float32)
        if values.size == 0:
            continue
        target = featured[f"target_{horizon}"].to_numpy(dtype=np.float32)
        close = featured["close"].to_numpy(dtype=np.float32)
        index = list(featured.index)
        arrays.append(values)
        targets.append(target)
        dates.append(index)
        closes.append(close)
        kept.append(symbol)

    if not arrays:
        raise ValueError("No usable symbols with enough history for training")

    split = _global_split_definition(dates, horizon)
    split.pop("_dates")
    split.pop("_indices")
    split["universe"] = kept
    splits: list[SplitBounds] = []
    for series in dates:
        arr = np.asarray([np.datetime64(day) for day in series])
        train_end = int(np.searchsorted(arr, np.datetime64(split["folds"][0]["val_start"]), side="left"))
        val_end = int(np.searchsorted(arr, np.datetime64(split["folds"][0]["val_end"]), side="right"))
        test_start = int(np.searchsorted(arr, np.datetime64(split["folds"][0]["test_start"]), side="left"))
        splits.append(
            SplitBounds(
                train_end=train_end,
                val_start=train_end,
                val_end=val_end,
                test_start=test_start,
                total=len(series),
            )
        )

    targets, lower, upper = _winsorize_targets(targets, splits)
    rank_targets, excess_targets = _cross_sectional_targets(targets, dates)

    train_rows = []
    for values, target, bounds in zip(arrays, targets, splits):
        mask = ~np.isnan(target[: bounds.train_end])
        train_rows.append(values[: bounds.train_end][mask])
    stacked = np.concatenate(train_rows, axis=0)
    mean = np.nanmean(stacked, axis=0)
    std = np.nanstd(stacked, axis=0)
    std[std < 1e-6] = 1.0

    normalized = [np.clip((values - mean) / std, -8, 8).astype(np.float32) for values in arrays]

    # Fit PCA on the raw embedding columns from training rows, replace with PCA-reduced dims
    fitted_pca = None
    emb_raw_indices = [feature_cols.index(c) for c in embedding_features.EMB_RAW_COLS if c in feature_cols]
    if emb_raw_indices and settings.use_embedding_features:
        from sklearn.decomposition import PCA  # lazy import - only needed when flag is on

        emb_idx = np.array(emb_raw_indices)
        # Collect training rows of emb_raw columns (NaN rows excluded)
        train_emb_parts = []
        for arr, target, bounds in zip(normalized, targets, splits):
            mask = ~np.isnan(target[: bounds.train_end])
            block = arr[: bounds.train_end][mask][:, emb_idx]
            # Only include rows that actually have embeddings (not all-zero from NaN fill)
            nonzero_mask = ~np.all(block == 0, axis=1)
            if nonzero_mask.any():
                train_emb_parts.append(block[nonzero_mask])

        if train_emb_parts:
            train_emb = np.concatenate(train_emb_parts, axis=0)
            # Check coverage: at least MIN_EMBEDDING_COVERAGE of training rows must have embeddings
            total_train = int(sum(
                (~np.isnan(t[: b.train_end])).sum()
                for t, b in zip(targets, splits)
            ))
            coverage = len(train_emb) / max(total_train, 1)
            if coverage >= MIN_EMBEDDING_COVERAGE:
                log.info("Fitting PCA(%d) on %d embedding training rows (coverage=%.1f%%)",
                         EMB_PCA_COMPONENTS, len(train_emb), coverage * 100)
                fitted_pca = PCA(n_components=EMB_PCA_COMPONENTS, random_state=42)
                fitted_pca.fit(train_emb)

                # Replace emb_raw_* columns with emb_pc0..31 in normalized arrays
                new_feature_cols = (
                    [c for c in feature_cols if c not in embedding_features.EMB_RAW_COLS]
                    + EMBEDDING_PCA_COLUMNS
                    + [EMBEDDING_MISSING_FLAG]
                )
                new_normalized = []
                for arr in normalized:
                    emb_block = arr[:, emb_idx]
                    # missing flag: 1 where the whole embedding row was zero/near-zero
                    missing_flag = np.all(np.abs(emb_block) < 1e-6, axis=1).astype(np.float32).reshape(-1, 1)
                    pca_block = fitted_pca.transform(emb_block).astype(np.float32)
                    # Clip PCA output to [-8, 8] matching the rest of the pipeline
                    pca_block = np.clip(pca_block, -8, 8)
                    base_cols = np.delete(arr, emb_idx, axis=1)
                    new_normalized.append(np.concatenate([base_cols, pca_block, missing_flag], axis=1))
                normalized = new_normalized
                feature_cols = new_feature_cols
                mean = np.concatenate([
                    np.delete(mean, emb_idx),
                    np.zeros(EMB_PCA_COMPONENTS + 1, dtype=np.float32),
                ])
                std = np.concatenate([
                    np.delete(std, emb_idx),
                    np.ones(EMB_PCA_COMPONENTS + 1, dtype=np.float32),
                ])
                log.info("PCA embedding block: %d -> %d dims, explained_var=%.3f",
                         EMB_RAW_DIM, EMB_PCA_COMPONENTS, float(fitted_pca.explained_variance_ratio_.sum()))
            else:
                log.info("Embedding coverage %.1f%% below threshold %.0f%% - dropping embedding block",
                         coverage * 100, MIN_EMBEDDING_COVERAGE * 100)
                # Drop emb_raw columns from feature_cols and arrays
                keep = [i for i in range(len(feature_cols)) if feature_cols[i] not in embedding_features.EMB_RAW_COLS]
                feature_cols = [feature_cols[i] for i in keep]
                normalized = [arr[:, keep] for arr in normalized]
                mean = mean[keep]
                std = std[keep]
        else:
            # No embeddings in training data - drop columns
            keep = [i for i in range(len(feature_cols)) if feature_cols[i] not in embedding_features.EMB_RAW_COLS]
            feature_cols = [feature_cols[i] for i in keep]
            normalized = [arr[:, keep] for arr in normalized]
            mean = mean[keep]
            std = std[keep]
    elif emb_raw_indices:
        # Embedding columns present but flag is off - strip them out
        keep = [i for i in range(len(feature_cols)) if feature_cols[i] not in embedding_features.EMB_RAW_COLS]
        feature_cols = [feature_cols[i] for i in keep]
        normalized = [arr[:, keep] for arr in normalized]
        mean = mean[keep]
        std = std[keep]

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
        rank_targets=rank_targets,
        excess_targets=excess_targets,
        pca=fitted_pca,
        meta={
            "rows": int(sum(len(a) for a in arrays)),
            "symbols": len(kept),
            "feature_count": len(feature_cols),
            "feature_coverage": feature_coverage,
            "news_features_excluded": excluded_features,
            "extra_features": bool(extra_features),
            "extra_features_excluded": extra_excluded,
            "missing_flags": extra_flags,
            "use_embedding_features": fitted_pca is not None,
            "targets": {
                "modes": ["absolute", "rank", "excess"],
                "winsor_lower": float(lower),
                "winsor_upper": float(upper),
            },
            "news_coverage": {
                "signal_days": signal_days,
                "news_days": news_days,
                "news_items": news_items,
                "symbols_with_news": symbols_with_news,
                "symbols": len(kept),
            },
            "split": split,
        },
    )


def _index_pairs(panel: Panel, split: str) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for symbol_index, bounds in enumerate(panel.splits):
        if split == "train":
            start, end = panel.window - 1, max(panel.window - 1, bounds.train_end - panel.horizon)
        elif split == "val":
            start, end = max(panel.window - 1, bounds.val_start), max(
                panel.window - 1, bounds.val_end - panel.horizon
            )
        else:
            start, end = max(panel.window - 1, bounds.test_start), bounds.total - panel.horizon - 1
        if end <= start:
            continue
        for t_end in range(start, end):
            target = panel.targets[symbol_index][t_end]
            if np.isnan(target):
                continue
            pairs.append((symbol_index, t_end))
    return pairs


def _recency_weights(dates: list[date], half_life_days: int) -> np.ndarray:
    if not dates:
        return np.zeros((0,), dtype=np.float32)
    cutoff = max(dates)
    half_life = max(1.0, float(half_life_days))
    ages = np.asarray([max(0, (cutoff - day).days) for day in dates], dtype=np.float64)
    weights = 0.5 ** (ages / half_life)
    weights = np.clip(weights, 0.05, 1.0)
    mean = float(weights.mean())
    return (weights / mean if mean > 0 else weights).astype(np.float32)


def _target_source(panel: Panel, target: str):
    if target == "rank":
        return panel.rank_targets
    if target == "excess":
        return panel.excess_targets
    return panel.targets


class SequenceDataset(torch.utils.data.Dataset):
    def __init__(self, panel: Panel, split: str, target: str = "absolute") -> None:
        self.panel = panel
        self.pairs = _index_pairs(panel, split)
        self.target = target
        self.dates = [panel.dates[si][t] for si, t in self.pairs]
        self.weights = (
            _recency_weights(self.dates, settings.recency_half_life_days)
            if split == "train"
            else np.ones(len(self.pairs), dtype=np.float32)
        )

    def __len__(self) -> int:
        return len(self.pairs)

    def __getitem__(self, index: int):
        symbol_index, t_end = self.pairs[index]
        start = t_end - self.panel.window + 1
        window = self.panel.arrays[symbol_index][start : t_end + 1]
        target = _target_source(self.panel, self.target)[symbol_index][t_end]
        return (
            torch.from_numpy(window),
            torch.tensor(target * 100.0, dtype=torch.float32),
            torch.tensor(self.weights[index], dtype=torch.float32),
        )


class TabularSet:
    def __init__(self, panel: Panel, split: str, target: str = "absolute") -> None:
        pairs = _index_pairs(panel, split)
        self.pairs = pairs
        self.target = target
        source = _target_source(panel, target)
        if not pairs:
            self.x = np.zeros((0, len(panel.feature_cols)), dtype=np.float32)
            self.y = np.zeros((0,), dtype=np.float32)
            self.groups: list[str] = []
            self.dates: list[date] = []
            self.sample_weights = np.zeros((0,), dtype=np.float32)
            return
        self.x = np.stack([panel.arrays[si][t] for si, t in pairs]).astype(np.float32)
        self.y = np.array([source[si][t] for si, t in pairs], dtype=np.float32)
        self.groups = [panel.symbols[si] for si, _ in pairs]
        self.dates = [panel.dates[si][t] for si, t in pairs]
        self.sample_weights = (
            _recency_weights(self.dates, settings.recency_half_life_days)
            if split == "train"
            else np.ones(len(self.y), dtype=np.float32)
        )

    def __len__(self) -> int:
        return len(self.y)


def last_window(panel: Panel, symbol_index: int) -> np.ndarray:
    values = panel.arrays[symbol_index]
    if len(values) < panel.window:
        pad = np.zeros((panel.window - len(values), values.shape[1]), dtype=np.float32)
        values = np.vstack([pad, values])
    return values[-panel.window :]
