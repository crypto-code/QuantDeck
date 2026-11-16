"""Sector-relative features: own momentum / earnings yield minus the sector median on each date.

Training (build_panel) computes medians across the panel's symbols; serving computes them from
stored daily `Bar` closes of the universe (`settings.market_universe_list` + tickers table),
cached for ~6h. Sectors with fewer than MIN_SECTOR_MEMBERS members fall back to the
all-universe median. Both paths go through `sector_medians` + `sector_relative_block`.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ml.features import SECTOR_COLUMNS
from app.models import Bar, Ticker
from app.services.symbols import canonical

log = logging.getLogger(__name__)

MOMENTUM_WINDOWS = (20, 60, 120)
MIN_SECTOR_MEMBERS = 3
ALL_KEY = "__all__"
CONTEXT_TTL_SECONDS = 6 * 3600


def momentum_frame(close: pd.Series) -> pd.DataFrame:
    close = pd.to_numeric(close, errors="coerce")
    out = pd.DataFrame(index=pd.DatetimeIndex(pd.to_datetime(close.index)))
    values = close.to_numpy(dtype=float)
    series = pd.Series(values, index=out.index)
    for n in MOMENTUM_WINDOWS:
        out[f"mom_{n}"] = series.pct_change(n, fill_method=None).replace([np.inf, -np.inf], np.nan)
    return out


def sector_medians(
    closes: dict[str, pd.Series],
    sectors: dict[str, str],
    earnings_yield: dict[str, pd.Series] | None = None,
    min_members: int = MIN_SECTOR_MEMBERS,
) -> dict[str, pd.DataFrame]:
    """{sector|ALL_KEY: frame(date -> mom_20, mom_60, mom_120, ey)} of per-date medians."""
    moms = {sym: momentum_frame(series) for sym, series in closes.items() if series is not None and len(series)}
    eys: dict[str, pd.Series] = {}
    for sym, series in (earnings_yield or {}).items():
        if series is None or not len(series):
            continue
        eys[sym] = pd.Series(
            pd.to_numeric(series, errors="coerce").to_numpy(dtype=float),
            index=pd.DatetimeIndex(pd.to_datetime(series.index)),
        )

    def medians_for(members: list[str]) -> pd.DataFrame:
        parts = {}
        for n in MOMENTUM_WINDOWS:
            wide = pd.DataFrame({sym: moms[sym][f"mom_{n}"] for sym in members if sym in moms})
            parts[f"mom_{n}"] = wide.median(axis=1, skipna=True) if not wide.empty else pd.Series(dtype=float)
        ey_wide = pd.DataFrame({sym: eys[sym] for sym in members if sym in eys})
        parts["ey"] = ey_wide.median(axis=1, skipna=True) if not ey_wide.empty else pd.Series(dtype=float)
        frame = pd.DataFrame(parts).sort_index()
        return frame.reindex(columns=[f"mom_{n}" for n in MOMENTUM_WINDOWS] + ["ey"])

    out: dict[str, pd.DataFrame] = {ALL_KEY: medians_for(list(moms))}
    by_sector: dict[str, list[str]] = {}
    for sym in moms:
        sector = (sectors.get(sym) or "").strip()
        if sector:
            by_sector.setdefault(sector, []).append(sym)
    for sector, members in by_sector.items():
        if len(members) >= min_members:
            out[sector] = medians_for(members)
    return out


def medians_for_symbol(medians: dict[str, pd.DataFrame], sector: str | None) -> pd.DataFrame | None:
    if not medians:
        return None
    key = (sector or "").strip()
    return medians.get(key) if key in medians else medians.get(ALL_KEY)


def sector_relative_block(
    close: pd.Series,
    medians: pd.DataFrame | None,
    earnings_yield: pd.Series | None = None,
) -> pd.DataFrame:
    """Own momentum (and EY) minus the sector median, aligned on close's index."""
    index = close.index
    if medians is None or medians.empty or len(index) == 0:
        return pd.DataFrame(index=index)
    own = momentum_frame(close)
    aligned = medians.reindex(own.index)
    out = pd.DataFrame(index=own.index)
    for n in MOMENTUM_WINDOWS:
        out[f"sect_rel_mom_{n}"] = own[f"mom_{n}"] - aligned[f"mom_{n}"]
    if earnings_yield is not None and len(earnings_yield):
        ey = pd.to_numeric(earnings_yield, errors="coerce").to_numpy(dtype=float)
        out["sect_rel_ey"] = ey - aligned["ey"].to_numpy(dtype=float)
    else:
        out["sect_rel_ey"] = np.nan
    out.index = index
    return out[SECTOR_COLUMNS]


# ----------------------------------------------------------------------------- DB helpers

async def load_sectors(session: AsyncSession, symbols: list[str] | None = None) -> dict[str, str]:
    stmt = select(Ticker.symbol, Ticker.sector).where(Ticker.sector != "")
    if symbols is not None:
        stmt = stmt.where(Ticker.symbol.in_([canonical(s) for s in symbols]))
    rows = (await session.execute(stmt)).all()
    return {canonical(sym): sector for sym, sector in rows if sector}


@dataclass
class SectorContext:
    sectors: dict[str, str] = field(default_factory=dict)
    medians: dict[str, pd.DataFrame] = field(default_factory=dict)

    def medians_for(self, symbol: str, sector: str | None = None) -> pd.DataFrame | None:
        return medians_for_symbol(self.medians, sector if sector is not None else self.sectors.get(canonical(symbol)))


_context_cache: dict[str, tuple[float, SectorContext]] = {}


def clear_cache() -> None:
    _context_cache.clear()


async def load_sector_context(
    session: AsyncSession,
    *,
    years: int = 6,
    use_cache: bool = True,
    allow_network: bool = False,
) -> SectorContext:
    """Serve-time sector medians from stored daily closes (cached ~6h, no network by default)."""
    now = time.time()
    hit = _context_cache.get("ctx")
    if use_cache and hit is not None and hit[0] > now:
        return hit[1]
    sectors = await load_sectors(session)
    universe = sorted({canonical(s) for s in settings.market_universe_list} | set(sectors))
    start = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=int(365.25 * years))
    closes: dict[str, pd.Series] = {}
    chunk = 400
    for i in range(0, len(universe), chunk):
        part = universe[i : i + chunk]
        rows = (
            await session.execute(
                select(Bar.symbol, Bar.ts, Bar.close)
                .where(Bar.symbol.in_(part), Bar.timeframe == "1d", Bar.ts >= start)
                .order_by(Bar.symbol, Bar.ts)
            )
        ).all()
        if not rows:
            continue
        frame = pd.DataFrame(rows, columns=["symbol", "ts", "close"])
        frame["date"] = pd.to_datetime(frame["ts"]).dt.normalize()
        for sym, group in frame.groupby("symbol"):
            series = group.drop_duplicates("date", keep="last").set_index("date")["close"]
            if len(series) > max(MOMENTUM_WINDOWS):
                closes[str(sym)] = series
    eys: dict[str, pd.Series] = {}
    try:
        from app.ml import pit_fundamentals

        for sym, series in closes.items():
            pit = await pit_fundamentals.load_pit_fundamentals(sym, allow_network=allow_network)
            if pit is not None and not pit.empty:
                block = pit_fundamentals.fundamental_feature_block(pit, series)
                if "fund_earnings_yield" in block.columns:
                    eys[sym] = block["fund_earnings_yield"]
    except Exception as exc:  # pragma: no cover
        log.debug("sector EY medians unavailable: %s", exc)
    context = SectorContext(sectors=sectors, medians=sector_medians(closes, sectors, eys))
    _context_cache["ctx"] = (now + CONTEXT_TTL_SECONDS, context)
    return context
