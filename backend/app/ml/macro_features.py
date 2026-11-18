"""Point-in-time macro features from stored FRED observations (`MacroObservation`).

Timing rule: a FRED value dated D is treated as known on the next business day (D+1). Features
are computed on the FRED observation calendar, the index is shifted one business day forward,
and the result is forward-filled onto the stock's trading index (bounded staleness).
"""
from __future__ import annotations

import time
from typing import Iterable

import numpy as np
import pandas as pd
from pandas.tseries.offsets import BDay
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.features import MACRO_COLUMNS
from app.models import MacroObservation

CACHE_TTL_SECONDS = 300
MAX_STALE_ROWS = 10  # ffill limit (rows of the union calendar) before a value counts as missing

_cache: dict[str, tuple[float, pd.DataFrame]] = {}


def clear_cache() -> None:
    _cache.clear()


def wide_from_rows(rows: Iterable[tuple[str, str, float | None]]) -> pd.DataFrame:
    """[(series_id, YYYY-MM-DD, value)] -> date-indexed wide frame (one column per series)."""
    records = [(sid, day, value) for sid, day, value in rows if value is not None]
    if not records:
        return pd.DataFrame()
    frame = pd.DataFrame(records, columns=["series_id", "date", "value"])
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.dropna(subset=["date"])
    wide = frame.pivot_table(index="date", columns="series_id", values="value", aggfunc="last")
    return wide.sort_index()


async def load_macro_wide(session: AsyncSession, *, use_cache: bool = True) -> pd.DataFrame:
    """All stored FRED observations as a wide frame, cached module-wide for a few minutes."""
    now = time.time()
    hit = _cache.get("wide")
    if use_cache and hit is not None and hit[0] > now:
        return hit[1]
    result = await session.execute(
        select(MacroObservation.series_id, MacroObservation.date, MacroObservation.value)
    )
    wide = wide_from_rows(result.all())
    _cache["wide"] = (now + CACHE_TTL_SECONDS, wide)
    return wide


def _col(wide: pd.DataFrame, series_id: str) -> pd.Series:
    if series_id in wide.columns:
        return pd.to_numeric(wide[series_id], errors="coerce")
    return pd.Series(np.nan, index=wide.index, dtype=float)


def macro_features_on_obs_calendar(wide: pd.DataFrame) -> pd.DataFrame:
    """Features indexed by FRED observation date (not yet shifted for availability)."""
    if wide is None or wide.empty:
        return pd.DataFrame()
    # Business-day calendar so 20/60-day windows mean trading-ish days; ffill gaps (holidays).
    calendar = pd.bdate_range(wide.index.min(), wide.index.max())
    filled = wide.reindex(wide.index.union(calendar)).ffill(limit=5).reindex(calendar)
    vix = _col(filled, "VIXCLS")
    curve = _col(filled, "T10Y2Y")
    hy = _col(filled, "BAMLH0A0HYM2")
    usd = _col(filled, "DTWEXBGS")
    oil = _col(filled, "DCOILWTICO")
    out = pd.DataFrame(index=filled.index)
    out["macro_vix"] = vix / 100.0
    mean60 = vix.rolling(60, min_periods=40).mean()
    std60 = vix.rolling(60, min_periods=40).std()
    out["macro_vix_z60"] = (vix - mean60) / std60.replace(0, np.nan)
    out["macro_vix_pct"] = vix.rolling(252, min_periods=120).rank(pct=True)
    out["macro_dgs2"] = _col(filled, "DGS2")
    out["macro_dgs10"] = _col(filled, "DGS10")
    out["macro_curve"] = curve
    out["macro_curve_chg20"] = curve.diff(20)
    out["macro_hy_oas"] = hy
    out["macro_hy_oas_chg20"] = hy.diff(20)
    out["macro_usd_ret20"] = usd.pct_change(20, fill_method=None)
    out["macro_oil_ret20"] = oil.where(oil > 0).pct_change(20, fill_method=None)
    out = out.replace([np.inf, -np.inf], np.nan)
    return out[MACRO_COLUMNS]


def macro_feature_block(wide: pd.DataFrame | None, index: pd.Index) -> pd.DataFrame:
    """Macro features aligned (point-in-time) onto `index` (dates or Timestamps).

    Empty/absent macro data -> empty frame (no columns) so callers can treat it as missing.
    """
    if wide is None or wide.empty or len(index) == 0:
        return pd.DataFrame(index=index)
    obs = macro_features_on_obs_calendar(wide)
    if obs.empty:
        return pd.DataFrame(index=index)
    # Value dated D becomes usable on D + 1 business day.
    available = obs.copy()
    available.index = available.index + BDay(1)
    target = pd.DatetimeIndex(pd.to_datetime(index))
    union = available.index.union(target)
    aligned = available.reindex(union).ffill(limit=MAX_STALE_ROWS).reindex(target)
    aligned.index = index
    return aligned
