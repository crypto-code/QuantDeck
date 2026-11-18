"""Single feature pipeline shared by training (dataset.build_panel) and serving (predictor).

    raw   = assemble_raw(...)            compute_features + extra blocks, inf -> NaN, drop no-close rows
    raw   = add_sector_relative(raw, m)  sector-relative block (needs medians across symbols)
    final = finalize(raw)                `{extra}_missing` flags (before fill) + fillna(0) + clip(-20, 20)

`build_feature_frame` chains all three. Extra blocks are passed in already-loaded form:
  macro         wide FRED frame from macro_features.load_macro_wide
  earnings      history dict from earnings_features.get_earnings_history
  fundamentals  PIT event frame from pit_fundamentals.load_pit_fundamentals
  sector_rel    per-date sector medians (cross_section.sector_medians / SectorContext.medians_for)
When `include_extra` is set every EXTRA_FEATURE_COLUMNS column exists in the output (NaN -> 0 with
flag 1 when its source is unavailable), so train/serve column sets never depend on network luck.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Iterable

import numpy as np
import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml import cross_section, earnings_features, macro_features, pit_fundamentals
from app.ml.features import (
    EXTRA_FEATURE_COLUMNS,
    EXTRA_FEATURE_GROUPS,
    FEATURE_COLUMNS,
    MISSING_SUFFIX,
    compute_features,
    feature_group,
)
from app.services import bars, signals
from app.services.symbols import canonical

log = logging.getLogger(__name__)

CLIP = 20.0
ALL_GROUPS = frozenset(EXTRA_FEATURE_GROUPS)
FLAG_MIN_MISSING = 0.01
FLAG_MAX_MISSING = 0.99
PREFETCH_CONCURRENCY = 4


def assemble_raw(
    frame: pd.DataFrame,
    spy: pd.DataFrame | None,
    signal_frame: pd.DataFrame | None,
    *,
    macro: pd.DataFrame | None = None,
    earnings: dict | None = None,
    fundamentals: pd.DataFrame | None = None,
    snapshot: dict | None = None,
    include_extra: bool = True,
) -> pd.DataFrame:
    featured = compute_features(frame, spy_df=spy, signal_df=signal_frame)
    if featured.empty:
        return featured
    featured = featured.replace([np.inf, -np.inf], np.nan)
    featured = featured.dropna(subset=["close"])
    if featured.empty or not include_extra:
        return featured
    blocks = []
    if macro is not None and not macro.empty:
        blocks.append(macro_features.macro_feature_block(macro, featured.index))
    if earnings:
        blocks.append(earnings_features.earnings_feature_block(earnings, featured.index))
    if fundamentals is not None and not fundamentals.empty:
        blocks.append(pit_fundamentals.fundamental_feature_block(fundamentals, featured["close"], snapshot=snapshot))
    for block in blocks:
        if block is None or block.empty or not len(block.columns):
            continue
        for column in block.columns:
            featured[column] = block[column].to_numpy(dtype=float)
    for column in EXTRA_FEATURE_COLUMNS:
        if column not in featured.columns:
            featured[column] = np.nan
    return featured


def add_sector_relative(raw: pd.DataFrame, medians: pd.DataFrame | None) -> pd.DataFrame:
    if raw.empty or medians is None or medians.empty:
        return raw
    ey = raw["fund_earnings_yield"] if "fund_earnings_yield" in raw.columns else None
    block = cross_section.sector_relative_block(raw["close"], medians, ey)
    for column in block.columns:
        raw[column] = block[column].to_numpy(dtype=float)
    return raw


def finalize(raw: pd.DataFrame, include_extra: bool = True) -> pd.DataFrame:
    if raw.empty:
        return raw
    out = raw.replace([np.inf, -np.inf], np.nan)
    extra_cols: list[str] = []
    if include_extra:
        for column in EXTRA_FEATURE_COLUMNS:
            if column not in out.columns:
                out[column] = np.nan
        extra_cols = list(EXTRA_FEATURE_COLUMNS)
        flags = pd.DataFrame(
            {f"{c}{MISSING_SUFFIX}": out[c].isna().astype(np.float32) for c in extra_cols},
            index=out.index,
        )
        out = pd.concat([out, flags], axis=1)
    feature_cols = [c for c in FEATURE_COLUMNS if c in out.columns] + extra_cols
    out[feature_cols] = out[feature_cols].fillna(0.0).clip(-CLIP, CLIP)
    return out


def build_feature_frame(
    frame: pd.DataFrame,
    spy: pd.DataFrame | None,
    signal_frame: pd.DataFrame | None,
    *,
    macro: pd.DataFrame | None = None,
    earnings: dict | None = None,
    fundamentals: pd.DataFrame | None = None,
    snapshot: dict | None = None,
    sector_rel: pd.DataFrame | None = None,
    include_extra: bool = True,
) -> pd.DataFrame:
    raw = assemble_raw(
        frame,
        spy,
        signal_frame,
        macro=macro,
        earnings=earnings,
        fundamentals=fundamentals,
        snapshot=snapshot,
        include_extra=include_extra,
    )
    if include_extra:
        raw = add_sector_relative(raw, sector_rel)
    return finalize(raw, include_extra=include_extra)


# ----------------------------------------------------------------------------- column selection

def missing_rates(frames: Iterable[pd.DataFrame], train_fraction: float = 0.70) -> dict[str, dict]:
    """Per extra column missing rate on the training slice (first 70% rows of each frame)."""
    counts = {c: [0, 0] for c in EXTRA_FEATURE_COLUMNS}
    for featured in frames:
        train_end = int(len(featured) * train_fraction)
        for column in EXTRA_FEATURE_COLUMNS:
            flag = f"{column}{MISSING_SUFFIX}"
            if flag not in featured.columns:
                continue
            window = featured[flag].iloc[:train_end]
            counts[column][0] += int(window.sum())
            counts[column][1] += int(len(window))
    return {
        column: {
            "missing_rows": missing,
            "total_rows": total,
            "missing_fraction": float(missing / total) if total else 1.0,
        }
        for column, (missing, total) in counts.items()
    }


def select_extra_columns(rates: dict[str, dict]) -> tuple[list[str], list[str], dict[str, str]]:
    """(features, flags, excluded): drop columns missing on >=99% of training rows; add a
    `_missing` flag when the missing rate is within [1%, 99%]."""
    features: list[str] = []
    flags: list[str] = []
    excluded: dict[str, str] = {}
    for column in EXTRA_FEATURE_COLUMNS:
        rate = rates.get(column, {}).get("missing_fraction", 1.0)
        if rate >= FLAG_MAX_MISSING:
            excluded[column] = f"missing {rate:.3f} >= {FLAG_MAX_MISSING:.2f}"
            continue
        features.append(column)
        if FLAG_MIN_MISSING <= rate <= FLAG_MAX_MISSING:
            flags.append(f"{column}{MISSING_SUFFIX}")
    return features, flags, excluded


def groups_for_columns(columns: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for column in columns:
        group = feature_group(column)
        if group:
            out.add(group)
    if "sector" in out:
        out.add("fundamentals")  # sect_rel_ey needs the symbol's own earnings yield
    return out


# ----------------------------------------------------------------------------- loaders

async def prefetch_extras(
    symbols: list[str],
    groups: Iterable[str] = ALL_GROUPS,
    *,
    concurrency: int = PREFETCH_CONCURRENCY,
) -> None:
    """Warm fundamentals / earnings disk caches with bounded concurrency (each fetch has its own
    timeout; SEC calls are additionally rate limited to <= 8 req/s)."""
    groups = set(groups)
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(symbol: str) -> None:
        async with semaphore:
            try:
                if "fundamentals" in groups or "sector" in groups:
                    await pit_fundamentals.get_companyfacts(symbol)
                if "earnings" in groups:
                    await earnings_features.get_earnings_history(symbol)
            except Exception as exc:  # pragma: no cover - network dependent
                log.debug("extra feature prefetch failed for %s: %s", symbol, exc)

    await asyncio.gather(*(one(canonical(s)) for s in symbols))


async def load_raw_feature_frame(
    session: AsyncSession,
    symbol: str,
    years: int,
    spy: pd.DataFrame | None = None,
    macro_frame: pd.DataFrame | None = None,
    *,
    frame: pd.DataFrame | None = None,
    signal_frame: pd.DataFrame | None = None,
    include_signals: bool = True,
    groups: Iterable[str] | None = ALL_GROUPS,
    allow_network: bool = True,
) -> pd.DataFrame:
    """Raw (unfilled) features for one symbol; extra blocks fetched per `groups` (None/empty
    -> extra columns present but all-NaN; include_extra is off only when groups is None)."""
    symbol = canonical(symbol)
    if frame is None:
        frame = await bars.load_daily_frame(session, symbol, years=years)
    if frame is None or frame.empty:
        return pd.DataFrame()
    if spy is None:
        spy = await bars.load_daily_frame(session, "SPY", years=years)
    if symbol == "SPY":
        spy = pd.DataFrame()
    if signal_frame is not None:
        sig = signal_frame
    else:
        sig = await signals.load_signal_frame(session, symbol) if include_signals else pd.DataFrame()
    include_extra = groups is not None
    groups = set(groups or ())
    macro = None
    if "macro" in groups:
        macro = macro_frame if macro_frame is not None else await macro_features.load_macro_wide(session)
    earnings = (
        await earnings_features.get_earnings_history(symbol, allow_network=allow_network)
        if "earnings" in groups
        else None
    )
    fundamentals = (
        await pit_fundamentals.load_pit_fundamentals(symbol, allow_network=allow_network)
        if ("fundamentals" in groups or "sector" in groups)
        else None
    )
    snapshot = (
        await pit_fundamentals.load_fundamental_snapshot(symbol, session)
        if "fundamentals" in groups
        else None
    )
    return assemble_raw(
        frame,
        spy,
        sig,
        macro=macro,
        earnings=earnings,
        fundamentals=fundamentals,
        snapshot=snapshot,
        include_extra=include_extra,
    )


async def load_feature_frame(
    session: AsyncSession,
    symbol: str,
    years: int,
    spy: pd.DataFrame | None = None,
    macro_frame: pd.DataFrame | None = None,
    sector_ctx: cross_section.SectorContext | None = None,
    *,
    include_signals: bool = True,
    groups: Iterable[str] | None = ALL_GROUPS,
    allow_network: bool = True,
) -> pd.DataFrame:
    """Serve-time path: raw features + sector-relative block (from stored closes) + finalize."""
    groups_set = set(groups) if groups is not None else None
    raw = await load_raw_feature_frame(
        session,
        symbol,
        years,
        spy=spy,
        macro_frame=macro_frame,
        include_signals=include_signals,
        groups=groups_set,
        allow_network=allow_network,
    )
    if raw.empty:
        return raw
    if groups_set and "sector" in groups_set:
        try:
            ctx = sector_ctx if sector_ctx is not None else await cross_section.load_sector_context(session)
            raw = add_sector_relative(raw, ctx.medians_for(symbol))
        except Exception as exc:  # pragma: no cover
            log.debug("sector context unavailable for %s: %s", symbol, exc)
    return finalize(raw, include_extra=groups_set is not None)
